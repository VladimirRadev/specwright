// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import "./Base.sol";

// Test-only certifier: a stand-in for the owner's private answer suite (which is not in the repository).
// It is the public answer suite plus checks the public one lacks, so tests have mutants only it certifies.
contract Suite is Base {
    function test_R1_supply() public view {
        assert(t.totalSupply() == SUPPLY);
        assert(t.balanceOf(address(this)) == SUPPLY);
    }

    function test_R2_transfer_moves(uint256 x) public {
        x = bound(x, 1, SUPPLY);
        assert(t.transfer(BOB, x));
        assert(t.balanceOf(BOB) == x);
        assert(t.balanceOf(address(this)) == SUPPLY - x);
        assert(t.totalSupply() == SUPPLY);
    }

    function test_R3_whole_balance_and_overdraw() public {
        assert(t.transfer(ALICE, 100));
        vm.prank(ALICE);
        vm.expectRevert();
        t.transfer(BOB, 101);
        vm.prank(ALICE);
        assert(t.transfer(BOB, 100));
        assert(t.balanceOf(ALICE) == 0 && t.balanceOf(BOB) == 100);
    }

    function test_R4_self_transfer() public {
        assert(t.transfer(address(this), 500));
        assert(t.balanceOf(address(this)) == SUPPLY);
        assert(t.totalSupply() == SUPPLY);
        assert(t.transfer(ALICE, 50));
        vm.prank(ALICE);
        t.approve(BOB, 50);
        vm.prank(BOB);
        assert(t.transferFrom(ALICE, ALICE, 50));
        assert(t.balanceOf(ALICE) == 50);
        assert(t.totalSupply() == SUPPLY);
    }

    function test_R5_events() public {
        vm.expectEmit(true, true, false, true);
        emit Transfer(address(this), BOB, 7);
        t.transfer(BOB, 7);
        t.approve(ALICE, 3);
        vm.expectEmit(true, true, false, true);
        emit Transfer(address(this), CAROL, 3);
        vm.prank(ALICE);
        t.transferFrom(address(this), CAROL, 3);
    }

    function test_R6_approve() public {
        vm.expectEmit(true, true, false, true);
        emit Approval(address(this), BOB, 10);
        assert(t.approve(BOB, 10));
        assert(t.approve(BOB, 4));
        assert(t.allowance(address(this), BOB) == 4);
    }

    function test_R7_transferFrom() public {
        t.transfer(ALICE, 100);
        vm.prank(ALICE);
        t.approve(BOB, 60);
        vm.prank(BOB);
        assert(t.transferFrom(ALICE, CAROL, 60));
        assert(t.balanceOf(ALICE) == 40 && t.balanceOf(CAROL) == 60 && t.balanceOf(BOB) == 0);
        vm.prank(BOB);
        vm.expectRevert();
        t.transferFrom(ALICE, CAROL, 1);
        vm.prank(ALICE);
        t.approve(BOB, 1000);
        vm.prank(BOB);
        vm.expectRevert();
        t.transferFrom(ALICE, CAROL, 41);
    }

    function test_R7_needs_allowance() public {
        vm.prank(BOB);
        vm.expectRevert();
        t.transferFrom(address(this), BOB, 1);
    }

    function test_R8_allowance_spent(uint256 a, uint256 x) public {
        a = bound(a, 1, type(uint256).max - 1);
        x = bound(x, 0, a < SUPPLY ? a : SUPPLY);
        t.approve(BOB, a);
        vm.prank(BOB);
        t.transferFrom(address(this), CAROL, x);
        assert(t.allowance(address(this), BOB) == a - x);
        assert(t.allowance(BOB, address(this)) == 0);
    }

    function test_R9_zero_transfer() public {
        vm.expectEmit(true, true, false, true);
        emit Transfer(address(this), BOB, 0);
        assert(t.transfer(BOB, 0));
        t.approve(ALICE, 0);
        vm.prank(ALICE);
        assert(t.transferFrom(address(this), BOB, 0));
    }

    function test_R7_whole_balance_via_transferFrom() public {
        t.transfer(ALICE, 77);
        vm.prank(ALICE);
        t.approve(BOB, 1000);
        vm.prank(BOB);
        assert(t.transferFrom(ALICE, CAROL, 77));
        assert(t.balanceOf(ALICE) == 0 && t.balanceOf(CAROL) == 77);
        vm.prank(BOB);
        vm.expectRevert();
        t.transferFrom(ALICE, CAROL, 1);
    }

    function test_R6_approve_isolated(uint256 a) public {
        t.approve(BOB, a);
        assert(t.allowance(address(this), BOB) == a);
        assert(t.allowance(BOB, address(this)) == 0 && t.allowance(address(this), CAROL) == 0);
    }
}
