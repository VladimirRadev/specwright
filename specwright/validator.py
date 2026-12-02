"""Validator round logic, independent of the chain: filter submissions, evaluate, score, update averages."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import scoring
from .evaluator import Workspace, static_check
from .miners import baseline
from .packs import BASE, Pack


@dataclass
class Submission:
    hotkey: str
    commit_block: int | None      # block of the on-chain commitment, None if nothing committed
    committed_hash: str | None    # suite hash from the commitment
    suite: str | None             # revealed suite text, None if not revealed


@dataclass
class ValidatorState:
    averages: dict[str, float] = field(default_factory=dict)
    baseline_average: float | None = None
    history: dict = field(default_factory=dict)  # fingerprint -> (hotkey, round, suite)


def score_round(state: ValidatorState, pack: Pack, subs: list[Submission], deadline_block: int) -> dict[str, dict]:
    """Returns one record per hotkey: {"score", "reason", ...}; updates the state's moving averages."""
    report: dict[str, dict] = {}
    eligible: list[scoring.Entry] = []
    for s in subs:
        reason = None
        if s.commit_block is None or s.committed_hash is None:
            reason = "no commitment"
        elif s.commit_block > deadline_block:
            reason = f"late commitment (block {s.commit_block} > deadline {deadline_block})"
        elif s.suite is None:
            reason = "not revealed"
        elif scoring.suite_hash(s.suite) != s.committed_hash:
            reason = "revealed suite does not match the committed hash"
        elif (bad := static_check(s.suite)) is not None:
            reason = f"static check: {bad}"
        if reason:
            report[s.hotkey] = {"score": 0.0, "reason": reason}
        else:
            eligible.append(scoring.Entry(s.hotkey, s.commit_block, s.suite))

    excluded = scoring.exclusions(eligible, state.history, pack.round)
    for hk, why in excluded.items():
        report[hk] = {"score": 0.0, "reason": why}
    scoring.remember(state.history, eligible, excluded, pack.round)
    runnable = [e for e in eligible if e.hotkey not in excluded]

    passed: dict[str, dict[str, bool]] = {}
    with Workspace(BASE, pack.variants) as ws:
        for who, src in [(scoring.BASELINE, baseline().write_suite(pack.challenge()))] + \
                        [(e.hotkey, e.suite) for e in runnable]:
            run = ws.run_suite(src)
            if run.error:
                report[who] = {"score": 0.0, "reason": run.error}
            else:
                passed[who] = run.passed

    for who, rec in scoring.challenge_scores(passed, pack.classes).items():
        rec["reason"] = ("false alarm on a correct reference" if not rec["valid"]
                         else f"valid, catches {rec['kills']}/{rec['mutants']} mutants")
        report[who] = rec

    base = report.get(scoring.BASELINE, {}).get("score", 0.0)
    state.baseline_average = scoring.ema(state.baseline_average, base)
    for s in subs:
        state.averages[s.hotkey] = scoring.ema(state.averages.get(s.hotkey), report[s.hotkey]["score"])
    return report
