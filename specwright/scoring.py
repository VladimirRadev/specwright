"""Scoring as designed: false alarm -> 0, each mutant's point split among its killers, identical results
count once (earliest commitment), replays excluded, moving average, weights on the margin over the best
public suite."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import cache

from .families import FAMILIES

NEAR_DUPLICATE = 0.9
MIN_OWN, OWN_SHARE = 8, 0.75  # a padded copy: see `copied`
EMA_ALPHA = 0.1
PUBLIC_TEMPLATE = "public template"
PUBLIC_ANSWER = "public answer suite"
PUBLIC = (PUBLIC_TEMPLATE, PUBLIC_ANSWER)


def public_suites(kind: str) -> dict[str, str]:
    """Suites anyone can submit in a round of this kind: the public template miner's output and the public answer."""
    from .miners import TemplateMiner
    from .packs import Challenge
    family = FAMILIES[kind]
    return {PUBLIC_TEMPLATE: TemplateMiner().write_suite(Challenge(0, kind, family.spec, family.base, "")),
            PUBLIC_ANSWER: family.public_answer}


def _strip_comments(src: str) -> str:
    return re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", " ", src, flags=re.S))


def _statements(src: str) -> set[str]:
    code = re.sub(r"\bfunction\s+test\w*", "function test", _strip_comments(src))
    code = re.sub(r"\s+", " ", code)
    return {s.strip() for s in re.split(r"[;{}]", code) if s.strip()}


def fingerprint(src: str) -> str:
    return hashlib.sha256("\n".join(sorted(_statements(src))).encode()).hexdigest()


def similarity(a: str, b: str) -> float:
    sa, sb = _statements(a), _statements(b)
    return len(sa & sb) / max(1, len(sa | sb))


def containment(inner: str, outer: str) -> float:
    """Share of `inner`'s statements that also appear in `outer` (padding does not lower it)."""
    si = _statements(inner)
    return len(si & _statements(outer)) / max(1, len(si))


@cache
def _public_statements() -> frozenset[str]:
    return frozenset(s for kind in FAMILIES for src in public_suites(kind).values() for s in _statements(src))


def copied(earlier: str, later: str) -> bool:
    """Is `later` the text of `earlier` again? Either nearly all statements are the same (Jaccard >= 0.9), or `later` is
    a padded copy: it contains >= 90% of the statements of `earlier`, among them >= 75% of those that stand in no public
    suite. There must be at least 8 of those, or a tiny suite of common statements would turn every later one into a copy."""
    own = _statements(earlier) - _public_statements()
    return similarity(earlier, later) >= NEAR_DUPLICATE or (
        len(own) >= MIN_OWN and len(own & _statements(later)) >= OWN_SHARE * len(own) and containment(earlier, later) >= NEAR_DUPLICATE)


@dataclass
class Entry:
    hotkey: str
    commit_block: int
    suite: str


def seed_history(history: dict) -> None:
    """The public suites of every kind count as published before round 1."""
    for kind in FAMILIES:
        for name, src in public_suites(kind).items():
            history.setdefault(fingerprint(src), (name, 0, src))


def exclusions(entries: list[Entry], history: dict, round_no: int) -> dict[str, str]:
    """Replays: a suite that is `copied` from a public suite or from a suite another hotkey published in an earlier
    round. Building on a public suite is allowed; matching it is not. A suite the hotkey published itself is compared
    only with those published up to then: a later look-alike cannot take its points. `history` maps
    fingerprint -> (publisher, round, suite)."""
    out = {}
    for e in entries:
        mine = history.get(fingerprint(e.suite))
        first = mine[1] if mine and mine[0] == e.hotkey else round_no
        for publisher, rnd, src in history.values():
            if publisher == e.hotkey or rnd >= round_no or rnd > first:
                continue
            if copied(src, e.suite):
                out[e.hotkey] = f"replay of {publisher} from round {rnd}"
                break
    return out


def remember(history: dict, entries: list[Entry], round_no: int) -> None:
    """Record evaluated, non-duplicate suites so later copies by other hotkeys count as replays. Of look-alikes in one
    round only the one committed first is recorded; otherwise they would shut each other out for good."""
    for e in sorted(entries, key=lambda e: (e.commit_block, e.hotkey)):
        if not any(rnd == round_no and publisher != e.hotkey and (copied(src, e.suite) or copied(e.suite, src))
                   for publisher, rnd, src in history.values()):
            history.setdefault(fingerprint(e.suite), (e.hotkey, round_no, e.suite))


def behaviour_duplicates(passed: dict[str, dict[str, bool]], blocks: dict[str, int]) -> dict[str, str]:
    """Suites with identical pass/fail results are one entry; the earliest commitment keeps it.
    Returns {duplicate: original}. Public suites count as committed before everyone (block -1)."""
    first: dict[tuple, str] = {}
    out = {}
    for who in sorted(passed, key=lambda w: (blocks.get(w, -1), w)):
        key = tuple(sorted(passed[who].items()))
        if key in first:
            out[who] = first[key]
        else:
            first[key] = who
    return out


def challenge_scores(passed: dict[str, dict[str, bool]], classes: dict[str, str]) -> dict[str, dict]:
    """passed[participant][variant] is True when every test passed on that variant (missing = not run).

    A participant that fails on (or did not reach) any correct reference is invalid and scores 0. Each
    mutant is worth 1 / (number of valid participants that kill it); the total is divided by the number of
    mutants, so a perfect, unique suite scores 1.0.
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
    """w ~ max(0, E - E_base)^2. If nobody beats the best public suite, everything goes to `burn_hotkey`
    (the owner's hotkey; the chain burns miner emission sent there)."""
    raw = {h: max(0.0, e - baseline) ** 2 for h, e in averages.items()}
    total = sum(raw.values())
    if total <= 0:
        return {burn_hotkey: 1.0}
    return {h: v / total for h, v in raw.items() if v > 0}
