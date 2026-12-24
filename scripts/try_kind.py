"""Try a kind of contract before it goes to the subnet. Needs the owner's private answers; no chain, no network.

  python scripts/try_kind.py versions lending        # every correct version and every bug against the four fair suites
  python scripts/try_kind.py rounds lending 10       # ten rounds with the honest miner and the four cheaters
  python scripts/try_kind.py rounds erc20,lending 20 # kinds in turn, one validator memory for all of them

`versions` must show: every fair suite passes on every correct version, the private answer catches every bug, the public
answer misses some, and what a strict reader would demand in addition fails on correct versions.
`rounds` runs the owner's pack builder, the strategies of scripts/neuron.py and the validator's scoring in one process.
"""
from __future__ import annotations

import random
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from neuron import STRATEGIES  # noqa: E402

from specwright import protocol, scoring  # noqa: E402
from specwright.evaluator import Workspace  # noqa: E402
from specwright.families import FAMILIES  # noqa: E402
from specwright.miners import HEADER, TemplateMiner  # noqa: E402
from specwright.mutate import mutants  # noqa: E402
from specwright.packs import Challenge, build_pack, load_private_answer  # noqa: E402
from specwright.validator import Submission, ValidatorState, score_round  # noqa: E402

WHO = {"miner1": "template", "sybil": "sybil", "copier": "copier", "pinned": "pinned", "fingerprint": "fingerprint"}
WORKERS = 4


def fair_suites(kind: str) -> dict[str, str]:
    family = FAMILIES[kind]
    honest = TemplateMiner(extended=True).write_suite(Challenge(0, kind, family.spec, family.base, ""))
    return {**scoring.public_suites(kind), "miner1": honest}


def matrix(kind: str, variants: dict[str, str], suites: dict[str, str]) -> dict[str, dict[str, bool]]:
    """suite -> variant -> every test passed. The variants are split over a few workspaces that run side by side."""
    ids = sorted(variants)

    def part(k: int) -> dict:
        mine = {v: variants[v] for v in ids[k::WORKERS]}
        if not mine:
            return {name: {} for name in suites}
        with Workspace(FAMILIES[kind].base, mine) as ws:
            runs = {name: ws.run_suite(src, budget=None) for name, src in suites.items()}
        for name, run in runs.items():
            if run.error or run.timed_out:
                raise RuntimeError(f"{kind}, {name}: {run.error or 'timed out'}")
        return {name: run.passed for name, run in runs.items()}

    with ThreadPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(part, range(WORKERS)))
    return {name: {v: ok for p in parts for v, ok in p[name].items()} for name in suites}


def correct_versions(kind: str, step: int = 1) -> dict[str, object]:
    return {f"R{i}": o for i, o in enumerate(FAMILIES[kind].render.all_options()) if i % step == 0}


def false_alarms(kind: str, suites: dict[str, str], step: int = 1) -> dict[str, list]:
    """suite -> the correct versions it calls broken; must be empty."""
    options, render = correct_versions(kind, step), FAMILIES[kind].render.render
    got = matrix(kind, {v: render(v, o) for v, o in options.items()}, suites)
    return {name: [options[v] for v, ok in row.items() if not ok] for name, row in got.items()}


def missed_bugs(kind: str, suites: dict[str, str], styles: int = 4) -> dict[str, dict[str, int]]:
    """suite -> bug -> on how many of `styles` ways to write the contract the suite does not see the bug."""
    family, rng, variants = FAMILIES[kind].render, random.Random(kind), {}
    for i, bug in enumerate(sorted(family.BUGS)):
        for k, o in enumerate(rng.sample(family.all_options(), styles)):
            variants[f"M{i}_{k}"] = family.render(f"M{i}_{k}", o, bug)
    got = matrix(kind, variants, suites)
    return {name: Counter({bug: n for i, bug in enumerate(sorted(family.BUGS)) if (n := sum(row[f"M{i}_{k}"] for k in range(styles)))})
            for name, row in got.items()}


def strict_claims(kind: str) -> dict[str, tuple[int, int]]:
    """claim -> (correct versions it accepts, correct versions it calls broken). Raises if a claim does not follow the
    option it belongs to: then the option would not be a difference that a suite can see."""
    render, options = FAMILIES[kind].render.render, correct_versions(kind)
    strict = {(field, value): code for field, tests in getattr(FAMILIES[kind].rules, "STRICT", {}).items() for value, code in tests.items()}
    if not strict:
        return {}
    got = matrix(kind, {v: render(v, o) for v, o in options.items()},
                 {f"{f}={v}": HEADER + code + "\n}\n" for (f, v), code in strict.items()})
    for field, value in strict:
        wrong = [o for v, o in options.items() if got[f"{field}={value}"][v] != (getattr(o, field) == value)]
        if wrong:
            raise RuntimeError(f"{kind}: the claim {field}={value} does not follow the option: {wrong[0]}")
    return {name: (sum(row.values()), len(row) - sum(row.values())) for name, row in got.items()}


