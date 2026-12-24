"""Auction: correct versions from the points spec.md leaves open, plus bug patterns.

A correct version is fully defined by `Options`; every combination follows spec.md. A bug pattern turns it into an
auction that breaks one named requirement.
"""
from __future__ import annotations

from dataclasses import dataclass

from .. import style


@dataclass(frozen=True)
class Options:
    revert: str = "string"       # how a call is refused (spec: open)
    events: bool = True          # emits events of its own (spec: open)
    empty_ok: bool = True        # a refund succeeds when nothing waits (spec: open)
    seller_bids: bool = True     # the seller may bid (spec: open)
    clears: bool = True          # forgets leader and price when it is finished (spec: open)
    one_limit: bool = True       # works out the lowest bid it takes instead of two checks
    coins_last: bool = True      # moves the tokens after its own numbers instead of before


def all_options() -> list[Options]:
    return style.all_options(Options)


# Bug name -> the requirement it breaks.
BUGS = {
    "minimum_boundary": "R2 a first bid of exactly the minimum is refused",
    "tie_takes_the_lead": "R2 an equal bid takes the lead",
    "bids_after_closing": "R3 bids are taken after the auction has closed",
    "bid_in_the_closing_second": "R3 a bid in the closing second still counts",
    "no_extension": "R4 a bid in the last minutes does not extend the auction",
    "every_bid_resets_the_clock": "R4 every bid sets the end to ten minutes later, also an early one",
    "extension_added_to_the_end": "R4 a late bid adds ten minutes to the end instead of leaving ten minutes",
    "refund_replaced": "R5 only the last lost bid is remembered, not the sum",
    "own_raise_lost": "R5 leaders who raise their own bid lose the earlier one",
    "refund_to_the_new_leader": "R5 the lost bid is credited to the person who has just bid more",
    "refund_again_and_again": "R6 a refund can be taken many times",
    "refunds_end_with_finish": "R6 after the finish nobody can take a refund",
    "seller_gets_everything": "R7 the seller also gets the coins that wait for the others",
    "finish_waits_for_refunds": "R7 the seller is paid only after as many refunds as there were lost bids",
    "item_to_the_caller": "R7 the item goes to whoever calls finish",
    "no_bid_locks_the_item": "R8 without a bid the item never comes back",
    "early_finish": "R9 the auction can be finished before it closes",
}


def render(name: str, o: Options, bug: str | None = None) -> str:
    if bug is not None and bug not in BUGS:
        raise ValueError(f"unknown bug {bug}")
    b = bug or ""
    check = lambda condition, words: style.require(o.revert, condition, words)  # noqa: E731
    emit = lambda event: f"emit {event};" if o.events else ""  # noqa: E731

    def body(checks: list[str], numbers: str, tokens: str, event: str) -> str:
        steps = [numbers, tokens] if o.coins_last else [tokens, numbers]
        return style.indent("\n".join([*checks, *steps, emit(event)]))

    if o.one_limit:
        least = "MINIMUM + 1" if b == "minimum_boundary" else "MINIMUM"
        more = "_price" if b == "tie_takes_the_lead" else "_price + 1"
        enough = f"uint256 least = _leader == address(0) ? {least} : {more};\n" + check("amount >= least", "Auction: too low")
    else:
        enough = check(f"amount {'>' if b == 'minimum_boundary' else '>='} MINIMUM", "Auction: too low") + "\n" \
            + check(f"amount {'>=' if b == 'tie_takes_the_lead' else '>'} _price", "Auction: too low")
    lost = "if (_leader != address(0)" + (" && _leader != msg.sender" if b == "own_raise_lost" else "") + ") " \
        + f"_refund[_leader] {'=' if b == 'refund_replaced' else '+='} _price;"
    lead = "_leader = msg.sender;"
    late = "block.timestamp + EXTENSION"
    extend = {"no_extension": "", "every_bid_resets_the_clock": f"_closes = {late};",
              "extension_added_to_the_end": f"if ({late} > _closes) _closes += EXTENSION;"}.get(b, f"if ({late} > _closes) _closes = {late};")
    bid = body(
        ["" if o.seller_bids else check("msg.sender != seller", "Auction: seller"),
         "" if b == "bids_after_closing" else check(f"_closes {'>=' if b == 'bid_in_the_closing_second' else '>'} block.timestamp", "Auction: closed"),
         enough],
        "\n".join([*([lead, lost] if b == "refund_to_the_new_leader" else [lost, lead]), "_price = amount;", extend,
                   "_bids += 1;" if b == "finish_waits_for_refunds" else ""]),
        "coin.transferFrom(msg.sender, address(this), amount);", "Bid(msg.sender, amount)")

    refund = body(
        [check("!_finished", "Auction: finished") if b == "refunds_end_with_finish" else "",
         "uint256 due = _refund[msg.sender];", "" if o.empty_ok else check("due > 0", "Auction: nothing")],
        ("" if b == "refund_again_and_again" else "_refund[msg.sender] = 0;") + ("\n_refunds += 1;" if b == "finish_waits_for_refunds" else ""),
        "coin.transfer(msg.sender, due);", "Refunded(msg.sender, due)")

    receiver = "msg.sender" if b == "item_to_the_caller" else "winner == address(0) ? seller : winner"
    paid = "coin.balanceOf(address(this))" if b == "seller_gets_everything" else "amount"
    finish = body(
        ["" if b == "early_finish" else check("block.timestamp >= _closes", "Auction: open"),
         check("!_finished", "Auction: finished"),
         check("_leader != address(0)", "Auction: no bid") if b == "no_bid_locks_the_item" else "",
         check("_refunds + 1 >= _bids", "Auction: refunds") if b == "finish_waits_for_refunds" else "",
         "address winner = _leader;", "uint256 amount = _price;"],
        "_finished = true;" + ("\n_leader = address(0);\n_price = 0;" if o.clears else ""),
        f"item.transfer({receiver}, 1);\ncoin.transfer(seller, {paid});", "Finished(winner, amount)")

    declared = "\n".join(["error Refused();" if o.revert == "custom" else "",
                          *([f"event {e}(address indexed who, uint256 amount);" for e in ("Bid", "Refunded", "Finished")] if o.events else [])])
    return f"""// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

interface IToken {{
    function balanceOf(address who) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}}

contract {name} {{
{style.indent(declared, 4)}
    uint256 private constant MINIMUM = 100;
    uint256 private constant EXTENSION = 10 minutes;
    IToken private immutable coin;
    IToken private immutable item;
    address private immutable seller;
    address private _leader;
    uint256 private _price;
    uint256 private _closes;
    bool private _finished;
    mapping(address => uint256) private _refund;
{style.indent("uint256 private _bids;" + chr(10) + "uint256 private _refunds;", 4) if b == "finish_waits_for_refunds" else ""}

    constructor(IToken coin_, IToken item_) {{
        coin = coin_;
        item = item_;
        seller = msg.sender;
        _closes = block.timestamp + 1 days;
    }}

    function leader() external view returns (address) {{
        return _leader;
    }}

    function price() external view returns (uint256) {{
        return _price;
    }}

    function closes() external view returns (uint256) {{
        return _closes;
    }}

    function refundOf(address who) external view returns (uint256) {{
        return _refund[who];
    }}

    function bid(uint256 amount) external {{
{bid}
    }}

    function refund() external {{
{refund}
    }}

    function finish() external {{
{finish}
    }}
}}
"""
