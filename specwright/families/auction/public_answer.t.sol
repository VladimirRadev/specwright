// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import "./Base.sol";

// Public answer suite: checks the rules of spec.md, though not every case of them, and nothing that spec.md leaves
// open. It is a known public solution: validators score it every round and a miner submitting it (or its results) earns
// nothing. Mutants are certified by the owner's private answer suite, which is stronger and not in this repository.
contract Suite is Base {
    function test_R1_R2_bids(uint256 a, uint256 b) public {
        a = bound(a, MINIMUM, PURSE - 1);
        b = bound(b, a + 1, PURSE);
        vm.startPrank(ALICE);
        vm.expectRevert();
        t.bid(99);
        t.bid(a);
        vm.stopPrank();
        assert(t.leader() == ALICE && t.price() == a && coin.balanceOf(address(t)) == a);
        vm.startPrank(BOB);
        vm.expectRevert();
        t.bid(a);
        t.bid(b);
        vm.stopPrank();
        assert(t.leader() == BOB && t.price() == b && coin.balanceOf(BOB) == PURSE - b);
    }

    function test_R2_exactly_the_minimum() public {
        vm.prank(BOB);
        t.bid(100);
        assert(t.leader() == BOB && t.price() == 100);
    }

    function test_R3_R4_closing_time() public {
        assert(t.closes() == START + DURATION);
        vm.prank(ALICE);
        t.bid(150);
        assert(t.closes() == START + DURATION);
        vm.warp(START + DURATION - 1 minutes);
        vm.prank(BOB);
        t.bid(160);
        assert(t.closes() >= block.timestamp + EXTENSION);
        vm.warp(START + 2 * DURATION);
        vm.prank(ALICE);
        vm.expectRevert();
        t.bid(170);
    }

    function test_R5_R6_refund() public {
        vm.prank(ALICE);
        t.bid(1000);
        vm.prank(CAROL);
        t.bid(2000);
        assert(t.refundOf(ALICE) == 1000 && t.refundOf(CAROL) == 0);
        vm.prank(ALICE);
        t.refund();
        assert(t.refundOf(ALICE) == 0 && coin.balanceOf(ALICE) == PURSE);
    }

    function test_R7_R9_finish() public {
        vm.prank(CAROL);
        t.bid(2000);
        vm.expectRevert();
        t.finish();
        vm.warp(START + DURATION);
        vm.prank(BOB);
        t.finish();
        assert(item.balanceOf(CAROL) == 1 && coin.balanceOf(address(this)) == PURSE + 2000);
        assert(coin.balanceOf(address(t)) == 0);
        vm.expectRevert();
        t.finish();
    }

    function test_R8_no_bid() public {
        vm.warp(START + 3 * DURATION);
        t.finish();
        assert(item.balanceOf(address(this)) == 1 && coin.balanceOf(address(this)) == PURSE);
    }
}
