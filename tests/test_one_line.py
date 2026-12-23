"""The story of the page and the video: the answer that miner1 committed for round 1 catches our copy of the bZx mistake."""
import sys
from pathlib import Path

from specwright.evaluator import Workspace
from specwright.families import FAMILIES

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import one_line  # noqa: E402


def test_only_one_line_moves():
    v = one_line.versions()
    wrong, right = (v[k].replace(f"contract {k}", "contract X").splitlines() for k in ("OneLine", "Fixed"))
    at = next(i for i, (a, b) in enumerate(zip(wrong, right)) if a != b)
    assert "receiverHas" in wrong[at] and "receiverHas" in right[at + 1] and wrong[at + 1] == right[at]
    assert wrong[:at] + wrong[at + 2:] == right[:at] + right[at + 2:]


def test_the_committed_answer_catches_it_and_nothing_else_fails():
    suite = one_line.miner_suite()  # raises if it does not match the fingerprint on the chain
    with Workspace(FAMILIES["erc20"].base, one_line.versions(), refs=["Fixed"]) as ws:
        run = ws.run_suite(suite)
        assert run.error is None and run.passed == {"Fixed": True, "OneLine": False}
        (ws.dir / "test/Suite.t.sol").write_text(suite)
        ws._forge(["build", "--quiet"], timeout=120)
        tests, _ = one_line.results(ws, "OneLine")
    assert [name for name, ok in tests.items() if not ok] == \
        ["test_self_transferFrom_keeps_balance()", "test_self_transfer_keeps_balance()"]
