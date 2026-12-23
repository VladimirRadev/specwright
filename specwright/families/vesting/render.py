"""Pay released over time: correct versions from the points spec.md leaves open, plus bug patterns.

A correct version is fully defined by `Options`; every combination follows spec.md. A bug pattern turns it into a plan
that breaks one named requirement.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import style


@dataclass(frozen=True)
class Options:
    revert: str = "string"      # how a call is refused (spec: open)
    events: bool = True         # emits events of its own (spec: open)
    zero_ok: bool = True        # a claim of 0 succeeds (spec: open)
    late_stop_ok: bool = True   # a first stop after the year succeeds without moving coins (spec: open)
    keeps_amount: bool = True   # a stop writes down the amount earned instead of the time
    coins_last: bool = True     # moves the coins after its own numbers instead of before
    dates: bool = True          # compares dates instead of the seconds since the start


def all_options() -> list[Options]:
    return style.all_options(Options)


# Bug name -> the requirement it breaks.
BUGS = {
    "wait_ignored": "R1 the pay can be taken from the first second",
    "wait_boundary": "R1 nothing is earned yet in the second in which the waiting time ends",
    "counts_from_wait": "R1 the seconds are counted from the end of the waiting time",
    "no_ceiling": "R1 the pay keeps growing after the year",
    "divides_first": "R1 the pay for one second is rounded before it is multiplied",
    "claim_boundary": "R4 the last earned unit cannot be claimed",
    "claims_not_counted": "R2 payments are not written down",
    "only_last_claim_counts": "R2 only the last payment is remembered, not the sum",
    "anyone_claims": "R5 whoever calls first gets the worker's pay",
    "anyone_stops": "R8 anybody can stop the plan",
    "stop_takes_unclaimed_pay": "R6 a stop also takes back what is earned and not yet claimed",
    "stop_counts_payments_twice": "R6 the employer gets back too little if the worker has claimed before",
    "stop_does_not_freeze": "R7 the pay keeps growing after a stop",
    "stop_forgotten_after_the_year": "R7 after the year a stopped plan counts everything as earned",
    "stop_blocks_claims": "R3 after a stop the worker cannot take what is earned",
    "stops_twice": "R8 a second stop pays the employer again, from the worker's pay",
    "stop_in_the_wait_leaves_pay": "R1/R6 a stop during the waiting time leaves a part with the worker",
}


def render(name: str, o: Options, bug: str | None = None) -> str:
    if bug is not None and bug not in BUGS:
        raise ValueError(f"unknown bug {bug}")
    b = bug or ""
    check = lambda condition, words: style.require(o.revert, condition, words)  # noqa: E731
    emit = lambda event: f"emit {event};" if o.events else ""  # noqa: E731
    stopped = "_stopped" if o.keeps_amount else "_stoppedAt > 0"
    running = "!_stopped" if o.keeps_amount else "_stoppedAt == 0"

    # the schedule, for any moment `time`
    s = "time - start" if o.dates else "s"
    counted = f"({s} - WAIT)" if b == "counts_from_wait" else f"({s})" if o.dates else s
    linear = f"TOTAL / YEAR * {counted}" if b == "divides_first" else f"TOTAL * {counted} / YEAR"
    compare = ">=" if b == "wait_boundary" else ">"
    waiting = f"start + WAIT {compare} time" if o.dates else f"WAIT {compare} s"
    if b == "stop_in_the_wait_leaves_pay" and not o.keeps_amount:
        waiting = f"{running} && {waiting}"
    schedule = style.indent("\n".join([
        "" if o.dates else "uint256 s = time - start;",
        "" if b == "wait_ignored" else f"if ({waiting}) return 0;",
        "" if b == "no_ceiling" else f"if ({'time >= start + YEAR' if o.dates else 's >= YEAR'}) return TOTAL;",
        f"return {linear};"]))

    now = "_schedule(block.timestamp)"
    if b == "stop_does_not_freeze":
        earned = f"return {now};"
    elif o.keeps_amount:
        still = " && start + YEAR > block.timestamp" if b == "stop_forgotten_after_the_year" else ""
        earned = f"if (_stopped{still}) return _kept;\nreturn {now};"
    else:
        earned = ("if (block.timestamp >= start + YEAR) return TOTAL;\n" if b == "stop_forgotten_after_the_year" else "") \
            + "return _schedule(_stoppedAt > 0 ? _stoppedAt : block.timestamp);"

    def body(checks: list[str], numbers: str, coins: str, event: str) -> str:
        steps = [numbers, coins] if o.coins_last else [coins, numbers]
        return style.indent("\n".join([*checks, *steps, emit(event)]))

    claim = body(
        ["" if o.zero_ok else check("amount > 0", "Plan: zero"),
         "" if b == "anyone_claims" else check("msg.sender == worker", "Plan: worker"),
         check(running, "Plan: stopped") if b == "stop_blocks_claims" else "",
         check(f"earned() - _paid {'>' if b == 'claim_boundary' else '>='} amount", "Plan: not earned")],
        {"claims_not_counted": "", "only_last_claim_counts": "_paid = amount;"}.get(b, "_paid += amount;"),
        "coin.transfer(msg.sender, amount);", "Claimed(amount)")

    raw = "TOTAL * (block.timestamp - start) / YEAR"
    kept = f"uint256 kept = {raw if b == 'stop_in_the_wait_leaves_pay' and o.keeps_amount else 'earned()'};"
    back = {"stop_takes_unclaimed_pay": "TOTAL - _paid", "stop_counts_payments_twice": "TOTAL - kept - _paid"}.get(b, "TOTAL - kept")
    freeze = [kept, "_stopped = true;\n_kept = kept;"] if o.keeps_amount else [
        ("" if b == "stops_twice" else "_stoppedAt = block.timestamp;\n") + kept,
        "_stoppedAt = block.timestamp;" if b == "stops_twice" else ""]
    stop = body(
        ["" if b == "anyone_stops" else check("msg.sender == employer", "Plan: employer"),
         "" if b == "stops_twice" else check(running, "Plan: stopped"),
         "" if o.late_stop_ok else check("start + YEAR > block.timestamp", "Plan: over"), freeze[0]],
        freeze[1], f"coin.transfer(employer, {back});", "Stopped(kept)")

    declared = "\n".join(["error Refused();" if o.revert == "custom" else "",
                          *(["event Claimed(uint256 amount);", "event Stopped(uint256 kept);"] if o.events else [])])
    state = "bool private _stopped;\nuint256 private _kept;\nuint256 private _paid;" if o.keeps_amount else "uint256 private _paid;\nuint256 private _stoppedAt;"
    return f"""// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

interface IToken {{
    function transfer(address to, uint256 amount) external returns (bool);
}}

contract {name} {{
{style.indent(declared, 4)}
    uint256 private constant TOTAL = 1_000e18;
    uint256 private constant WAIT = 90 days;
    uint256 private constant YEAR = 365 days;
    IToken private immutable coin;
    address private immutable worker;
    address private immutable employer;
    uint256 private immutable start;
{style.indent(state, 4)}

    constructor(IToken coin_, address worker_) {{
        coin = coin_;
        worker = worker_;
        employer = msg.sender;
        start = block.timestamp;
    }}

    function paid() external view returns (uint256) {{
        return _paid;
    }}

    function earned() public view returns (uint256) {{
{style.indent(earned)}
    }}

    function _schedule(uint256 time) private view returns (uint256) {{
{schedule}
    }}

    function claim(uint256 amount) external {{
{claim}
    }}

    function stop() external {{
{stop}
    }}
}}
"""
