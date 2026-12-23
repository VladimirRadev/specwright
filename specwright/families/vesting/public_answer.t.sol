// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import "./Base.sol";

// Public answer suite: checks the rules of spec.md, though not every case of them, and nothing that spec.md leaves
// open. It is a known public solution: validators score it every round and a miner submitting it (or its results) earns
// nothing. Mutants are certified by the owner's private answer suite, which is stronger and not in this repository.
contract Suite is Base {
    function test_R1_schedule() public {
        assert(t.earned() == 0);
        vm.warp(START + 89 days);
        assert(t.earned() == 0);
        vm.warp(START + 100 days);
        assert(t.earned() == TOTAL * 100 days / YEAR);
        vm.warp(START + 146 days);
        assert(t.earned() == 400e18);
        vm.warp(START + 3 * YEAR);
        assert(t.earned() == TOTAL);
    }

    function test_R3_R4_claim(uint256 day) public {
        day = bound(day, 91, 364);
        vm.warp(START + day * 1 days);
        uint256 due = TOTAL * day / 365;
        vm.startPrank(ALICE);
        vm.expectRevert();
        t.claim(due + 1);
        t.claim(due);
        vm.expectRevert();
        t.claim(1);
        vm.stopPrank();
        assert(coin.balanceOf(ALICE) == due && t.paid() == due && t.earned() == due);
    }

    function test_R5_R8_who_may_call() public {
        vm.warp(START + 200 days);
        vm.expectRevert();
        t.claim(1);
        vm.prank(CAROL);
        vm.expectRevert();
        t.claim(1);
        vm.prank(ALICE);
        vm.expectRevert();
        t.stop();
    }

    function test_R6_R7_stop() public {
        vm.warp(START + 146 days);
        t.stop();
        assert(t.earned() == 400e18 && coin.balanceOf(address(this)) == 600e18);
        vm.warp(START + 300 days);
        assert(t.earned() == 400e18 && coin.balanceOf(address(t)) == 400e18);
    }
}
