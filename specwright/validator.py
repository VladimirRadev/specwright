"""Validator round logic, independent of the chain: verify reveals, evaluate, score, update averages."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import protocol, scoring
from .evaluator import Workspace
from .families import FAMILIES
from .packs import Pack


@dataclass
class Submission:
    hotkey: str
    commit_block: int | None      # block of the on-chain commitment, None if nothing committed this round
    committed_hash: str | None    # sha256(hotkey | round | salt | suite) from the commitment
    salt: str | None              # revealed salt (hex)
    suite: str | None             # revealed suite text, None if not revealed


@dataclass
class ValidatorState:
    averages: dict[str, float] = field(default_factory=dict)
    baseline_average: float | None = None
    history: dict = field(default_factory=dict)  # fingerprint -> (publisher, round, suite)
    last_round: int = 0
    pending: str | None = None     # owner commitment of the round being collected (first one seen)
    last_weights_block: int = 0
    weights_due: bool = False      # a scored round whose weights are not on chain yet
    weights: dict = field(default_factory=dict)  # last weights set, by hotkey

    @classmethod
    def new(cls) -> "ValidatorState":
        s = cls()
        scoring.seed_history(s.history)
        return s

    def save(self, path: str | Path) -> None:
        path = Path(path)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(asdict(self)))
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str | Path) -> "ValidatorState":
        path = Path(path)
        if not path.exists():
            return cls.new()
        d = json.loads(path.read_text())
        d["history"] = {k: tuple(v) for k, v in d["history"].items()}
        scoring.seed_history(d["history"])  # a state written before a kind was added does not know its public suites
        return cls(**d)

    def prune(self, registered: set[str]) -> None:
        """Forget averages of hotkeys that are no longer registered (a re-registered UID starts fresh)."""
        self.averages = {h: v for h, v in self.averages.items() if h in registered}


def score_round(state: ValidatorState, pack: Pack, subs: list[Submission], deadline_block: int) -> dict[str, dict]:
    """Returns one record per participant: {"score", "reason", ...}; updates the state's averages and history."""
    report: dict[str, dict] = {}
    eligible: list[scoring.Entry] = []
    for s in subs:
        reason = None
        if s.commit_block is None or s.committed_hash is None:
            reason = "no commitment"
        elif s.commit_block > deadline_block:
            reason = f"late commitment (block {s.commit_block} > deadline {deadline_block})"
        elif s.suite is None or s.salt is None:
            reason = "not revealed"
        elif protocol.commitment_hash(s.hotkey, pack.round, s.salt, s.suite) != s.committed_hash:
            reason = "reveal does not match the commitment"
        if reason:
            report[s.hotkey] = {"score": 0.0, "reason": reason}
        else:
            eligible.append(scoring.Entry(s.hotkey, s.commit_block, s.suite))

    replays = scoring.exclusions(eligible, state.history, pack.round)
    for hk, why in replays.items():
        report[hk] = {"score": 0.0, "reason": why}
    runnable = [e for e in eligible if e.hotkey not in replays]

    passed: dict[str, dict[str, bool]] = {}
    slow: list[str] = []
    participants = list(scoring.public_suites(pack.family).items()) + [(e.hotkey, e.suite) for e in runnable]
    with Workspace(FAMILIES[pack.family].base, pack.variants, refs=pack.refs()) as ws:
        for who, src in participants:
            run = ws.run_suite(src)
            if run.timed_out:
                slow.append(who)
            if run.error:
                report[who] = {"score": 0.0, "reason": run.error}
            else:
                passed[who] = run.passed

    blocks = {e.hotkey: e.commit_block for e in runnable}
    valid_rows = {w: r for w, r in passed.items() if all(r.get(v, False) for v in pack.refs())}
    dups = scoring.behaviour_duplicates(valid_rows, blocks)
    for who, original in dups.items():
        report[who] = {"score": 0.0, "reason": f"same results as {original}"}
    scores = scoring.challenge_scores({w: r for w, r in passed.items() if w not in dups}, pack.classes)
    for who, rec in scores.items():
        rec["reason"] = ("false alarm on a correct reference" if not rec["valid"]
                         else f"valid, catches {rec['kills']}/{rec['mutants']} mutants")
        report[who] = rec
    scoring.remember(state.history, [e for e in runnable if e.hotkey in passed and e.hotkey not in dups], pack.round)

    for who in slow:
        report[who]["timed_out"] = True  # its result may be due to a slow host

    best_public = max(report.get(p, {}).get("score", 0.0) for p in scoring.PUBLIC)
    state.baseline_average = scoring.ema(state.baseline_average, best_public)
    for s in subs:
        state.averages[s.hotkey] = scoring.ema(state.averages.get(s.hotkey), report[s.hotkey]["score"])
    state.last_round = max(state.last_round, pack.round)
    return report
