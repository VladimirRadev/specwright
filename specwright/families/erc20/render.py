"""ERC-20 family: correct references from spec-open variation points, plus bug patterns.

A reference is fully defined by `Options`; every combination is a correct implementation of spec.md.
A bug pattern turns a reference into an implementation that violates one named requirement.
"""
from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass

REVERTS = ("string", "custom", "bare")


@dataclass(frozen=True)
class Options:
    revert: str = "string"          # revert data style (spec: open)
    infinite: bool = True           # max allowance is never decreased (spec: open)
    approval_on_from: bool = False  # transferFrom also emits Approval (spec: open)
    zero_to_reverts: bool = True    # transfers to address(0) revert (spec: open)
    unchecked: bool = False         # subtraction inside unchecked{} after an explicit check
    ctor_event: bool = True         # constructor emits Transfer(0, deployer, supply) (spec: open)
    layout: int = 0                 # storage declaration order


def all_options() -> list[Options]:
    return [Options(*combo) for combo in itertools.product(
        REVERTS, (True, False), (True, False), (True, False), (True, False), (True, False), (0, 1))]


# Bug name -> the requirement it breaks.
BUGS = {
    "overdraw_boundary": "R3 whole balance cannot be sent",
    "allowance_boundary": "R7 whole allowance cannot be spent",
    "self_transfer_mints": "R4/R1 self-transfer creates tokens",
    "allowance_not_spent": "R8 allowance never decreases",
    "approve_adds": "R6 approve adds instead of overwriting",
    "no_allowance_check": "R7 transferFrom ignores the allowance",
    "spends_caller": "R7 transferFrom moves the caller's tokens",
    "no_transfer_event": "R5 Transfer not emitted",
    "event_swapped": "R5 Transfer(to, from) instead of Transfer(from, to)",
    "returns_false": "R2 transfer returns false",
    "zero_amount_reverts": "R9 zero transfers revert",
    "fee_on_transfer": "R2/R1 one wei burned per transfer",
    "wrong_allowance_slot": "R8 decreases allowance[spender][owner]",
    "approve_no_event": "R6 Approval not emitted",
    "from_balance_boundary": "R7 transferFrom cannot move the whole balance of from",
    "from_zero_reverts": "R9 zero transferFrom reverts",
    "from_self_mints": "R4/R1 transferFrom to from itself creates tokens",
}


def _check(o: Options, cond: str, err: str) -> str:
    if o.revert == "string":
        return f'require({cond}, "ERC20: {err}");'
    if o.revert == "custom":
        return f"if (!({cond})) revert ERC20{err.title().replace(' ', '')}();"
    return f"if (!({cond})) revert();"


def render(name: str, o: Options, bug: str | None = None) -> str:
    if bug is not None and bug not in BUGS:
        raise ValueError(f"unknown bug {bug}")
    b = bug or ""
    errors = ""
    if o.revert == "custom":
        errors = "    error ERC20Balance();\n    error ERC20Allowance();\n    error ERC20ZeroAddress();\n    error ERC20Zero();\n"
    state = ["    mapping(address => uint256) private _bal;",
             "    mapping(address => mapping(address => uint256)) private _allow;",
             "    uint256 private _supply;"]
    if o.layout == 1:
        state.reverse()

    bal_cmp = "b > amount" if b == "overdraw_boundary" else "b >= amount"
    allow_cmp = "a > amount" if b == "allowance_boundary" else "a >= amount"
    sub = "_bal[from] = b - amount;"
    if o.unchecked:
        sub = f"unchecked {{ {sub} }}"

    move = []
    if o.zero_to_reverts:
        move.append(_check(o, "to != address(0)", "zero address"))
    if b == "zero_amount_reverts":
        move.append(_check(o, "amount > 0", "zero"))
    move.append("uint256 b = _bal[from];")
    move.append(_check(o, bal_cmp, "balance"))
    if b == "self_transfer_mints":
        move += ["uint256 r = _bal[to];", sub, "_bal[to] = r + amount;"]
    elif b == "fee_on_transfer":
        move += [sub, "uint256 fee = amount > 0 ? 1 : 0;", "_bal[to] += amount - fee;", "_supply -= fee;"]
    else:
        move += [sub, "_bal[to] += amount;"]
    if b == "event_swapped":
        move.append("emit Transfer(to, from, amount);")
    elif b != "no_transfer_event":
        move.append("emit Transfer(from, to, amount);")

    owner = "msg.sender" if b == "spends_caller" else "from"
    slot = "_allow[msg.sender][from]" if b == "wrong_allowance_slot" else "_allow[from][msg.sender]"
    spend = []
    if b != "no_allowance_check":
        spend.append(_check(o, allow_cmp, "allowance"))
    if b != "allowance_not_spent":
        spend.append(f"{slot} = a - amount;" if b != "no_allowance_check" else f"if (a >= amount) {slot} = a - amount;")
    if o.approval_on_from:
        spend.append(f"emit Approval(from, msg.sender, {slot});")
    spend_block = "\n            ".join(spend)
    guard = "if (a != type(uint256).max) " if o.infinite else ""
    pre_move = []
    if b == "from_balance_boundary":
        pre_move.append(_check(o, "_bal[from] > amount", "balance"))
    if b == "from_zero_reverts":
        pre_move.append(_check(o, "amount > 0", "zero"))
    if b == "from_self_mints":
        pre_move.append("if (from == to) { _bal[to] += amount; emit Transfer(from, to, amount); return true; }")
    pre_move_block = "".join(f"{x}\n        " for x in pre_move)

    approve_set = "_allow[msg.sender][spender] += amount;" if b == "approve_adds" else "_allow[msg.sender][spender] = amount;"
    approve_emit = "" if b == "approve_no_event" else "emit Approval(msg.sender, spender, amount);"
    ret = "false" if b == "returns_false" else "true"
    ctor_emit = "emit Transfer(address(0), msg.sender, SUPPLY);" if o.ctor_event else ""
    move_block = "\n        ".join(move)

    return f"""// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

contract {name} {{
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
{errors}    uint256 private constant SUPPLY = 1_000_000e18;
{chr(10).join(state)}

    constructor() {{
        _bal[msg.sender] = SUPPLY;
        _supply = SUPPLY;
        {ctor_emit}
    }}

    function totalSupply() external view returns (uint256) {{ return _supply; }}
    function balanceOf(address account) external view returns (uint256) {{ return _bal[account]; }}
    function allowance(address owner, address spender) external view returns (uint256) {{ return _allow[owner][spender]; }}

    function transfer(address to, uint256 amount) external returns (bool) {{
        _move(msg.sender, to, amount);
        return {ret};
    }}

    function approve(address spender, uint256 amount) external returns (bool) {{
        {approve_set}
        {approve_emit}
        return true;
    }}

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {{
        uint256 a = _allow[from][msg.sender];
        {guard}{{
            {spend_block}
        }}
        {pre_move_block}_move({owner}, to, amount);
        return true;
    }}

    function _move(address from, address to, uint256 amount) internal {{
        {move_block}
    }}
}}
"""


def describe(o: Options) -> dict:
    return asdict(o)
