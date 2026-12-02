"""Generic syntactic mutation operators. Each occurrence of a pattern yields one mutant.

Some mutants only change behaviour the spec leaves open (or none at all); the pack builder drops
every mutant the owner's answer suite cannot kill, so only spec-violating mutants are scored.
"""
from __future__ import annotations

import re

OPERATORS = [
    (r">=", ">", "relational >= to >"),
    (r"(?<![<>=!])>(?!=)", ">=", "relational > to >="),
    (r"!=", "==", "!= to =="),
    (r"(?<=\w) - (?=\w)", " + ", "minus to plus"),
    (r"return true;", "return false;", "return false"),
    (r"emit \w+\([^;]*\);", "", "delete emit"),
]


def mutants(source: str) -> list[tuple[str, str]]:
    """(description, mutated source) for every operator occurrence inside function bodies."""
    body_start = source.index("constructor")
    out = []
    for pattern, repl, desc in OPERATORS:
        for m in re.finditer(pattern, source[body_start:]):
            i, j = body_start + m.start(), body_start + m.end()
            out.append((f"{desc} at char {i}", source[:i] + repl + source[j:]))
    return out
