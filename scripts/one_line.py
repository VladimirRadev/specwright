"""One line, eight million dollars: does an answer from the subnet catch it?

  python scripts/one_line.py

story/OneLine.sol is our own small copy of the bZx mistake of September 2020. This script moves the one line to its
right place to get the correct version, takes the answer that the honest miner handed in for round 1 of subnet 698
(9 December 2026), checks it against the
fingerprint copied from the public chain (block 8,625,429), and runs it on both versions with
the validator's evaluator: same static check, same sandbox, same command.
"""
from __future__ import annotations

import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from specwright.evaluator import Workspace  # noqa: E402
from specwright.families import FAMILIES  # noqa: E402
from specwright.protocol import commitment_hash, read_reveal  # noqa: E402

HOTKEY, ROUND = "5Cm2SqEZRVdFNGQqzK3PjjgoiKsF4EvFEGjGQSQjG2WcQhaW", 1
# sha256(hotkey | round | salt | suite), written on the test chain in block 8,625,429, before the round's deadline
FINGERPRINT = "a448952fa69827bc15b8c49b3f1b50470124c8edb6cc428b0d5b53f9344baf96"
LINE = re.compile(r"( *uint256 receiverHas = balanceOf\[to\];)[^\n]*\n( *balanceOf\[from\] = senderHas - amount;\n)")


def versions() -> dict[str, str]:
    """The wrong version as it is in the file, and the correct one: the same file with the one line moved down."""
    wrong = (ROOT / "story/OneLine.sol").read_text()
    right, moved = LINE.subn(r"\2\1\n", wrong)
    if moved != 1:
        raise RuntimeError("the one line is not where it should be")
    return {"OneLine": wrong, "Fixed": right.replace("contract OneLine {", "contract Fixed {")}


def miner_suite() -> str:
    salt, suite = read_reveal((ROOT / "story/miner1-round1.json").read_bytes(), HOTKEY, ROUND)
    if commitment_hash(HOTKEY, ROUND, salt, suite) != FINGERPRINT:
        raise RuntimeError("this is not the answer that was committed on the chain")
    return suite


def results(ws: Workspace, version: str) -> tuple[dict[str, bool], float]:
    """(test -> passed, seconds from the start of the run to the verdict); the suite must be compiled."""
    start = time.perf_counter()
    out = ws._forge(["test", "--match-contract", "^Suite$", "--json"], variant=version)
    seconds = time.perf_counter() - start
    tests = {name: r["status"] == "Success" for s in json.loads(out.stdout).values() for name, r in s["test_results"].items()}
    return tests, seconds


def main() -> None:
    suite = miner_suite()
    with Workspace(FAMILIES["erc20"].base, versions(), refs=["Fixed"]) as ws:
        verdict = ws.run_suite(suite)  # what a validator does, static check included
        if verdict.error or verdict.false_alarm:
            raise SystemExit(f"the miner's answer is not valid here: {verdict.error or 'false alarm'}")
        (ws.dir / "test/Suite.t.sol").write_text(suite)
        ws._forge(["build", "--quiet"], timeout=120)
        results(ws, "OneLine")  # the first run warms the disk cache
        runs = [results(ws, "OneLine") for _ in range(11)]
        fixed, _ = results(ws, "Fixed")
    print(f"Answer of round {ROUND}, miner {HOTKEY[:8]}..., fingerprint {FINGERPRINT[:16]}... as in block 8,625,429 of the test chain.\n")
    print(f"The line in its right place:   {'all ' + str(len(fixed)) + ' tests pass' if all(fixed.values()) else 'FALSE ALARM'}")
    print(f"The line one step too early:   {'BUG FOUND' if not verdict.passed['OneLine'] else 'NOT FOUND'}")
    for name, ok in runs[0][0].items():
        print(f"  {'pass' if ok else 'FAIL'}  {name}")
    times = [s for _, s in runs]
    print(f"\nTime to the verdict: median {statistics.median(times):.2f} s of {len(times)} runs "
          f"(from {min(times):.2f} to {max(times):.2f} s), start of forge included, compiled before.")


if __name__ == "__main__":
    main()
