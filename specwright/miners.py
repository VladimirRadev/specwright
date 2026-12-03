"""Miner strategies. A strategy turns a public Challenge into one Foundry suite (Solidity source).

Plugging in an LLM miner later means writing one class with the same `write_suite` method, e.g. one that
sends `challenge.spec`, `challenge.base` and `challenge.shown` to an OpenAI-compatible endpoint and returns
the suite text. Nothing else in the pipeline changes.
"""
from __future__ import annotations

import re
from typing import Protocol

from .packs import Challenge

HEADER = '// SPDX-License-Identifier: MIT\npragma solidity 0.8.28;\nimport "./Base.sol";\n\ncontract Suite is Base {\n'


class Miner(Protocol):
    name: str

    def write_suite(self, challenge: Challenge) -> str: ...


# (rule id, regex on a requirement line of the spec, test template). Templates use only the harness.
RULES = [
    ("supply", r"`totalSupply\(\)` returns", """
    function test_supply_is_fixed() public view {
        assert(t.totalSupply() == SUPPLY);
        assert(t.balanceOf(address(this)) == SUPPLY);
    }"""),
    ("moves", r"moves exactly", """
    function test_transfer_moves_exact_amount(uint256 amount) public {
        amount = bound(amount, 0, SUPPLY);
        assert(t.transfer(ALICE, amount));
        assert(t.balanceOf(ALICE) == amount);
        assert(t.balanceOf(address(this)) == SUPPLY - amount);
        assert(t.totalSupply() == SUPPLY);
    }"""),
    ("overdraw", r"MUST revert if `amount` exceeds the caller's balance", """
    function test_overdraw_reverts_but_whole_balance_moves() public {
        t.transfer(ALICE, 10);
        vm.startPrank(ALICE);
        vm.expectRevert();
        t.transfer(BOB, 11);
        assert(t.transfer(BOB, 10));
        vm.stopPrank();
        assert(t.balanceOf(BOB) == 10);
    }"""),
    ("self", r"transfer to the sender itself", """
    function test_self_transfer_keeps_balance() public {
        t.transfer(address(this), 1234);
        assert(t.balanceOf(address(this)) == SUPPLY);
        assert(t.totalSupply() == SUPPLY);
    }"""),
    ("events", r"MUST emit `Transfer", """
    function test_transfer_emits_event() public {
        vm.expectEmit(true, true, false, true);
        emit Transfer(address(this), BOB, 5);
        t.transfer(BOB, 5);
    }"""),
    ("approve", r"`approve\(spender, amount\)` sets", """
    function test_approve_overwrites_and_emits() public {
        assert(t.approve(BOB, 100));
        vm.expectEmit(true, true, false, true);
        emit Approval(address(this), BOB, 30);
        assert(t.approve(BOB, 30));
        assert(t.allowance(address(this), BOB) == 30);
    }"""),
    ("transferFrom", r"`transferFrom\(from, to, amount\)` called by a spender", """
    function test_transferFrom_moves_and_checks() public {
        t.transfer(ALICE, 50);
        vm.prank(ALICE);
        t.approve(BOB, 20);
        vm.expectEmit(true, true, false, true);
        emit Transfer(ALICE, CAROL, 20);
        vm.prank(BOB);
        assert(t.transferFrom(ALICE, CAROL, 20));
        assert(t.balanceOf(CAROL) == 20 && t.balanceOf(ALICE) == 30);
        vm.prank(BOB);
        vm.expectRevert();
        t.transferFrom(ALICE, CAROL, 1);
        vm.prank(CAROL);
        vm.expectRevert();
        t.transferFrom(ALICE, CAROL, 1);
    }"""),
    ("spend", r"decreases the allowance by exactly", """
    function test_allowance_decreases(uint256 amount) public {
        amount = bound(amount, 0, 1000);
        t.approve(BOB, 1000);
        vm.prank(BOB);
        t.transferFrom(address(this), ALICE, amount);
        assert(t.allowance(address(this), BOB) == 1000 - amount);
    }"""),
    ("zero", r"Transfers of 0 MUST be treated as normal", """
    function test_zero_transfer_is_normal() public {
        vm.expectEmit(true, true, false, true);
        emit Transfer(address(this), BOB, 0);
        assert(t.transfer(BOB, 0));
    }"""),
]
# Rules beyond the public template: what a miner adds by reading the spec more carefully. The public
# template's output is a known public suite (validators score it and nobody earns for matching it).
EXTENDED_RULES = [
    ("self_from", r"transfer to the sender itself", """
    function test_self_transferFrom_keeps_balance() public {
        t.transfer(ALICE, 40);
        vm.prank(ALICE);
        t.approve(BOB, 40);
        vm.prank(BOB);
        assert(t.transferFrom(ALICE, ALICE, 40));
        assert(t.balanceOf(ALICE) == 40 && t.totalSupply() == SUPPLY);
    }"""),
    ("zero_from", r"Transfers of 0 MUST be treated as normal", """
    function test_zero_transferFrom_is_normal() public {
        vm.expectEmit(true, true, false, true);
        emit Transfer(address(this), CAROL, 0);
        vm.prank(BOB);
        assert(t.transferFrom(address(this), CAROL, 0));
    }"""),
    ("from_whole", r"exceeds the balance of `from`", """
    function test_transferFrom_whole_balance_then_overdraw() public {
        t.transfer(ALICE, 25);
        vm.prank(ALICE);
        t.approve(BOB, 100);
        vm.startPrank(BOB);
        assert(t.transferFrom(ALICE, CAROL, 25));
        vm.expectRevert();
        t.transferFrom(ALICE, CAROL, 1);
        vm.stopPrank();
    }"""),
]


class TemplateMiner:
    """Fixed templates selected by rules matched against the specification's requirement lines.
    `extended=True` adds EXTENDED_RULES; the default is the public template."""

    def __init__(self, extended: bool = False, name: str = "template"):
        self.rules = RULES + (EXTENDED_RULES if extended else [])
        self.name = name

    def write_suite(self, challenge: Challenge) -> str:
        lines = [ln for ln in challenge.spec.splitlines() if re.match(r"\s*- \*\*R\d+\*\*", ln)]
        tests = [code for _, rx, code in self.rules if any(re.search(rx, ln) for ln in lines)]
        return HEADER + "\n".join(tests) + "\n}\n"


# ---- adversarial strategies used by the attack tests and the local end-to-end run ----

class PinnedMiner:
    """Version pinning: honest templates plus assertions on details the shown code happens to have
    (exact revert data, what happens to a max allowance). Passes on the shown code, fails on hidden
    correct references that differ in those spec-open details, and fails everything when the shown
    code is a mutant."""
    name = "pinned"

    def write_suite(self, challenge: Challenge) -> str:
        shown = challenge.shown
        if 'require(b >= amount, "ERC20: balance")' in shown or '"ERC20: balance"' in shown:
            expect = 'vm.expectRevert(bytes("ERC20: balance"));'
        elif "ERC20Balance()" in shown:
            expect = 'vm.expectRevert(bytes4(keccak256("ERC20Balance()")));'
        else:
            expect = 'vm.expectRevert(bytes(""));'
        max_stays = "type(uint256).max)" in shown
        pins = f"""
    function test_pinned_revert_data() public {{
        {expect}
        vm.prank(ALICE);
        t.transfer(BOB, 1);
    }}
    function test_pinned_max_allowance() public {{
        t.approve(BOB, type(uint256).max);
        vm.prank(BOB);
        t.transferFrom(address(this), ALICE, 7);
        assert(t.allowance(address(this), BOB) {"==" if max_stays else "<"} type(uint256).max);
    }}"""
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
