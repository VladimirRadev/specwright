"""Tests for the pay plan, written from spec.md: what the template miner hands in, and what a strict reader would
wrongly demand."""
from .. import style

# (rule id, regex on a requirement line of the spec, test template). Templates use only the harness.
RULES = [
    ("wait", r"is 0 while fewer than `WAIT` seconds", """
    function test_nothing_is_earned_in_the_waiting_time() public {
        assert(t.earned() == 0 && t.paid() == 0);
        vm.warp(START + WAIT - 1);
        assert(t.earned() == 0);
        vm.prank(ALICE);
        vm.expectRevert();
        t.claim(1);
    }"""),
    ("whole", r"From `START \+ YEAR` on it is `TOTAL`", """
    function test_everything_is_earned_after_the_year() public {
        vm.warp(START + YEAR);
        assert(t.earned() == TOTAL);
        vm.startPrank(ALICE);
        vm.expectRevert();
        t.claim(TOTAL + 1);
        t.claim(TOTAL);
        vm.stopPrank();
        assert(coin.balanceOf(ALICE) == TOTAL && t.paid() == TOTAL);
    }"""),
    ("worker", r"`claim` MUST revert for every caller except", """
    function test_only_the_worker_claims() public {
        vm.warp(START + 200 days);
        vm.prank(BOB);
        vm.expectRevert();
        t.claim(5);
        vm.prank(ALICE);
        t.claim(5);
        assert(coin.balanceOf(ALICE) == 5 && coin.balanceOf(BOB) == 0 && t.paid() == 5);
    }"""),
    ("stop", r"moves exactly `TOTAL - earned\(\)` coins", """
    function test_a_stop_gives_the_rest_back() public {
        vm.warp(START + 200 days);
        uint256 kept = t.earned();
        t.stop();
        assert(coin.balanceOf(address(this)) == TOTAL - kept && coin.balanceOf(address(t)) == kept);
    }"""),
    ("employer", r"`stop` MUST revert for every caller except", """
    function test_only_the_employer_stops() public {
        vm.warp(START + 200 days);
        vm.prank(BOB);
        vm.expectRevert();
        t.stop();
        assert(coin.balanceOf(address(t)) == TOTAL);
    }"""),
]
# Rules beyond the public template: what a miner adds by reading the spec more carefully.
EXTENDED_RULES = [
    ("exact", r"rounded down, where `s` is the number of seconds", """
    function test_the_schedule_is_exact_to_the_second(uint256 s) public {
        s = bound(s, WAIT, YEAR - 1);
        vm.warp(START + WAIT);
        assert(t.earned() == TOTAL * WAIT / YEAR);
        vm.warp(START + s);
        assert(t.earned() == TOTAL * s / YEAR);
        vm.warp(START + YEAR + s);
        assert(t.earned() == TOTAL);
    }"""),
    ("parts", r"is the sum of all coins that `claim` has moved", """
    function test_claims_in_parts_add_up() public {
        vm.warp(START + 146 days);
        vm.startPrank(ALICE);
        t.claim(250e18);
        t.claim(100e18);
        assert(t.paid() == 350e18 && t.earned() == 400e18);
        vm.expectRevert();
        t.claim(50e18 + 1);
        t.claim(50e18);
        vm.stopPrank();
        assert(coin.balanceOf(ALICE) == 400e18);
    }"""),
    ("stop_after_claim", r"moves exactly `TOTAL - earned\(\)` coins", """
    function test_a_stop_leaves_the_unclaimed_pay() public {
        vm.warp(START + 146 days);
        vm.prank(ALICE);
        t.claim(100e18);
        t.stop();
        assert(coin.balanceOf(address(this)) == 600e18 && coin.balanceOf(address(t)) == 300e18);
        vm.prank(ALICE);
        t.claim(300e18);
        assert(coin.balanceOf(ALICE) == 400e18);
    }"""),
    ("frozen", r"keeps the value it had at that moment", """
    function test_a_stop_freezes_the_pay() public {
        vm.warp(START + 146 days);
        t.stop();
        vm.warp(START + 219 days);
        assert(t.earned() == 400e18);
        vm.prank(ALICE);
        vm.expectRevert();
        t.claim(400e18 + 1);
    }"""),
    ("stop_in_wait", r"called by the employer before `START \+ YEAR`", """
    function test_a_stop_in_the_waiting_time_gives_everything_back() public {
        vm.warp(START + 60 days);
        t.stop();
        assert(coin.balanceOf(address(this)) == TOTAL && t.earned() == 0);
        vm.warp(START + 120 days);
        assert(t.earned() == 0);
    }"""),
]

# Option of render.Options -> value -> a test that only versions with this value pass. The spec leaves all of them open.
STRICT = {
    "revert": style.strict_reverts(("ALICE", "t.claim(3)", "Plan: not earned"), ("CAROL", "t.claim(4)", "Plan: worker"), ("CAROL", "t.stop()", "Plan: employer")),
    "events": {True: """
    event Claimed(uint256 amount);
    function test_strict_event() public {
        vm.warp(START + YEAR);
        vm.expectEmit(true, true, true, true);
        emit Claimed(5);
        vm.prank(ALICE);
        t.claim(5);
    }"""},
    "zero_ok": {True: """
    function test_strict_zero_is_accepted() public {
        vm.prank(ALICE);
        t.claim(0);
        assert(t.paid() == 0 && coin.balanceOf(ALICE) == 0);
    }""", False: """
    function test_strict_zero_is_refused() public {
        vm.prank(ALICE);
        vm.expectRevert();
        t.claim(0);
    }"""},
    "late_stop_ok": {True: """
    function test_strict_a_late_stop_is_accepted() public {
        vm.warp(START + YEAR + 5 days);
        t.stop();
        assert(coin.balanceOf(address(t)) == TOTAL && coin.balanceOf(address(this)) == 0);
    }""", False: """
    function test_strict_a_late_stop_is_refused() public {
        vm.warp(START + YEAR + 5 days);
        vm.expectRevert();
        t.stop();
    }"""},
}


def pins(shown: str) -> str:
    """The open points as the shown source decides them, demanded of every version."""
    return style.pins(STRICT, {"revert": style.revert_of(shown), "events": "emit " in shown, "zero_ok": "amount > 0" not in shown,
                               "late_stop_ok": "start + YEAR > block.timestamp" not in shown})