def syntactic(kind: str, step: int = 24) -> tuple[int, int]:
    """(small random changes that compile, those the private answer catches), over every `step`-th correct version."""
    family = FAMILIES[kind].render
    sources = [src for o in family.all_options()[::step] for _, src in mutants(family.render("X", o))]
    variants = {f"S{i}": src.replace("contract X", f"contract S{i}", 1) for i, src in enumerate(sources)}
    row = matrix(kind, variants, {"private": load_private_answer(kind)})["private"]
    return len(row), sum(not ok for ok in row.values())


def versions(kind: str) -> None:
    family, suites = FAMILIES[kind], {**fair_suites(kind), "private answer": load_private_answer(kind)}
    options = family.render.all_options()
    texts = {family.render.render("X", o) for o in options}
    alarms = false_alarms(kind, suites)
    print(f"{kind}: {len(options)} correct versions, {len(texts)} different texts, {max(map(len, texts)):,} characters at most")
    for name, fell in alarms.items():
        print(f"  {name:20s} passes on {len(options) - len(fell)} of {len(options)}{'  FALSE ALARM: ' + str(fell[0]) if fell else ''}")
    bugs = missed_bugs(kind, suites)
    print(f"{len(family.render.BUGS)} bugs, each written in 4 ways:")
    for name, missed in bugs.items():
        print(f"  {name:20s} catches {len(family.render.BUGS) - len(missed)}, misses {dict(missed) or 'none'}")
    if claims := strict_claims(kind):  # the token's two are part of its pinned attacker
        print("What the rules leave open; a suite that demands it is wrong (accepted by / fails on correct versions):")
    for claim, (accepts, fails) in claims.items():
        print(f"  {claim:20s} {accepts} / {fails}")
    total, caught = syntactic(kind)
    print(f"{total} small random changes compile, the private answer catches {caught}; the others are never used")


def rounds(kinds: list[str], n: int) -> list[dict]:
    """One line per round; returns what a report needs."""
    salt, out = "5a" * 32, []
    with tempfile.TemporaryDirectory(prefix="sw-try-") as tmp:
        path = Path(tmp) / "state.json"
        for r in range(1, n + 1):
            kind, state = kinds[r % len(kinds)], ValidatorState.load(path)  # as a validator does: from its file
            pack = build_pack(r, random.getrandbits(64), load_private_answer(kind), kind=kind)
            subs = []
            for i, (who, strategy) in enumerate(WHO.items()):
                suite = STRATEGIES[strategy]().write_suite(pack.challenge())
                subs.append(Submission(who, 10 + i, protocol.commitment_hash(who, r, salt, suite), salt, suite))
            report = score_round(state, pack, subs, 100)
            state.save(path)
            pay = scoring.weights(state.averages, state.baseline_average or 0.0, "owner")
            size = len(protocol.seal(pack.hidden_bytes(), protocol.reveal_round_for(time.time())))
            out.append({"round": r, "kind": kind, "report": report, "pay": pay, "sealed": size,
                        "shown": pack.classes[pack.shown_id]})
            cells = [f"{w} {report[w]['score']:.3f} {report[w].get('kills', '-')}/{report[w].get('mutants', '-')}" for w in ("miner1", *scoring.PUBLIC)]
            print(f"round {r:3d} {kind:8s} shown {pack.classes[pack.shown_id]:6s} " + "  ".join(cells) + "  | "
                  + "  ".join(f"{w} {report[w]['score']:.3f} ({report[w]['reason']})" for w in WHO if w != "miner1")
                  + f"  | pay {pay}  sealed {size:,} bytes", flush=True)
    for kind in dict.fromkeys(kinds):
        mine = [o for o in out if o["kind"] == kind]
        points = [o["report"]["miner1"]["score"] for o in mine]
        cheat = [o["report"][w]["score"] for o in mine for w in WHO if w != "miner1"]
        print(f"{kind}: {len(mine)} rounds, miner1 valid in {sum(o['report']['miner1'].get('valid', False) for o in mine)}, "
              f"{min(points):.3f} to {max(points):.3f} points, better than both public suites in "
              f"{sum(o['report']['miner1']['score'] > max(o['report'][p]['score'] for p in scoring.PUBLIC) for o in mine)}; "
              f"{len(cheat)} tries of the cheaters, {sum(c > 0 for c in cheat)} with points")
    return out


def main() -> None:
    what, kinds, *rest = sys.argv[1:] or ["", ""]
    if what == "versions":
        for kind in kinds.split(","):
            versions(kind)
    elif what == "rounds" and rest:
        rounds(kinds.split(","), int(rest[0]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
