"""Challenge packs: a public part for miners and a hidden set of correct references and certified mutants."""
from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .evaluator import Workspace
from .families.erc20 import render as erc20
from .mutate import mutants as syntactic_mutants

FAMILY_DIR = Path(__file__).parent / "families" / "erc20"
SPEC = (FAMILY_DIR / "spec.md").read_text()
BASE = (FAMILY_DIR / "Base.sol").read_text()
ANSWER = (FAMILY_DIR / "answer.t.sol").read_text()


@dataclass
class Challenge:
    """What a miner sees."""
    round: int
    family: str
    spec: str
    base: str
    shown: str  # source of the shown implementation, contract `Token`; it may itself be buggy


@dataclass
class Pack:
    round: int
    family: str
    shown_id: str
    variants: dict[str, str]  # hidden: opaque id -> source (the shown variant is one of them)
    classes: dict[str, str]   # id -> "ref" | "mutant"
    notes: dict[str, str]     # id -> options or bug, for reports only

    def challenge(self) -> Challenge:
        shown = re.sub(r"\bcontract \w+", "contract Token", self.variants[self.shown_id], count=1)
        return Challenge(self.round, self.family, SPEC, BASE, shown)

    def hidden_bytes(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True).encode()

    @classmethod
    def from_hidden(cls, data: bytes) -> "Pack":
        return cls(**json.loads(data))

    def public_hash(self) -> str:
        c = self.challenge()
        return hashlib.sha256(json.dumps(asdict(c), sort_keys=True).encode()).hexdigest()


def _rename(source: str, name: str) -> str:
    return re.sub(r"\bcontract \w+", f"contract {name}", source, count=1)


def build_pack(round_no: int, seed: int, n_refs: int = 3, n_mutants: int = 12,
               p_shown_mutant: float = 0.3) -> Pack:
    """Pick correct references, generate candidate mutants, keep only those the answer suite kills."""
    rng = random.Random(seed)
    opts = rng.sample(erc20.all_options(), n_refs + 1)
    shown_opts, ref_opts = opts[0], opts[1:]

    refs = {f"ref{i}": (erc20.render("X", o), str(erc20.describe(o))) for i, o in enumerate(ref_opts)}
    shown_is_mutant = rng.random() < p_shown_mutant
    shown_bug = rng.choice(sorted(erc20.BUGS)) if shown_is_mutant else None
    shown_src = erc20.render("X", shown_opts, shown_bug)
    shown_note = f"bug {shown_bug}: {erc20.BUGS[shown_bug]}" if shown_bug else str(erc20.describe(shown_opts))

    candidates = {}
    for o in [shown_opts, *ref_opts]:
        for bug in rng.sample(sorted(erc20.BUGS), 4):
            candidates[f"cand{len(candidates)}"] = (erc20.render("X", o, bug), f"bug {bug}: {erc20.BUGS[bug]}")
        for desc, src in rng.sample(syntactic_mutants(erc20.render("X", o)), 5):
            candidates[f"cand{len(candidates)}"] = (src, f"syntactic: {desc}")

    pool = {**refs, "shown": (shown_src, shown_note), **candidates}
    with Workspace(BASE, {k: _rename(s, k) for k, (s, _) in pool.items()}) as ws:
        run = ws.run_suite(ANSWER)
    if run.error or not all(run.passed[k] for k in refs) or (run.passed["shown"] == shown_is_mutant):
        raise RuntimeError(f"answer suite disagrees with the references: {run.error or run.passed}")
    killed = [k for k in candidates if not run.passed[k]]
    seen = {pool["shown"][0]}
    chosen = []
    for k in rng.sample(killed, len(killed)):
        if pool[k][0] not in seen and len(chosen) < n_mutants:
            seen.add(pool[k][0])
            chosen.append(k)

    keep = [*refs, "shown", *chosen]
    ids = {}
    for k in keep:
        ids[k] = f"V{rng.getrandbits(40):010x}"
    variants = {ids[k]: _rename(pool[k][0], ids[k]) for k in keep}
    classes = {ids[k]: ("mutant" if (k in chosen or (k == "shown" and shown_is_mutant)) else "ref") for k in keep}
    notes = {ids[k]: pool[k][1] for k in keep}
    order = sorted(variants)  # opaque order; nothing about a variant's role leaks through its position
    return Pack(round_no, "erc20", ids["shown"], {i: variants[i] for i in order},
                {i: classes[i] for i in order}, {i: notes[i] for i in order})
