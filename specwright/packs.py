"""Challenge packs: a public part for miners and a hidden set of correct references and certified mutants."""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .evaluator import Workspace
from .families import FAMILIES
from .mutate import mutants as syntactic_mutants

# The owner's private answers, one file <kind>_private_answer.t.sol each, mode 0600, never published.
PRIVATE_ANSWERS = os.environ.get("SW_PRIVATE_ANSWERS", "~/.config/hackathons/bittensor")


def private_answer_path(kind: str) -> Path:
    return Path(PRIVATE_ANSWERS).expanduser() / f"{kind}_private_answer.t.sol"


def load_private_answer(kind: str) -> str:
    """The owner's private answer suite for one kind; refuses a file whose hash differs from the published one."""
    p = private_answer_path(kind)
    src = p.read_text()
    if hashlib.sha256(src.encode()).hexdigest() != FAMILIES[kind].private_answer_sha256:
        raise RuntimeError(f"{p} does not match the published private answer hash")
    return src


@dataclass
class Challenge:
    """What a miner sees."""
    round: int
    family: str
    spec: str
    base: str
    shown: str  # source of the shown implementation (contract `Token` in a token round); it may itself be buggy

    def to_json(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True).encode()

    @classmethod
    def from_json(cls, data: bytes) -> "Challenge":
        return cls(**json.loads(data))


@dataclass
class Pack:
    round: int
    family: str
    shown_id: str
    variants: dict[str, str]  # hidden: opaque id -> source (the shown variant is one of them)
    classes: dict[str, str]   # id -> "ref" | "mutant"
    notes: dict[str, str]     # id -> options or bug, for reports only

    def challenge(self) -> Challenge:
        family = FAMILIES[self.family]
        return Challenge(self.round, self.family, family.spec, family.base, _rename(self.variants[self.shown_id], family.contract))

    def refs(self) -> list[str]:
        return [v for v, c in self.classes.items() if c == "ref"]

    def hidden_bytes(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True).encode()

    @classmethod
    def from_hidden(cls, data: bytes) -> "Pack":
        return cls(**json.loads(data))


def _shared(options: list) -> bool:
    """Do all the picked implementations agree on some point that the specification leaves open?"""
    return any(len({getattr(o, f.name) for o in options}) == 1 for f in fields(options[0]))


def _rename(source: str, name: str) -> str:
    return re.sub(r"\bcontract \w+", f"contract {name}", source, count=1)


def build_pack(round_no: int, seed: int, answer: str, n_refs: int = 3, n_mutants: int = 18,
               p_shown_mutant: float = 0.3, kind: str = "erc20") -> Pack:
    """Pick correct references and candidate mutants of one kind; keep only mutants the `answer` suite kills.
    Production passes the private answer suite (`load_private_answer(kind)`); tests pass a stand-in."""
    rng, family = random.Random(seed), FAMILIES[kind].render
    opts = rng.sample(family.all_options(), n_refs + 1)
    while _shared(opts):  # else a suite that demands a detail of the shown code could pass by luck
        opts = rng.sample(family.all_options(), n_refs + 1)
    shown_opts, ref_opts = opts[0], opts[1:]

    refs = {f"ref{i}": (family.render("X", o), str(asdict(o))) for i, o in enumerate(ref_opts)}
    shown_is_mutant = rng.random() < p_shown_mutant
    shown_bug = rng.choice(sorted(family.BUGS)) if shown_is_mutant else None
    shown_src = family.render("X", shown_opts, shown_bug)
    shown_note = f"bug {shown_bug}: {family.BUGS[shown_bug]}" if shown_bug else str(asdict(shown_opts))

    bug_cands, syn_cands = {}, {}
    for bug in sorted(family.BUGS):  # every bug type once, on a random implementation style
        bug_cands[f"bug_{bug}"] = (family.render("X", rng.choice(opts), bug), f"bug {bug}: {family.BUGS[bug]}")
    for o in opts:
        for desc, src in rng.sample(syntactic_mutants(family.render("X", o)), 2):
            syn_cands[f"syn{len(syn_cands)}"] = (src, f"syntactic: {desc}")

    pool = {**refs, "shown": (shown_src, shown_note), **bug_cands, **syn_cands}
    with Workspace(FAMILIES[kind].base, {k: _rename(s, k) for k, (s, _) in pool.items()}, refs=list(refs)) as ws:
        run = ws.run_suite(answer, budget=None)
    if run.error or run.false_alarm or set(run.passed) != set(pool) or run.passed["shown"] == shown_is_mutant:
        raise RuntimeError(f"answer suite disagrees with the references: {run.error or run.passed}")
    seen = {shown_src}
    chosen = []
    for group in (bug_cands, syn_cands):  # certified bug types first, then syntactic mutants
        for k in rng.sample(sorted(group), len(group)):
            if not run.passed[k] and pool[k][0] not in seen and len(chosen) < n_mutants:
                seen.add(pool[k][0])
                chosen.append(k)

    keep = [*refs, "shown", *chosen]
    ids = {k: f"V{rng.getrandbits(40):010x}" for k in keep}
    classes = {ids[k]: ("mutant" if (k in chosen or (k == "shown" and shown_is_mutant)) else "ref") for k in keep}
    order = sorted(ids.values())  # opaque order; nothing about a variant's role leaks through its position
    variants = {ids[k]: _rename(pool[k][0], ids[k]) for k in keep}
    notes = {ids[k]: pool[k][1] for k in keep}
    return Pack(round_no, kind, ids["shown"], {i: variants[i] for i in order},
                {i: classes[i] for i in order}, {i: notes[i] for i in order})
