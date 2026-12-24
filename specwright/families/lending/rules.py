"""Tests for the lending pool, written from spec.md: what the template miner hands in, and what a strict reader would
wrongly demand."""
from .. import style

# (rule id, regex on a requirement line of the spec, test template). Templates use only the harness.
RULES = [
    ("deposit", r"`deposit\(amount\)` moves exactly", """
    function test_deposit_moves_gold_in() public {
        vm.prank(ALICE);
        t.deposit(700);
        assert(t.goldOf(ALICE) == 700 && t.goldOf(BOB) == 0);
        assert(gold.balanceOf(ALICE) == PURSE - 700 && gold.balanceOf(address(t)) == 700);
    }"""),
    ("withdraw", r"MUST revert if `amount` exceeds `goldOf\(caller\)`", """
    function test_withdraw_gives_back_all_gold_and_no_more() public {
        vm.startPrank(ALICE);
        t.deposit(700);
        t.withdraw(300);
        assert(t.goldOf(ALICE) == 400 && gold.balanceOf(ALICE) == PURSE - 400);
        vm.expectRevert();
        t.withdraw(401);
        t.withdraw(400);
        vm.stopPrank();
        assert(t.goldOf(ALICE) == 0 && gold.balanceOf(ALICE) == PURSE);
    }"""),
    ("borrow", r"`borrow\(amount\)` moves exactly", """
    function test_borrow_pays_out_and_is_owed() public {
        vm.startPrank(ALICE);
        t.deposit(1000);
        t.borrow(120);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == 120 && t.debtOf(BOB) == 0);
        assert(coin.balanceOf(ALICE) == PURSE + 120 && coin.balanceOf(address(t)) == POOL_COINS - 120);
    }"""),
    ("limit", r"twice the caller's whole debt", """
    function test_half_of_the_gold_can_be_borrowed_and_then_covers_the_debt() public {
        vm.startPrank(ALICE);
        t.deposit(1000);
        vm.expectRevert();
        t.borrow(501);
        t.borrow(500);
        vm.expectRevert();
        t.withdraw(1000);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == 500 && t.goldOf(ALICE) == 1000);
    }"""),
    ("interest", r"a debt grows by 10%", """
    function test_a_year_costs_ten_percent() public {
        vm.startPrank(ALICE);
        t.deposit(4000);
        t.borrow(1000);
        vm.stopPrank();
        vm.warp(START + 365 days);
        assert(t.debtOf(ALICE) == 1100);
    }"""),
    ("repay", r"`repay\(borrower, amount\)` moves exactly", """
    function test_repay_lowers_the_debt() public {
        vm.startPrank(ALICE);
        t.deposit(1000);
        t.borrow(400);
        t.repay(ALICE, 150);
        assert(t.debtOf(ALICE) == 250 && coin.balanceOf(ALICE) == PURSE + 250);
        t.repay(ALICE, 250);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == 0 && coin.balanceOf(address(t)) == POOL_COINS);
    }"""),
    ("collect", r"MUST revert for every caller except the lender", """
    function test_only_the_lender_collects() public {
        t.collect(900);
        assert(coin.balanceOf(address(this)) == PURSE + 900);
        vm.prank(BOB);
        vm.expectRevert();
        t.collect(1);
    }"""),
]
# Rules beyond the public template: what a miner adds by reading the spec more carefully.
EXTENDED_RULES = [
    ("second_loan", r"twice the caller's whole debt", """
    function test_a_second_loan_counts_the_first() public {
        vm.startPrank(ALICE);
        t.deposit(1000);
        t.borrow(300);
        vm.expectRevert();
        t.borrow(201);
        t.borrow(200);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == 500);
    }"""),
    ("own_gold", r"twice the caller's whole debt", """
    function test_the_gold_of_others_does_not_count() public {
        vm.prank(BOB);
        t.deposit(5000);
        vm.startPrank(ALICE);
        t.deposit(1000);
        vm.expectRevert();
        t.borrow(501);
        vm.stopPrank();
    }"""),
    ("limit_interest", r"twice the caller's whole debt", """
    function test_the_limit_includes_the_interest() public {
        vm.startPrank(ALICE);
        t.deposit(4000);
        t.borrow(1000);
        vm.warp(START + 365 days);
        vm.expectRevert();
        t.withdraw(1801);
        vm.expectRevert();
        t.borrow(901);
        t.borrow(900);
        assert(t.debtOf(ALICE) == 2000);
        vm.stopPrank();
    }"""),
    ("interest_exact", r"rounded up to a whole unit", """
    function test_interest_is_exact_to_the_second(uint256 debt, uint256 s) public {
        debt = bound(debt, 1, PURSE / 2);
        s = bound(s, 0, 1000 days);
        vm.startPrank(ALICE);
        t.deposit(PURSE);
        t.borrow(debt);
        vm.stopPrank();
        vm.warp(START + s);
        assert(t.debtOf(ALICE) == debt + (debt * s + 3650 days - 1) / 3650 days);
    }"""),
    ("repay_interest", r"restarts this count", """
    function test_a_payment_keeps_the_interest_so_far() public {
        vm.startPrank(ALICE);
        t.deposit(4000);
        t.borrow(1000);
        vm.warp(START + 365 days);
        t.repay(ALICE, 100);
        vm.stopPrank();
        assert(t.debtOf(ALICE) == 1000);
        vm.warp(START + 730 days);
        assert(t.debtOf(ALICE) == 1100);
    }"""),
    ("repay_for_other", r"Anybody may pay for anybody", """
    function test_anybody_can_pay_for_somebody_else() public {
        vm.startPrank(ALICE);
        t.deposit(1000);
        t.borrow(400);
        vm.stopPrank();
        vm.prank(BOB);
        t.repay(ALICE, 400);
        assert(t.debtOf(ALICE) == 0 && t.debtOf(BOB) == 0);
        assert(coin.balanceOf(BOB) == PURSE - 400 && coin.balanceOf(ALICE) == PURSE + 400);
        vm.prank(ALICE);
        t.withdraw(1000);
    }"""),
]

