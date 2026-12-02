"""Static suite check and the sandboxed forge runner that produces the pass/fail matrix."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MAX_BYTES = 65_536
MAX_TESTS = 200
PER_RUN_SECONDS = 30
ALLOWED_CHEATS = {"prank", "startPrank", "stopPrank", "expectRevert", "expectEmit", "assume", "warp", "roll", "label"}
# Constructs that let a suite inspect which implementation it runs against, or escape the harness.
FORBIDDEN = [
    (r"\bassembly\b", "inline assembly"),
    (r"\.code(hash)?\b", "code introspection"),
    (r"\bextcode(size|hash|copy)\b", "code introspection"),
    (r"\bgasleft\s*\(", "gas introspection"),
    (r"\.(call|delegatecall|staticcall)\s*[({]", "low-level call"),
    (r"\bselfdestruct\b", "selfdestruct"),
    (r"\binterface\b", "interface declaration"),
    (r"0x7109709", "cheat-code address"),
]
HEADER = re.compile(r'^\s*(//[^\n]*\n\s*)*pragma solidity 0\.8\.28;\s*import "\./Base\.sol";', re.S)

FOUNDRY_TOML = """[profile.default]
solc = "0.8.28"
offline = true
ffi = false
fs_permissions = [{ access = "read", path = "./out" }]

[fuzz]
runs = 64
seed = "0x5eed"
"""


def strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def static_check(src: str) -> str | None:
    """Return None if the suite is acceptable, else the reason it is rejected."""
    if len(src.encode()) > MAX_BYTES:
        return "too large"
    if not HEADER.match(src):
        return 'must start with `pragma solidity 0.8.28;` and `import "./Base.sol";`'
    code = strip_comments(src)
    body = re.sub(r'"(\\.|[^"\\])*"', '""', code)  # ignore string contents
    if body.count("import ") != 1:
        return "only the Base.sol import is allowed"
    contracts = re.findall(r"\b(contract|library|abstract\s+contract)\s+(\w+)", body)
    if contracts != [("contract", "Suite")] or not re.search(r"\bcontract\s+Suite\s+is\s+Base\b", body):
        return "exactly one `contract Suite is Base` is allowed"
    for pattern, reason in FORBIDDEN:
        if re.search(pattern, body):
            return f"forbidden: {reason}"
    for m in re.finditer(r"\bvm\b(\s*\.\s*(\w+))?", body):
        if m.group(2) not in ALLOWED_CHEATS:
            return f"forbidden cheat code: vm.{m.group(2)}" if m.group(2) else "forbidden: bare `vm` reference"
    tests = len(re.findall(r"\bfunction\s+test\w*\s*\(", body))
    if tests == 0:
        return "no test functions"
    if tests > MAX_TESTS:
        return "too many tests"
    return None


def _sandbox_prefix() -> list[str]:
    # A user + network namespace needs no root; without it, forge still runs offline with ffi disabled.
    if shutil.which("unshare") and os.environ.get("SW_NO_SANDBOX") != "1":
        return ["unshare", "--user", "--map-root-user", "--net"]
    return []


@dataclass
class SuiteRun:
    error: str | None = None                     # static-check or compile failure, or None
    passed: dict[str, bool] = field(default_factory=dict)  # variant id -> every test passed


class Workspace:
    """One forge project holding the harness and every variant of a challenge, compiled once."""

    def __init__(self, base_sol: str, variants: dict[str, str]):
        self.dir = Path(tempfile.mkdtemp(prefix="specwright-"))
        (self.dir / "src").mkdir()
        (self.dir / "test").mkdir()
        (self.dir / "foundry.toml").write_text(FOUNDRY_TOML)
        (self.dir / "test" / "Base.sol").write_text(base_sol)
        self.ids = list(variants)
        for vid, source in variants.items():
            (self.dir / "src" / f"{vid}.sol").write_text(source)
        self._forge(["build", "--quiet"], timeout=300, check=True)

    def _forge(self, args, env=None, timeout=PER_RUN_SECONDS, check=False):
        res = subprocess.run(_sandbox_prefix() + ["forge", *args], cwd=self.dir, capture_output=True,
                             text=True, timeout=timeout, env={**os.environ, **(env or {})})
        if check and res.returncode != 0:
            raise RuntimeError(f"forge {' '.join(args)} failed:\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}")
        return res

    def run_suite(self, src: str, check: bool = True) -> SuiteRun:
        if check and (reason := static_check(src)):
            return SuiteRun(error=reason)
        path = self.dir / "test" / "Suite.t.sol"
        path.write_text(src)
        try:
            build = self._forge(["build", "--quiet"], timeout=120)
            if build.returncode != 0:
                return SuiteRun(error="does not compile")
            run = SuiteRun()
            for vid in self.ids:
                run.passed[vid] = self._passes(vid)
            return run
        finally:
            path.unlink(missing_ok=True)

    def _passes(self, vid: str) -> bool:
        try:
            res = self._forge(["test", "--match-contract", "^Suite$", "--json"], env={"SW_VARIANT": vid})
        except subprocess.TimeoutExpired:
            return False  # a timeout counts as a failing run
        try:
            results = [r for suite in json.loads(res.stdout).values() for r in suite["test_results"].values()]
        except (json.JSONDecodeError, KeyError, AttributeError):
            return False
        return bool(results) and all(r["status"] == "Success" for r in results)

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
