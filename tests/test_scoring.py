import pytest

from specwright import scoring
from specwright.families import FAMILIES
from specwright.miners import HEADER, TemplateMiner, cosmetic_copy, padded_copy
from specwright.packs import Challenge

CLASSES = {"r1": "ref", "r2": "ref", "m1": "mutant", "m2": "mutant", "m3": "mutant", "m4": "mutant"}


def row(fails):
    return {v: v not in fails for v in CLASSES}


def test_false_alarm_on_any_correct_reference_scores_zero():
    out = scoring.challenge_scores({"a": row({"r2", "m1", "m2", "m3", "m4"})}, CLASSES)
    assert out["a"]["valid"] is False and out["a"]["score"] == 0.0 and out["a"]["false_alarms"] == ["r2"]


def test_perfect_unique_suite_scores_one():
    assert scoring.challenge_scores({"a": row({"m1", "m2", "m3", "m4"})}, CLASSES)["a"]["score"] == 1.0


def test_each_mutant_point_is_split_among_its_killers():
    out = scoring.challenge_scores({"a": row({"m1", "m2"}), "b": row({"m2", "m3"})}, CLASSES)
    # a: m1 alone (1) + m2 shared (1/2) over 4 mutants; b: m2 shared + m3 alone
    assert out["a"]["score"] == out["b"]["score"] == 1.5 / 4


def test_invalid_suites_do_not_dilute_valid_killers():
    out = scoring.challenge_scores({"a": row({"m1"}), "bad": row({"r1", "m1"})}, CLASSES)
    assert out["a"]["score"] == 1 / 4 and out["bad"]["score"] == 0.0


def test_weights_pay_only_the_margin_over_the_baseline():
    w = scoring.weights({"good": 0.6, "ok": 0.4, "copy_of_baseline": 0.3, "bad": 0.0}, 0.3, "owner")
    assert set(w) == {"good", "ok"}
    assert abs(w["good"] - 0.09 / 0.10) < 1e-9 and abs(w["ok"] - 0.01 / 0.10) < 1e-9


def test_nobody_beats_baseline_means_all_weight_to_owner_burn():
    assert scoring.weights({"a": 0.2, "b": 0.1}, 0.3, "owner") == {"owner": 1.0}


def test_moving_average():
    assert scoring.ema(None, 0.5) == 0.5
    assert abs(scoring.ema(0.5, 1.0) - 0.55) < 1e-12


SUITE = '''pragma solidity 0.8.28;
import "./Base.sol";
contract Suite is Base {
    function test_a() public { t.transfer(BOB, 1); assert(t.balanceOf(BOB) == 1); }
    function test_b() public { vm.expectRevert(); vm.prank(ALICE); t.transfer(BOB, 1); }
}
'''
OTHER = SUITE.replace("BOB, 1); assert(t.balanceOf(BOB) == 1)", "CAROL, 9); assert(t.balanceOf(CAROL) == 9)")


def test_identical_results_are_one_entry_and_the_earliest_commitment_keeps_it():
    rows = {"sybil": row({"m1"}), "honest": row({"m1"}), "other": row({"m2"}), scoring.PUBLIC_ANSWER: row({"m3"})}
    out = scoring.behaviour_duplicates(rows, {"sybil": 12, "honest": 10, "other": 11, "copier": 13})
    assert out == {"sybil": "honest"}
    out = scoring.behaviour_duplicates({**rows, "copier": row({"m3"})}, {"honest": 10, "copier": 5})
    assert out["copier"] == scoring.PUBLIC_ANSWER  # public suites count as committed before everyone


def test_distinct_suites_are_not_duplicates():
    entries = [scoring.Entry("a", 10, SUITE), scoring.Entry("b", 11, OTHER)]
    assert scoring.exclusions(entries, {}, 1) == {}


def test_replay_of_another_hotkeys_earlier_suite_is_excluded():
    history = {}
    first = [scoring.Entry("honest", 10, SUITE)]
    scoring.remember(history, first, 1)
    out = scoring.exclusions([scoring.Entry("replayer", 50, cosmetic_copy(SUITE))], history, 2)
    assert out == {"replayer": "replay of honest from round 1"}