# Option of render.Options -> value -> a test that only versions with this value pass. The spec leaves all of them open.
STRICT = {
    "revert": style.strict_reverts(("ALICE", "t.withdraw(3)", "Pool: gold"), ("BOB", "t.borrow(4)", "Pool: limit"), ("CAROL", "t.collect(5)", "Pool: lender")),
    "events": {True: """
    event Deposited(address indexed who, uint256 amount);
    function test_strict_event() public {
        vm.expectEmit(true, true, true, true);
        emit Deposited(ALICE, 5);
        vm.prank(ALICE);
        t.deposit(5);
    }"""},
    "zero_ok": {True: """
    function test_strict_zero_is_accepted() public {
        vm.prank(ALICE);
        t.deposit(0);
    }""", False: """
    function test_strict_zero_is_refused() public {
        vm.prank(ALICE);
        vm.expectRevert();
        t.deposit(0);
    }"""},
    "overpay_ok": {True: """
    function test_strict_overpaying_takes_the_debt() public {
        vm.startPrank(ALICE);
        t.deposit(100);
        t.borrow(50);
        t.repay(ALICE, 60);
        vm.stopPrank();
        assert(coin.balanceOf(ALICE) == PURSE && t.debtOf(ALICE) == 0);
    }""", False: """
    function test_strict_overpaying_is_refused() public {
        vm.startPrank(ALICE);
        t.deposit(100);
        t.borrow(50);
        vm.expectRevert();
        t.repay(ALICE, 60);
        vm.stopPrank();
    }"""},
}


def pins(shown: str) -> str:
    """The open points as the shown source decides them, demanded of every version."""
    return style.pins(STRICT, {"revert": style.revert_of(shown), "events": "emit " in shown, "zero_ok": "amount > 0" not in shown,
            "overpay_ok": "if (amount > owed)" in shown})
