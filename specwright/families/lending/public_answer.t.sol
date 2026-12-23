// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import "./Base.sol";

// Public answer suite: checks the rules of spec.md, though not every case of them, and nothing that spec.md leaves
// open. It is a known public solution: validators score it every round and a miner submitting it (or its results) earns
// nothing. Mutants are certified by the owner's private answer suite, which is stronger and not in this repository.
contract Suite is Base {
    function test_R1_R2_gold_in_and_out(uint256 x) public {
        x = bound(x, 1, PURSE);
        vm.startPrank(ALICE);
        t.deposit(x);
        assert(t.goldOf(ALICE) == x && gold.balanceOf(address(t)) == x);
        vm.expectRevert();
        t.withdraw(x + 1);
        t.withdraw(x);
        vm.stopPrank();
        assert(t.goldOf(ALICE) == 0 && gold.balanceOf(ALICE) == PURSE);
    }

    function test_R3_borrow(uint256 x) public {
        x = bound(x, 1, PURSE / 2);
        vm.startPrank(ALICE);
        t.deposit(PURSE);
        t.borrow(x);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == x && coin.balanceOf(ALICE) == PURSE + x);
        assert(coin.balanceOf(address(t)) == POOL_COINS - x);
    }

    function test_R4_limit_of_each_person() public {
        vm.prank(BOB);
        t.deposit(9000);
        vm.startPrank(ALICE);
        t.deposit(2000);
        t.borrow(600);
        vm.expectRevert();
        t.borrow(401);
        t.borrow(400);
        vm.expectRevert();
        t.withdraw(1);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == 1000 && t.debtOf(BOB) == 0);
    }

    function test_R5_R6_interest_and_repayment() public {
        vm.startPrank(ALICE);
        t.deposit(PURSE);
        t.borrow(1000e18);
        vm.warp(START + 365 days);
        assert(t.debtOf(ALICE) == 1100e18);
        t.repay(ALICE, 300e18);
        assert(t.debtOf(ALICE) == 800e18);
        t.repay(ALICE, 800e18);
        vm.warp(START + 900 days);
        assert(t.debtOf(ALICE) == 0);
        t.withdraw(PURSE);
        vm.stopPrank();
    }

    function test_R7_collect() public {
        vm.prank(ALICE);
        vm.expectRevert();
        t.collect(1);
        t.collect(POOL_COINS);
        assert(coin.balanceOf(address(this)) == PURSE + POOL_COINS && coin.balanceOf(address(t)) == 0);
    }

    function test_R8_an_empty_pool_lends_nothing() public {
        t.collect(POOL_COINS);
        vm.startPrank(ALICE);
        t.deposit(1000);
        vm.expectRevert();
        t.borrow(1);
        vm.stopPrank();
    }
}
