"""Scoring as designed: false alarm -> 0, each mutant's point split among its killers,
duplicates and replays excluded, moving average, weights on the margin over the free baseline."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from .evaluator import strip_comments

NEAR_DUPLICATE = 0.9
EMA_ALPHA = 0.1
BASELINE = "__baseline__"


def suite_hash(src: str) -> str:
    return hashlib.sha256(src.encode()).hexdigest()


def _statements(src: str) -> set[str]:
    code = re.sub(r"\bfunction\s+test\w*", "function test", strip_comments(src))
    code = re.sub(r"\s+", " ", code)
    return {s.strip() for s in re.split(r"[;{}]", code) if s.strip()}


def fingerprint(src: str) -> str:
    return hashlib.sha256("\n".join(sorted(_statements(src))).encode()).hexdigest()


def similarity(a: str, b: str) -> float:
    sa, sb = _statements(a), _statements(b)
    return len(sa & sb) / max(1, len(sa | sb))


@dataclass
class Entry:
    hotkey: str
    commit_block: int
    suite: str


def exclusions(entries: list[Entry], history: dict[str, tuple[str, int, str]], round_no: int) -> dict[str, str]:
    """Reasons to drop entries before evaluation.

    duplicate: same or near-identical suite as an entry committed earlier this round (earliest keeps it).
    replay: same or near-identical to a suite another hotkey published in an earlier round.
    `history` maps fingerprint -> (hotkey, round, suite) of the first publisher.
    """
    out: dict[str, str] = {}
    kept: list[Entry] = []
    for e in sorted(entries, key=lambda e: (e.commit_block, e.hotkey)):
        fp = fingerprint(e.suite)
        old = history.get(fp)
        if old is None:
            old = next((h for h in history.values() if similarity(h[2], e.suite) >= NEAR_DUPLICATE), None)
        if old is not None and old[0] != e.hotkey and old[1] < round_no:
            out[e.hotkey] = f"replay of {old[0][:8]} from round {old[1]}"
            continue
        first = next((k for k in kept if similarity(k.suite, e.suite) >= NEAR_DUPLICATE), None)
        if first is not None:
            out[e.hotkey] = f"duplicate of {first.hotkey[:8]} (committed at block {first.commit_block})"
            continue
        kept.append(e)
    return out


def remember(history: dict, entries: list[Entry], excluded: dict[str, str], round_no: int) -> None:
    for e in entries:
        if e.hotkey not in excluded:
            history.setdefault(fingerprint(e.suite), (e.hotkey, round_no, e.suite))


def challenge_scores(passed: dict[str, dict[str, bool]], classes: dict[str, str]) -> dict[str, dict]:
    """passed[participant][variant] is True when every test passed on that variant.

    A participant that fails on any correct reference is invalid (false alarm) and scores 0.
    Each mutant is worth 1 / (number of valid participants that kill it); the total is divided by
    the number of mutants, so a perfect, unique suite scores 1.0.
    """
    refs = [v for v, c in classes.items() if c == "ref"]
    muts = [v for v, c in classes.items() if c == "mutant"]
    valid = {p: all(row.get(r, False) for r in refs) for p, row in passed.items()}
    killers = {m: [p for p, row in passed.items() if valid[p] and not row.get(m, True)] for m in muts}
    out = {}
    for p, row in passed.items():
        kills = [m for m in muts if valid[p] and not row.get(m, True)]
        score = sum(1 / len(killers[m]) for m in kills) / max(1, len(muts))
        out[p] = {"valid": valid[p], "kills": len(kills), "mutants": len(muts),
                  "false_alarms": [r for r in refs if not row.get(r, False)], "score": score}
    return out


def ema(prev: float | None, x: float, alpha: float = EMA_ALPHA) -> float:
    return x if prev is None else (1 - alpha) * prev + alpha * x


def weights(averages: dict[str, float], baseline: float, burn_hotkey: str) -> dict[str, float]:
    """w ~ max(0, E - E_base)^2. If nobody beats the free baseline, everything goes to `burn_hotkey`
    (the owner's hotkey; the chain burns miner emission sent there)."""
    raw = {h: max(0.0, e - baseline) ** 2 for h, e in averages.items()}
    total = sum(raw.values())
    if total <= 0:
        return {burn_hotkey: 1.0}
    return {h: v / total for h, v in raw.items() if v > 0}
