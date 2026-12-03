"""Challenge packs: a public part for miners and a hidden set of correct references and certified mutants."""
from __future__ import annotations

import hashlib
import json
import os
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
PUBLIC_ANSWER = (FAMILY_DIR / "public_answer.t.sol").read_text()
PRIVATE_ANSWER_SHA256 = (FAMILY_DIR / "private_answer.sha256").read_text().strip()
PRIVATE_ANSWER_PATH = "~/.config/hackathons/bittensor/erc20_private_answer.t.sol"  # mode 0600, never published


def load_private_answer(path: str | None = None) -> str:
    """The owner's private answer suite; refuses a file whose hash differs from the published one."""
    p = Path(path or os.environ.get("SW_PRIVATE_ANSWER", PRIVATE_ANSWER_PATH)).expanduser()
    src = p.read_text()
    if hashlib.sha256(src.encode()).hexdigest() != PRIVATE_ANSWER_SHA256:
        raise RuntimeError(f"{p} does not match the published private answer hash")
    return src


@dataclass
class Challenge:
    """What a miner sees."""
    round: int
    family: str
    spec: str
    base: str
    shown: str  # source of the shown implementation, contract `Token`; it may itself be buggy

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
        shown = re.sub(r"\bcontract \w+", "contract Token", self.variants[self.shown_id], count=1)
        return Challenge(self.round, self.family, SPEC, BASE, shown)

    def refs(self) -> list[str]:
        return [v for v, c in self.classes.items() if c == "ref"]

    def hidden_bytes(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True).encode()

    @classmethod
    def from_hidden(cls, data: bytes) -> "Pack":
        return cls(**json.loads(data))


def _rename(source: str, name: str) -> str:
    return re.sub(r"\bcontract \w+", f"contract {name}", source, count=1)


def build_pack(round_no: int, seed: int, answer: str, n_refs: int = 3, n_mutants: int = 18,
               p_shown_mutant: float = 0.3) -> Pack:
    """Pick correct references and candidate mutants; keep only mutants the `answer` suite kills.
    Production passes the private answer suite (`load_private_answer()`); tests pass a stand-in."""
    rng = random.Random(seed)
    opts = rng.sample(erc20.all_options(), n_refs + 1)
    shown_opts, ref_opts = opts[0], opts[1:]

    refs = {f"ref{i}": (erc20.render("X", o), str(erc20.describe(o))) for i, o in enumerate(ref_opts)}
    shown_is_mutant = rng.random() < p_shown_mutant
    shown_bug = rng.choice(sorted(erc20.BUGS)) if shown_is_mutant else None
    shown_src = erc20.render("X", shown_opts, shown_bug)
    shown_note = f"bug {shown_bug}: {erc20.BUGS[shown_bug]}" if shown_bug else str(erc20.describe(shown_opts))

    bug_cands, syn_cands = {}, {}
    for bug in sorted(erc20.BUGS):  # every bug type once, on a random implementation style
        bug_cands[f"bug_{bug}"] = (erc20.render("X", rng.choice(opts), bug), f"bug {bug}: {erc20.BUGS[bug]}")
    for o in opts:
        for desc, src in rng.sample(syntactic_mutants(erc20.render("X", o)), 2):
            syn_cands[f"syn{len(syn_cands)}"] = (src, f"syntactic: {desc}")

    pool = {**refs, "shown": (shown_src, shown_note), **bug_cands, **syn_cands}
    with Workspace(BASE, {k: _rename(s, k) for k, (s, _) in pool.items()}, refs=list(refs)) as ws:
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
    return Pack(round_no, "erc20", ids["shown"], {i: variants[i] for i in order},
                {i: classes[i] for i in order}, {i: notes[i] for i in order})
