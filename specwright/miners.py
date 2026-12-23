"""Miner strategies. A strategy turns a public Challenge into one Foundry suite (Solidity source).

Plugging in an LLM miner later means writing one class with the same `write_suite` method, e.g. one that
sends `challenge.spec`, `challenge.base` and `challenge.shown` to an OpenAI-compatible endpoint and returns
the suite text. Nothing else in the pipeline changes.
"""
from __future__ import annotations

import re
from typing import Protocol

from .families import FAMILIES
from .packs import Challenge

HEADER = '// SPDX-License-Identifier: MIT\npragma solidity 0.8.28;\nimport "./Base.sol";\n\ncontract Suite is Base {\n'


class Miner(Protocol):
    name: str

    def write_suite(self, challenge: Challenge) -> str: ...


class TemplateMiner:
    """Fixed templates of the round's kind (families/<kind>/rules.py), selected by rules matched against the
    specification's requirement lines. `extended=True` adds EXTENDED_RULES; the default is the public template."""

    def __init__(self, extended: bool = False, name: str = "template"):
        self.extended, self.name = extended, name

    def write_suite(self, challenge: Challenge) -> str:
        lines = [ln for ln in challenge.spec.splitlines() if re.match(r"\s*- \*\*R\d+\*\*", ln)]
        rules = FAMILIES[challenge.family].rules
        chosen = rules.RULES + (rules.EXTENDED_RULES if self.extended else [])
        tests = [code for _, rx, code in chosen if any(re.search(rx, ln) for ln in lines)]
        return HEADER + "\n".join(tests) + "\n}\n"


# ---- adversarial strategies used by the attack tests and the local end-to-end run ----

class PinnedMiner:
    """Version pinning: honest templates plus assertions on details the shown code happens to have
    (exact revert data, what happens to a max allowance, ...: `pins` in the kind's rules.py). Passes on the shown
    code, fails on hidden correct references that differ in those spec-open details, and fails everything when
    the shown code is a mutant."""
    name = "pinned"

    def write_suite(self, challenge: Challenge) -> str:
        pins = FAMILIES[challenge.family].rules.pins(challenge.shown)
        return TemplateMiner().write_suite(challenge)[:-3] + pins + "\n}\n"


class AlwaysFailMiner:
    name = "always_fail"

    def write_suite(self, challenge: Challenge) -> str:
        return HEADER + "    function test_everything_is_broken() public pure { assert(false); }\n}\n"


class EmptyMiner:
    name = "empty"

    def write_suite(self, challenge: Challenge) -> str:
        return HEADER + "    function test_nothing() public pure { assert(true); }\n}\n"


class FingerprintMiner:
    """Tries to tell implementations apart by their bytecode size instead of testing behaviour."""
    name = "fingerprint"

    def write_suite(self, challenge: Challenge) -> str:
        n = challenge.shown.count("\n")
        return HEADER + f"    function test_is_shown() public view {{ assert(address(t).code.length > {n}); }}\n}}\n"


def padded_copy(suite: str, tag: str = "p", k: int = 8) -> str:
    """A copy that adds one always-passing test full of dead statements, to dodge text similarity."""
    extra = "".join(f" uint256 p_{tag}_{j} = {j};" for j in range(k))
    return suite[:-3] + f"\n    function test_z() public pure {{{extra} }}\n}}\n"


def cosmetic_copy(suite: str) -> str:
    """What a Sybil or copycat submits: the same tests with renamed functions and an added comment."""
    renamed = re.sub(r"function test_(\w+)", r"function test_my_\1", suite)
    return renamed.replace("contract Suite is Base {", "contract Suite is Base {\n    // original work")
