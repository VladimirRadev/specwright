"""The attack table, run for real: packs are generated, suites are compiled and executed with forge."""
from pathlib import Path

import pytest

from specwright import packs, protocol, scoring
from specwright.evaluator import Workspace
from specwright.families.erc20 import render as erc20
from specwright.miners import (AlwaysFailMiner, EmptyMiner, FingerprintMiner, PinnedMiner, TemplateMiner,
                               cosmetic_copy, padded_copy)
from specwright.packs import BASE, PUBLIC_ANSWER, build_pack
from specwright.validator import Submission, ValidatorState, score_round

CERT = (Path(__file__).parent / "certifier_for_tests.t.sol").read_text()  # stand-in for the private suite
DEADLINE = 100
SALT = "5a" * 32


def commit(hotkey, suite, block=50, round_no=1):
    return Submission(hotkey, block, protocol.commitment_hash(hotkey, round_no, SALT, suite), SALT, suite)


@pytest.fixture(scope="module")
def rounds():
    """Two rounds on the same validator state; round 1's shown code is correct, round 2's is a mutant."""
    state = ValidatorState.new()
    p1 = build_pack(1, seed=11, answer=CERT, p_shown_mutant=0.0)
    p2 = build_pack(2, seed=12, answer=CERT, p_shown_mutant=1.0)
    c1, c2 = p1.challenge(), p2.challenge()
    honest1 = TemplateMiner(extended=True).write_suite(c1)
    subs1 = [
        commit("honest", honest1, 40),
        commit("pinned", PinnedMiner().write_suite(c1)),
        commit("always_fail", AlwaysFailMiner().write_suite(c1)),
        commit("empty", EmptyMiner().write_suite(c1)),
        commit("fingerprint", FingerprintMiner().write_suite(c1)),
        commit("sybil", cosmetic_copy(honest1), 45),            # same operator, second hotkey, later block
        commit("copycat", cosmetic_copy(honest1), DEADLINE + 5),  # copies after seeing the reveal
        Submission("liar", 30, protocol.commitment_hash("liar", 1, SALT, "something else"), SALT, honest1),
    ]
    r1 = score_round(state, p1, subs1, DEADLINE)
    honest2 = TemplateMiner(extended=True).write_suite(c2)
    subs2 = [
        commit("honest", honest2, 40, 2),
        commit("pinned", PinnedMiner().write_suite(c2), 50, 2),
        commit("replayer", padded_copy(honest1, "r"), 20, 2),  # pads round 1's revealed suite, even commits first
    ]
    r2 = score_round(state, p2, subs2, DEADLINE)
    return state, p1, p2, r1, r2


def test_pack_hides_correct_references_and_certified_mutants(rounds):
    _, p1, p2, _, _ = rounds
    for p in (p1, p2):
        assert list(p.classes.values()).count("ref") >= 3 and list(p.classes.values()).count("mutant") >= 8
    assert p1.classes[p1.shown_id] == "ref" and p2.classes[p2.shown_id] == "mutant"
    assert "Token" in p2.challenge().shown and p2.shown_id not in p2.challenge().shown  # opaque ids never leak


def test_honest_miner_is_valid_and_beats_both_public_suites(rounds):
    _, _, _, r1, r2 = rounds
    for r in (r1, r2):
        assert r["honest"]["valid"]
        assert r["honest"]["score"] > r[scoring.PUBLIC_ANSWER]["score"] > r[scoring.PUBLIC_TEMPLATE]["score"] > 0


def test_version_pinning_is_a_false_alarm(rounds):
    _, _, _, r1, r2 = rounds
    for r in (r1, r2):
        assert r["pinned"]["score"] == 0 and r["pinned"]["reason"] == "false alarm on a correct reference"


def test_always_fail_is_a_false_alarm_and_empty_kills_nothing(rounds):
    _, _, _, r1, _ = rounds
    assert r1["always_fail"]["score"] == 0 and not r1["always_fail"]["valid"]
    assert r1["empty"]["valid"] and r1["empty"]["kills"] == 0 and r1["empty"]["score"] == 0


def test_fingerprinting_is_rejected_statically(rounds):
    assert rounds[3]["fingerprint"]["reason"] == "static check: forbidden address member: code"


def test_sybil_copy_with_the_same_results_gets_nothing(rounds):
    assert rounds[3]["sybil"]["reason"] == "same results as honest"


def test_copying_after_the_deadline_is_a_late_commitment(rounds):
    assert rounds[3]["copycat"]["reason"].startswith("late commitment")


def test_reveal_must_match_the_commitment(rounds):
    assert rounds[3]["liar"]["reason"] == "reveal does not match the commitment"


def test_padded_replay_of_an_earlier_suite_is_excluded(rounds):
    assert rounds[4]["replayer"]["reason"] == "replay of honest from round 1"


def test_only_the_honest_miner_earns_weight(rounds):
    state = rounds[0]
    assert scoring.weights(state.averages, state.baseline_average, "owner") == {"honest": 1.0}


def _family_sample():
    variants = {f"R{i}": erc20.render(f"R{i}", o) for i, o in enumerate(erc20.all_options()) if i % 8 == 0}
    for i, bug in enumerate(sorted(erc20.BUGS)):
        variants[f"M{i}"] = erc20.render(f"M{i}", erc20.all_options()[i * 11], bug)
    return variants


def test_public_answer_is_correct_but_weaker_than_the_certifier():
    with Workspace(BASE, _family_sample()) as ws:
        public, cert = ws.run_suite(PUBLIC_ANSWER, budget=None), ws.run_suite(CERT, budget=None)
    for run in (public, cert):
        assert run.error is None and [v for v, ok in run.passed.items() if v.startswith("R") and not ok] == []
    assert [v for v, ok in cert.passed.items() if v.startswith("M") and ok] == []
    assert [v for v, ok in public.passed.items() if v.startswith("M") and ok] != []  # it misses some bug patterns


def test_private_answer_must_match_the_published_hash(tmp_path):
    fake = tmp_path / "answer.t.sol"
    fake.write_text(CERT)
    with pytest.raises(RuntimeError, match="published private answer hash"):
        packs.load_private_answer(str(fake))


@pytest.mark.skipif(not Path(packs.PRIVATE_ANSWER_PATH).expanduser().exists(), reason="owner machine only")
def test_owners_private_answer_certifies_the_family():
    with Workspace(BASE, _family_sample()) as ws:
        run = ws.run_suite(packs.load_private_answer(), budget=None)
    assert run.error is None and not run.false_alarm
    assert [v for v, ok in run.passed.items() if ok == v.startswith("M")] == []
