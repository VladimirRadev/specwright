"""Items 4, 5, 6, 9 of the review, using its incentive probes on real packs scored with forge."""
from pathlib import Path

import pytest

from specwright import protocol, scoring
from specwright.families import FAMILIES
from specwright.miners import TemplateMiner
from specwright.packs import build_pack
from specwright.validator import Submission, ValidatorState, score_round

TEST_CERTIFIER = (Path(__file__).parent / "certifier_for_tests.t.sol").read_text()  # stand-in for the private suite
SALT = "ab" * 32


def pad(suite: str, tag: str, k: int) -> str:
    """Same tests plus one always-passing test with k unique dead statements (from the review probe)."""
    extra = "".join(f" uint256 p_{tag}_{j} = {j};" for j in range(k))
    return suite[:-3] + f"\n    function test_z() public pure {{{extra} }}\n}}\n"


def sub(hk, src, block, round_no=1, salt=SALT):
    return Submission(hk, block, protocol.commitment_hash(hk, round_no, salt, src), salt, src)


@pytest.fixture(scope="module")
def pack():
    return build_pack(1, seed=11, answer=TEST_CERTIFIER, p_shown_mutant=0.0)


@pytest.fixture(scope="module")
def suites(pack):
    ch = pack.challenge()
    return {"template": TemplateMiner().write_suite(ch), "extended": TemplateMiner(extended=True).write_suite(ch)}


def test_public_answer_suite_copier_earns_nothing(pack, suites):
    state = ValidatorState.new()
    rep = score_round(state, pack, [sub("honest", suites["extended"], 40), sub("copier", FAMILIES["erc20"].public_answer, 41)], 100)
    assert rep["copier"]["score"] == 0 and rep["copier"]["reason"].startswith("replay of public")
    assert scoring.weights(state.averages, state.baseline_average, "owner") == {"honest": 1.0}


def test_padded_copy_of_the_public_template_has_the_public_results(pack, suites):
    state = ValidatorState.new()
    rep = score_round(state, pack, [sub("padder", pad(suites["template"], "x", 8), 41)], 100)
    assert rep["padder"]["score"] == 0 and rep["padder"]["reason"].startswith("same results as public")


def test_honest_miner_must_beat_every_public_suite(pack, suites):
    state = ValidatorState.new()
    rep = score_round(state, pack, [sub("honest", suites["extended"], 40)], 100)
    assert rep["honest"]["score"] > rep[scoring.PUBLIC_ANSWER]["score"] > rep[scoring.PUBLIC_TEMPLATE]["score"]
    assert state.baseline_average == rep[scoring.PUBLIC_ANSWER]["score"]


@pytest.mark.parametrize("n", [1, 4])
def test_operator_with_padded_copies_gets_no_share(pack, suites, n):
    state = ValidatorState.new()
    subs = [sub("honest", suites["extended"], 40)] + [
        sub(f"op{i}", pad(suites["extended"], f"op{i}", 8), 41 + i) for i in range(n)]
    rep = score_round(state, pack, subs, 100)
    w = scoring.weights(state.averages, state.baseline_average, "owner")
    assert w == {"honest": 1.0}
    assert all(rep[f"op{i}"]["reason"].startswith("same results as honest") for i in range(n))


def test_identical_results_keep_only_the_earliest_commitment(pack, suites):
    state = ValidatorState.new()
    rep = score_round(state, pack, [sub("late", suites["extended"], 60), sub("early", pad(suites["extended"], "e", 3), 50)], 100)
    assert rep["early"]["score"] > 0 and rep["late"]["reason"].startswith("same results as early")


def test_padded_replay_of_another_miners_earlier_suite_is_excluded(suites):
    history = {}
    scoring.seed_history(history)
    scoring.remember(history, [scoring.Entry("honest", 40, suites["extended"])], 1)
    out = scoring.exclusions([scoring.Entry("replayer", 40, pad(suites["extended"], "r", 8))], history, 2)
    assert out == {"replayer": "replay of honest from round 1"}


def test_building_on_the_public_template_is_not_a_replay(suites):
    history = {}
    scoring.seed_history(history)
    assert scoring.exclusions([scoring.Entry("honest", 40, suites["extended"])], history, 1) == {}


def test_only_evaluated_suites_are_remembered(pack, suites):
    state = ValidatorState.new()
    broken = suites["extended"].replace("assert(", "assrt(", 1)
    score_round(state, pack, [sub("broken", broken, 40), sub("dup", pad(suites["template"], "d", 2), 41)], 100)
    publishers = {v[0] for v in state.history.values()}
    assert "broken" not in publishers and "dup" not in publishers


def test_reveal_must_match_hotkey_round_and_salt(pack, suites):
    state = ValidatorState.new()
    honest = sub("honest", suites["extended"], 40)
    stolen = Submission("thief", 41, honest.committed_hash, SALT, suites["extended"])  # copies the commitment
    wrong_salt = Submission("other", 42, protocol.commitment_hash("other", 1, SALT, suites["template"]), "cd" * 32,
                            suites["template"])
    rep = score_round(state, pack, [honest, stolen, wrong_salt], 100)
    assert rep["thief"]["reason"] == rep["other"]["reason"] == "reveal does not match the commitment"