def test_reusing_your_own_earlier_suite_is_allowed():
    history = {}
    scoring.remember(history, [scoring.Entry("honest", 10, SUITE)], 1)
    assert scoring.exclusions([scoring.Entry("honest", 60, SUITE)], history, 2) == {}


def miner1(kind):
    f = FAMILIES[kind]
    return TemplateMiner(extended=True).write_suite(Challenge(0, kind, f.spec, f.base, ""))


def without_last_test(suite):
    """The suite without the last of its test functions."""
    return suite[:suite.rindex("\n    function test")] + "\n}\n"


@pytest.mark.parametrize("kind", FAMILIES)
def test_copies_of_a_miners_suite_are_recognised_in_every_kind(kind):
    history = {}
    scoring.seed_history(history)
    scoring.remember(history, [scoring.Entry("honest", 10, miner1(kind))], 1)
    changed = miner1(kind).replace("(ALICE, 40)", "(ALICE, 41)").replace("t.deposit(1000)", "t.deposit(1001)").replace("146 days", "147 days").replace("bid(900)", "bid(901)")
    assert changed != miner1(kind)
    for copy in (miner1(kind), cosmetic_copy(miner1(kind)), padded_copy(miner1(kind), "s"), padded_copy(miner1(kind), "s", 200), changed):
        assert scoring.exclusions([scoring.Entry("copier", 5, copy)], history, 2) == {"copier": "replay of honest from round 1"}


@pytest.mark.parametrize("kind", FAMILIES)
def test_a_few_common_statements_do_not_make_an_honest_suite_a_copy(kind):
    """Otherwise one tiny suite, worth nothing itself, would shut out everybody who comes later."""
    history = {}
    scoring.seed_history(history)
    tiny = HEADER + "    function test_a() public {\n        vm.startPrank(ALICE);\n        vm.stopPrank();\n        vm.prank(BOB);\n    }\n}\n"
    template = scoring.public_suites(kind)[scoring.PUBLIC_TEMPLATE]
    padded = padded_copy(template[:-3] + tiny[len(HEADER):-3] + "\n}\n", "x", 3)
    scoring.remember(history, [scoring.Entry("mallory", 1, tiny), scoring.Entry("trent", 2, padded)], 1)
    assert {"mallory", "trent"} <= {publisher for publisher, _, _ in history.values()}
    assert scoring.exclusions([scoring.Entry("honest", 10, miner1(kind))], history, 2) == {}


@pytest.mark.parametrize("kind", FAMILIES)
def test_a_later_look_alike_does_not_turn_an_earlier_suite_into_a_replay(kind):
    """Otherwise anybody could publish a part of the honest miner's suite and take its points away for good."""
    history = {}
    scoring.seed_history(history)
    scoring.remember(history, [scoring.Entry("honest", 10, miner1(kind))], 1)
    scoring.remember(history, [scoring.Entry("attacker", 10, padded_copy(without_last_test(miner1(kind)), "a"))], 2)
    assert scoring.exclusions([scoring.Entry("honest", 60, miner1(kind))], history, 3) == {}


@pytest.mark.parametrize("kind", FAMILIES)
def test_look_alikes_of_one_round_do_not_shut_each_other_out(kind):
    """The one committed first stays; the second is a replay from the next round on if it contains the first."""
    plain, padded = miner1(kind), padded_copy(miner1(kind), "s")
    for first, second, blocked in ((plain, padded, {"a_second": "replay of b_first from round 1"}), (padded, plain, {})):
        history = {}
        scoring.seed_history(history)
        scoring.remember(history, [scoring.Entry("a_second", 11, second), scoring.Entry("b_first", 10, first)], 1)
        assert [publisher for publisher, rnd, _ in history.values() if rnd == 1] == ["b_first"]
        assert scoring.exclusions([scoring.Entry("a_second", 9, second), scoring.Entry("b_first", 10, first)], history, 2) == blocked
