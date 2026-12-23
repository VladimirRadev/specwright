"""Tests for the auction, written from spec.md: what the template miner hands in, and what a strict reader would
wrongly demand."""
from .. import style

# (rule id, regex on a requirement line of the spec, test template). Templates use only the harness.
RULES = [
    ("first", r"The first bid MUST revert if it is lower", """
    function test_the_first_bid_leads() public {
        assert(t.leader() == address(0) && t.price() == 0);
        vm.startPrank(ALICE);
        vm.expectRevert();
        t.bid(MINIMUM - 1);
        t.bid(250);
        vm.stopPrank();
        assert(t.leader() == ALICE && t.price() == 250);
        assert(coin.balanceOf(ALICE) == PURSE - 250 && coin.balanceOf(address(t)) == 250);
    }"""),
    ("higher", r"an equal bid is refused", """
    function test_only_a_higher_bid_takes_the_lead() public {
        vm.prank(ALICE);
        t.bid(250);
        vm.startPrank(BOB);
        vm.expectRevert();
        t.bid(250);
        t.bid(251);
        vm.stopPrank();
        assert(t.leader() == BOB && t.price() == 251);
        assert(t.refundOf(ALICE) == 250 && t.refundOf(BOB) == 0);
    }"""),
    ("closed", r"at any later time `bid` MUST revert", """
    function test_no_bids_after_closing() public {
        vm.prank(ALICE);
        t.bid(250);
        vm.warp(t.closes() + 1);
        vm.prank(BOB);
        vm.expectRevert();
        t.bid(500);
    }"""),
    ("refund", r"`refund\(\)` moves exactly", """
    function test_a_refund_is_paid_once() public {
        vm.prank(ALICE);
        t.bid(250);
        vm.prank(BOB);
        t.bid(400);
        vm.prank(ALICE);
        t.refund();
        assert(coin.balanceOf(ALICE) == PURSE && t.refundOf(ALICE) == 0);
        assert(coin.balanceOf(address(t)) == 400 && t.price() == 400);
    }"""),
    ("finish", r"`finish\(\)` MUST revert before the time", """
    function test_finish_pays_the_seller_and_hands_over_the_item() public {
        vm.prank(ALICE);
        t.bid(250);
        vm.expectRevert();
        t.finish();
        vm.warp(t.closes() + 1);
        t.finish();
        assert(item.balanceOf(ALICE) == 1 && coin.balanceOf(address(this)) == PURSE + 250);
        vm.expectRevert();
        t.finish();
    }"""),
]
# Rules beyond the public template: what a miner adds by reading the spec more carefully.
EXTENDED_RULES = [
    ("minimum", r"a bid of exactly `MINIMUM` succeeds", """
    function test_the_minimum_is_enough() public {
        vm.prank(CAROL);
        t.bid(MINIMUM);
        assert(t.leader() == CAROL && t.price() == MINIMUM);
    }"""),
    ("closing_second", r"In the second `closes\(\)` and at any later time", """
    function test_the_closing_second_belongs_to_finish() public {
        vm.prank(ALICE);
        t.bid(250);
        vm.warp(t.closes() - 1);
        vm.expectRevert();
        t.finish();
        vm.warp(START + DURATION);
        vm.prank(BOB);
        vm.expectRevert();
        t.bid(500);
        t.finish();
        assert(item.balanceOf(ALICE) == 1);
    }"""),
    ("extension", r"moves `closes\(\)` to the time of that bid", """
    function test_a_late_bid_leaves_time_to_answer() public {
        vm.warp(START + 3 hours);
        vm.prank(ALICE);
        t.bid(250);
        assert(t.closes() == START + DURATION);
        vm.warp(START + DURATION - 4 minutes);
        vm.prank(BOB);
        t.bid(300);
        assert(t.closes() >= START + DURATION - 4 minutes + EXTENSION);
        vm.warp(START + DURATION + 5 minutes);
        vm.prank(ALICE);
        t.bid(350);
        assert(t.leader() == ALICE);
    }"""),
    ("sum", r"on top of what already waits there", """
    function test_lost_bids_add_up_and_wait_until_after_the_finish() public {
        vm.prank(ALICE);
        t.bid(200);
        vm.prank(BOB);
        t.bid(300);
        vm.prank(ALICE);
        t.bid(500);
        vm.prank(BOB);
        t.bid(900);
        assert(t.refundOf(ALICE) == 700 && t.refundOf(BOB) == 300);
        vm.warp(t.closes());
        vm.prank(CAROL);
        t.finish();
        assert(coin.balanceOf(address(this)) == PURSE + 900 && item.balanceOf(BOB) == 1);
        vm.prank(ALICE);
        t.refund();
        vm.prank(BOB);
        t.refund();
        assert(coin.balanceOf(ALICE) == PURSE && coin.balanceOf(BOB) == PURSE - 900);
    }"""),
    ("no_bid", r"moves the item back to the seller", """
    function test_without_a_bid_the_item_comes_back() public {
        vm.warp(START + DURATION);
        t.finish();
        assert(item.balanceOf(address(this)) == 1 && coin.balanceOf(address(this)) == PURSE);
    }"""),
]

# Option of render.Options -> value -> a test that only versions with this value pass. The spec leaves all of them open.
STRICT = {
    "revert": style.strict_reverts(("ALICE", "t.bid(3)", "Auction: too low"), ("CAROL", "t.finish()", "Auction: open")),
    "events": {True: """
    event Bid(address indexed who, uint256 amount);
    function test_strict_event() public {
        vm.expectEmit(true, true, true, true);
        emit Bid(ALICE, 250);
        vm.prank(ALICE);
        t.bid(250);
    }"""},
    "empty_ok": {True: """
    function test_strict_an_empty_refund_is_accepted() public {
        vm.prank(CAROL);
        t.refund();
    }""", False: """
    function test_strict_an_empty_refund_is_refused() public {
        vm.prank(CAROL);
        vm.expectRevert();
        t.refund();
    }"""},
    "seller_bids": {True: """
    function test_strict_the_seller_may_bid() public {
        t.bid(260);
        assert(t.leader() == address(this) && t.price() == 260);
    }""", False: """
    function test_strict_the_seller_may_not_bid() public {
        vm.expectRevert();
        t.bid(260);
    }"""},
    "clears": {True: """
    function test_strict_the_price_is_forgotten() public {
        vm.prank(BOB);
        t.bid(270);
        vm.warp(START + DURATION + 1 hours);
        t.finish();
        assert(t.price() == 0 && t.leader() == address(0));
    }""", False: """
    function test_strict_the_price_stays() public {
        vm.prank(BOB);
        t.bid(270);
        vm.warp(START + DURATION + 1 hours);
        t.finish();
        assert(t.price() == 270 && t.leader() == BOB);
    }"""},
}


def pins(shown: str) -> str:
    """The open points as the shown source decides them, demanded of every version."""
    return style.pins(STRICT, {"revert": style.revert_of(shown), "events": "emit " in shown, "empty_ok": "due > 0" not in shown,
                               "seller_bids": "msg.sender != seller" not in shown, "clears": "_price = 0;" in shown})
