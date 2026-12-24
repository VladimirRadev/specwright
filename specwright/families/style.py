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


def strict_reverts(*refused: tuple[str, str, str]) -> dict[str, str]:
    """revert style -> a test that passes only on versions that refuse every call of `refused`, given as (caller, call,
    words of the string style), in exactly this way."""
    def test(data) -> str:
        steps = "".join(f"\n        vm.prank({who});\n        vm.expectRevert({data(words)});\n        {call};" for who, call, words in refused)
        return f"\n    function test_strict_revert_data() public {{{steps}\n    }}"
    return {"string": test('bytes("{}")'.format), "custom": test(lambda _: 'bytes4(keccak256("Refused()"))'), "bare": test(lambda _: 'bytes("")')}


def pins(strict: dict, seen: dict) -> str:
    """The strict tests for the options `seen` in the shown code. Some values cannot be tested, e.g. "emits nothing"."""
    return "\n".join(strict[option][value] for option, value in seen.items() if value in strict[option])
