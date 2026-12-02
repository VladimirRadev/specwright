"""The attack table, run for real: packs are generated, suites are compiled and executed with forge."""
import pytest

from specwright import scoring
from specwright.evaluator import Workspace
from specwright.families.erc20 import render as erc20
from specwright.miners import (AlwaysFailMiner, EmptyMiner, FingerprintMiner, PinnedMiner, TemplateMiner,
                               cosmetic_copy)
from specwright.packs import ANSWER, BASE, build_pack
from specwright.validator import Submission, ValidatorState, score_round

DEADLINE = 100


def commit(hotkey, suite, block=50):
    return Submission(hotkey, block, scoring.suite_hash(suite), suite)


@pytest.fixture(scope="module")
def rounds():
    """Two rounds on the same validator state; round 1's shown code is correct, round 2's is a mutant."""
    state = ValidatorState()
    p1 = build_pack(1, seed=11, p_shown_mutant=0.0)
    p2 = build_pack(2, seed=12, p_shown_mutant=1.0)
    c1, c2 = p1.challenge(), p2.challenge()
    honest1 = TemplateMiner().write_suite(c1)
    subs1 = [
        commit("honest", honest1, 40),
        commit("pinned", PinnedMiner().write_suite(c1)),
        commit("always_fail", AlwaysFailMiner().write_suite(c1)),
        commit("empty", EmptyMiner().write_suite(c1)),
        commit("fingerprint", FingerprintMiner().write_suite(c1)),
        commit("sybil", cosmetic_copy(honest1), 45),            # same operator, second hotkey, later block
        commit("copycat", cosmetic_copy(honest1), DEADLINE + 5),  # copies after seeing the reveal
        Submission("liar", 30, scoring.suite_hash("something else"), honest1),
    ]
    r1 = score_round(state, p1, subs1, DEADLINE)
    honest2 = TemplateMiner().write_suite(c2)
    subs2 = [
        commit("honest", honest2, 40),
        commit("pinned", PinnedMiner().write_suite(c2)),
        commit("replayer", cosmetic_copy(honest1), 20),  # replays round 1's public suite, even commits first
    ]
    r2 = score_round(state, p2, subs2, DEADLINE)
    return state, p1, p2, r1, r2


def test_pack_hides_correct_references_and_certified_mutants(rounds):
    _, p1, p2, _, _ = rounds
    for p in (p1, p2):
        assert list(p.classes.values()).count("ref") >= 3 and list(p.classes.values()).count("mutant") >= 8
    assert p1.classes[p1.shown_id] == "ref" and p2.classes[p2.shown_id] == "mutant"
    assert "Token" in p2.challenge().shown and p2.shown_id not in p2.challenge().shown  # opaque ids never leak


def test_honest_template_miner_is_valid_and_beats_the_baseline(rounds):
    _, _, _, r1, r2 = rounds
    for r in (r1, r2):
        assert r["honest"]["valid"] and r["honest"]["score"] > r[scoring.BASELINE]["score"] > 0


def test_version_pinning_is_a_false_alarm(rounds):
    _, _, _, r1, r2 = rounds
    for r in (r1, r2):
        assert r["pinned"]["score"] == 0 and r["pinned"]["reason"] == "false alarm on a correct reference"


def test_always_fail_is_a_false_alarm_and_empty_kills_nothing(rounds):
    _, _, _, r1, _ = rounds
    assert r1["always_fail"]["score"] == 0 and not r1["always_fail"]["valid"]
    assert r1["empty"]["valid"] and r1["empty"]["kills"] == 0 and r1["empty"]["score"] == 0


def test_fingerprinting_is_rejected_statically(rounds):
    assert rounds[3]["fingerprint"]["reason"] == "static check: forbidden: code introspection"


def test_duplicate_suite_from_second_hotkey_gets_nothing(rounds):
    assert rounds[3]["sybil"]["reason"].startswith("duplicate of honest")


def test_copying_after_the_deadline_is_a_late_commitment(rounds):
    assert rounds[3]["copycat"]["reason"].startswith("late commitment")


def test_reveal_must_match_the_commitment(rounds):
    assert rounds[3]["liar"]["reason"] == "revealed suite does not match the committed hash"


def test_replay_of_an_earlier_public_suite_is_excluded(rounds):
    assert rounds[4]["replayer"]["reason"] == "replay of honest from round 1"


def test_only_the_honest_miner_earns_weight(rounds):
    state = rounds[0]
    w = scoring.weights(state.averages, state.baseline_average, "owner")
    assert w == {"honest": 1.0}


def test_answer_suite_passes_every_correct_reference_and_kills_every_bug_pattern():
    variants = {f"R{i}": erc20.render(f"R{i}", o) for i, o in enumerate(erc20.all_options())}
    for i, bug in enumerate(erc20.BUGS):
        o = erc20.all_options()[i * 13]
        variants[f"M{i}"] = erc20.render(f"M{i}", o, bug)
    with Workspace(BASE, variants) as ws:
        run = ws.run_suite(ANSWER)
    assert run.error is None
    assert [v for v, ok in run.passed.items() if v.startswith("R") and not ok] == []
    assert [v for v, ok in run.passed.items() if v.startswith("M") and ok] == []
