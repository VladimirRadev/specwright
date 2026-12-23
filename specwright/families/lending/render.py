"""Lending pool: correct versions from the points spec.md leaves open, plus bug patterns.

A correct version is fully defined by `Options`; every combination follows spec.md. A bug pattern turns it into a pool
that breaks one named requirement.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import style


@dataclass(frozen=True)
class Options:
    revert: str = "string"    # how a call is refused (spec: open)
    events: bool = True       # emits events of its own (spec: open)
    zero_ok: bool = True      # calls with an amount of 0 succeed (spec: open)
    overpay_ok: bool = True   # paying more than the debt takes only the debt (spec: open)
    packed: bool = True       # one record per person instead of three tables
    coins_last: bool = True   # moves the tokens after its own numbers instead of before
    remainder: bool = True    # rounds up by looking at the remainder instead of adding almost one unit


def all_options() -> list[Options]:
    return style.all_options(Options)


# Bug name -> the requirement it breaks.
BUGS = {
    "borrow_boundary": "R4 a loan of exactly half the gold is refused",
    "borrow_ignores_old_debt": "R4 only the new loan is compared with the gold, not the debt that is already there",
    "borrow_limit_without_interest": "R4 the limit for a new loan leaves out the interest",
    "borrow_forgives_interest": "R3/R5 a new loan wipes out the interest so far",
    "repay_forgives_interest": "R5/R6 a payment wipes out the interest so far",
    "interest_charged_twice": "R5 a payment adds the interest to the debt but does not restart the count",
    "deposit_restarts_count": "R5 leaving more gold wipes out the interest so far",
    "withdraw_ignores_debt": "R4 gold that covers a debt can be taken out",
    "withdraw_checks_old_gold": "R4 the limit is checked with the gold before the withdrawal",
    "withdraw_limit_without_interest": "R4 the limit for a withdrawal leaves out the interest",
    "withdraw_boundary": "R2 the whole gold cannot be taken out",
    "repay_lowers_callers_debt": "R6 paying for somebody else lowers the caller's own debt",
    "interest_rounded_down": "R5 the interest is rounded in favour of the borrower",
    "interest_whole_days": "R5 the interest counts whole days only",
    "repay_needs_limit": "R6 a payment is refused while the debt is above the limit",
    "limit_counts_all_gold": "R4 the limit looks at all the gold in the pool, not at the caller's",
    "anyone_collects": "R7 anybody can take the pool's coins",
}


def render(name: str, o: Options, bug: str | None = None) -> str:
    if bug is not None and bug not in BUGS:
        raise ValueError(f"unknown bug {bug}")
    b = bug or ""
    check = lambda condition, words: style.require(o.revert, condition, words)  # noqa: E731
    gold, debt, since = ((lambda who, f=f: f"_of[{who}].{f}" if o.packed else f"_{f}[{who}]") for f in ("gold", "debt", "since"))
    me = "msg.sender"
    nonzero = "" if o.zero_ok else check("amount > 0", "Pool: zero")
    emit = lambda event: f"emit {event};" if o.events else ""  # noqa: E731

    state = ("struct Person { uint256 gold; uint256 debt; uint256 since; }\nmapping(address => Person) private _of;" if o.packed else
             "\n".join(f"mapping(address => uint256) private _{f};" for f in ("since", "debt", "gold")))
    seconds = f"block.timestamp - {since('who')}"
    if b == "interest_whole_days":
        seconds = f"({seconds}) / 1 days * 1 days"
    round_up = "x / TEN_YEARS + (x % TEN_YEARS > 0 ? 1 : 0)" if o.remainder else "(x + TEN_YEARS - 1) / TEN_YEARS"
    interest = "x / TEN_YEARS" if b == "interest_rounded_down" else round_up

    def limit(owed: str, backing: str | None = None, compare: str = ">=") -> str:
        backing = "gold.balanceOf(address(this))" if b == "limit_counts_all_gold" else backing or gold(me)
        return check(f"{backing} {compare} 2 * {owed}", "Pool: limit")

    def body(numbers: str, tokens: str, event: str, first: str = "", last: str = "") -> str:
        steps = [numbers, tokens] if o.coins_last else [tokens, numbers]
        return style.indent("\n".join([nonzero, first, *steps, last, emit(event)]))

    whole = f"debtOf({me})"
    deposit = body(f"{gold(me)} += amount;" + (f"\n{since(me)} = block.timestamp;" if b == "deposit_restarts_count" else ""),
                   f"gold.transferFrom({me}, address(this), amount);", f"Deposited({me}, amount)")

    after = {"withdraw_ignores_debt": "", "withdraw_checks_old_gold": "",
             "withdraw_limit_without_interest": limit(debt(me))}.get(b, limit(whole))
    withdraw = body(f"{gold(me)} -= amount;\n{after}", f"gold.transfer({me}, amount);", f"Withdrawn({me}, amount)",
                    first=check(f"{gold(me)} {'>' if b == 'withdraw_boundary' else '>='} amount", "Pool: gold")
                    + ("\n" + limit(whole) if b == "withdraw_checks_old_gold" else ""))

    old = debt(me) if b == "borrow_forgives_interest" else whole
    compared = {"borrow_ignores_old_debt": "amount", "borrow_limit_without_interest": f"({debt(me)} + amount)"}.get(b)
    borrow = body(f"{debt(me)} = {old} + amount;\n{since(me)} = block.timestamp;\n" + ("" if compared else limit(whole, compare=">" if b == "borrow_boundary" else ">=")),
                  f"coin.transfer({me}, amount);", f"Borrowed({me}, amount)", first=limit(compared) if compared else "")

    payer = me if b == "repay_lowers_callers_debt" else "borrower"
    owed = debt(payer) if b == "repay_forgives_interest" else f"debtOf({payer})"
    repay = body(f"{debt(payer)} = owed - amount;" + ("" if b == "interest_charged_twice" else f"\n{since(payer)} = block.timestamp;"),
                 f"coin.transferFrom({me}, address(this), amount);", "Repaid(borrower, amount)",
                 first=f"uint256 owed = {owed};\n" + ("if (amount > owed) amount = owed;" if o.overpay_ok else check("owed >= amount", "Pool: debt"))
                 + ("\n" + check(f"{gold('borrower')} >= 2 * owed", "Pool: limit") if b == "repay_needs_limit" else ""))

    collect = style.indent("\n".join([nonzero, "" if b == "anyone_collects" else check(f"{me} == lender", "Pool: lender"),
                                      f"coin.transfer({me}, amount);", emit("Collected(amount)")]))
    declared = "\n".join(["error Refused();" if o.revert == "custom" else "",
                          *([f"event {e}(address indexed who, uint256 amount);" for e in ("Deposited", "Withdrawn", "Borrowed", "Repaid")]
                            + ["event Collected(uint256 amount);"] if o.events else [])])
    return f"""// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

interface IToken {{
    function balanceOf(address who) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}}

contract {name} {{
{style.indent(declared, 4)}
    uint256 private constant TEN_YEARS = 3650 days;
    IToken private immutable gold;
    IToken private immutable coin;
    address private immutable lender;
{style.indent(state, 4)}

    constructor(IToken gold_, IToken coin_) {{
        gold = gold_;
        coin = coin_;
        lender = msg.sender;
    }}

    function goldOf(address who) external view returns (uint256) {{
        return {gold("who")};
    }}

    function debtOf(address who) public view returns (uint256) {{
        uint256 x = {debt("who")} * ({seconds});
        return {debt("who")} + {interest};
    }}

    function deposit(uint256 amount) external {{
{deposit}
    }}

    function withdraw(uint256 amount) external {{
{withdraw}
    }}

    function borrow(uint256 amount) external {{
{borrow}
    }}

    function repay(address borrower, uint256 amount) external {{
{repay}
    }}

    function collect(uint256 amount) external {{
{collect}
    }}
}}
"""
