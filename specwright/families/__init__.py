"""The kinds of contract a round can be about: one folder and one line in FAMILIES each.

A folder holds what everybody sees (spec.md, Base.sol, public_answer.t.sol, the template miner's rules.py), the maker of
correct and broken versions (render.py) and the SHA-256 of the owner's private answer. The kind is a property of the
round (`Pack.family`); validators, miners and the owner look everything up here.

Once a kind has been used on the subnet its spec.md, Base.sol, public_answer.t.sol and the RULES in rules.py must never
change: every validator and every replay judges the old rounds with them.
"""
from __future__ import annotations

from importlib import import_module
from pathlib import Path

HERE = Path(__file__).parent


class Family:
    def __init__(self, name: str, word: str, contract: str, shared_harness: bool = True):
        folder = HERE / name
        self.name, self.word, self.contract = name, word, contract  # contract: the name of the shown implementation
        self.spec = (folder / "spec.md").read_text()
        self.base = (HERE / "harness.sol").read_text() + "\n" if shared_harness else ""
        self.base += (folder / "Base.sol").read_text()
        self.public_answer = (folder / "public_answer.t.sol").read_text()
        self.private_answer_sha256 = (folder / "private_answer.sha256").read_text().strip()
        self.render = import_module(f"{__name__}.{name}.render")
        self.rules = import_module(f"{__name__}.{name}.rules")


FAMILIES = {f.name: f for f in (
    Family("erc20", "token", "Token", shared_harness=False),
    Family("lending", "lending pool", "Pool"),
    Family("vesting", "pay plan", "Plan"),
    Family("auction", "auction", "Auction"),
)}
