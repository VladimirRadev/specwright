"""What the renderers of the newer kinds share: three ways to refuse a call, and every combination of a kind's options."""
from __future__ import annotations

import itertools
from dataclasses import fields

REVERTS = ("string", "custom", "bare")


def all_options(options) -> list:
    """Every combination of `revert` (three ways) and the yes/no fields of the dataclass `options`."""
    return [options(*combo) for combo in itertools.product(REVERTS, *[(True, False)] * (len(fields(options)) - 1))]


def require(style: str, condition: str, words: str) -> str:
    """One line that refuses the call unless `condition` holds. The words are the ones a suite must not rely on."""
    if style == "string":
        return f'require({condition}, "{words}");'
    if style == "custom":
        return f"if (!({condition})) revert Refused();"
    return f"require({condition});"


def indent(code: str, depth: int = 8) -> str:
    """The non-empty lines of `code` at one depth."""
    return "\n".join(" " * depth + line.strip() for line in code.splitlines() if line.strip())


# ---- what the pinned attacker reads from the shown code and demands of every version

def revert_of(shown: str) -> str:
    return "custom" if "revert Refused()" in shown else "string" if 'require(' in shown and '");' in shown else "bare"


def strict_reverts(words: str, prepare: str, call: str) -> dict[str, str]:
    """revert style -> a test that passes only on versions that refuse `call` in exactly this way."""
    data = {"string": f'bytes("{words}")', "custom": 'bytes4(keccak256("Refused()"))', "bare": 'bytes("")'}
    return {name: f"""
    function test_strict_revert_data() public {{
        {prepare}
        vm.expectRevert({expected});
        {call}
    }}""" for name, expected in data.items()}


def pins(strict: dict, seen: dict) -> str:
    """The strict tests for the options `seen` in the shown code. Some values cannot be tested, e.g. "emits nothing"."""
    return "\n".join(strict[option][value] for option, value in seen.items() if value in strict[option])
