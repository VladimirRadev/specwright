"""Static suite check on solc's typed syntax tree, and the sandboxed forge runner that produces the
pass/fail matrix."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

MAX_BYTES = 65_536
MAX_TESTS = 200
BUILD_SECONDS = 120
PER_RUN_SECONDS = 30
SUITE_BUDGET_SECONDS = 240     # build plus every run of one suite
GAS_LIMIT = 30_000_000         # per test call (forge's default is about 9e18)
MEMORY_LIMIT = 33_554_432      # EVM memory per call, bytes
FORGE_THREADS = 1
PRLIMIT = ["prlimit", "--cpu=120", "--as=8589934592", "--fsize=268435456", "--nofile=1024", "--core=0", "--"]

ALLOWED_CHEATS = {"prank", "startPrank", "stopPrank", "expectRevert", "expectEmit", "assume", "warp", "roll", "label"}
# Syntax-tree node types a suite may contain. Everything else (inline assembly, call options such as
# {gas:} / {value:}, try/catch, modifiers, using-for, function types, ...) is rejected.
ALLOWED_NODES = {
    "SourceUnit", "PragmaDirective", "ImportDirective", "ContractDefinition", "InheritanceSpecifier",
    "IdentifierPath", "UserDefinedTypeName", "FunctionDefinition", "ParameterList", "VariableDeclaration",
    "ElementaryTypeName", "ArrayTypeName", "Mapping", "Block", "UncheckedBlock", "VariableDeclarationStatement",
    "ExpressionStatement", "IfStatement", "ForStatement", "WhileStatement", "DoWhileStatement", "Break",
    "Continue", "Return", "EmitStatement", "RevertStatement", "Literal", "Identifier", "MemberAccess",
    "IndexAccess", "IndexRangeAccess", "FunctionCall", "Assignment", "BinaryOperation", "UnaryOperation",
    "Conditional", "TupleExpression", "ElementaryTypeNameExpression", "NewExpression", "OverrideSpecifier",
    "StructuredDocumentation", "EventDefinition", "ErrorDefinition", "StructDefinition", "EnumDefinition",
    "EnumValue",
}
ADDRESS_MEMBERS_FORBIDDEN = {"code", "codehash", "call", "delegatecall", "staticcall", "send", "transfer"}
IDENTIFIERS_FORBIDDEN = {"gasleft", "selfdestruct", "suicide", "tx"}


def _type(node: dict) -> str:
    return (node.get("typeDescriptions") or {}).get("typeString") or ""


def ast_check(ast: dict) -> str | None:
    """Return None if the suite's syntax tree is acceptable, else the reason it is rejected."""
    top = ast.get("nodes", [])
    kinds = [n.get("nodeType") for n in top]
    imports = [n for n in top if n.get("nodeType") == "ImportDirective"]
    contracts = [n for n in top if n.get("nodeType") == "ContractDefinition"]
    if any(k not in ("PragmaDirective", "ImportDirective", "ContractDefinition") for k in kinds):
        return "only pragma, one import and one contract are allowed at file level"
    if len(imports) != 1 or imports[0].get("file") != "./Base.sol":
        return 'exactly one import, "./Base.sol", is allowed'
    if any(n.get("literals", [""])[0] != "solidity" for n in top if n.get("nodeType") == "PragmaDirective"):
        return "only the solidity pragma is allowed"
    c = contracts[0] if len(contracts) == 1 else None
    if not c or c.get("name") != "Suite" or c.get("contractKind") != "contract" or c.get("abstract") or \
            [b["baseName"].get("name") for b in c.get("baseContracts", [])] != ["Base"]:
        return "exactly one `contract Suite is Base` is allowed"

    tests = 0
    stack = [(ast, [])]
    while stack:
        node, parents = stack.pop()
        if isinstance(node, list):
            stack.extend((n, parents) for n in node)
            continue
        if not isinstance(node, dict):
            continue
        kind = node.get("nodeType")
        if kind is not None:
            if kind not in ALLOWED_NODES:
                return f"forbidden construct: {kind}"
            if (reason := _check_node(node, kind, parents)) is not None:
                return reason
            if kind == "FunctionDefinition" and node.get("name", "").startswith(("test", "invariant")):
                tests += 1
            parents = parents + [node]
        stack.extend((v, parents) for k, v in node.items() if isinstance(v, (dict, list)))
    if tests == 0:
        return "no test functions"
    if tests > MAX_TESTS:
        return "too many tests"
    return None


def _check_node(node: dict, kind: str, parents: list[dict]) -> str | None:
    parent = parents[-1] if parents else {}
    if "contract Vm" in _type(node) or (kind == "IdentifierPath" and node.get("name") == "Vm"):
        # Only `vm.<allowed cheat>(...)` on the harness's own `vm` may touch the cheat-code contract.
        grand = parents[-2] if len(parents) > 1 else {}
        if not (kind == "Identifier" and node.get("name") == "vm" and parent.get("nodeType") == "MemberAccess"
                and parent.get("memberName") in ALLOWED_CHEATS and grand.get("nodeType") == "FunctionCall"
                and grand.get("expression") is parent):
            return "forbidden cheat-code access"
    if kind == "FunctionCall" and node.get("kind") == "typeConversion" and _type(node).startswith("contract "):
        return "conversion to a contract type"
    if kind == "MemberAccess" and node.get("memberName") in ADDRESS_MEMBERS_FORBIDDEN and \
            _type(node.get("expression", {})) in ("address", "address payable"):
        return f"forbidden address member: {node['memberName']}"
    if kind == "Identifier" and node.get("name") in IDENTIFIERS_FORBIDDEN:
        return f"forbidden builtin: {node['name']}"
    if kind == "Identifier" and node.get("name") == "this" and not (
            parent.get("nodeType") == "FunctionCall" and parent.get("kind") == "typeConversion"
            and _type(parent) == "address"):
        return "`this` is allowed only as address(this)"
    if kind == "NewExpression" and node.get("typeName", {}).get("nodeType") not in ("ArrayTypeName", "ElementaryTypeName"):
        return "contract creation"
    if kind == "FunctionDefinition" and node.get("kind") != "function":
        return f"forbidden function kind: {node.get('kind')}"
    return None


def sandbox_prefix() -> list[str]:
    """A user + network namespace (no root needed). Refuses to run untrusted suites without one."""
    if not shutil.which("unshare"):
        raise RuntimeError("unshare not found: refusing to run untrusted suites without a network namespace")
    if not shutil.which("prlimit"):
        raise RuntimeError("prlimit not found: refusing to run untrusted suites without resource limits")
    return ["unshare", "--user", "--map-root-user", "--net"]


def solc_path() -> str:
    candidates = [os.environ.get("SW_SOLC", ""), "~/.local/share/svm/0.8.28/solc-0.8.28", "~/.svm/0.8.28/solc-0.8.28"]
    for c in candidates:
        if c and Path(c).expanduser().is_file():
            return str(Path(c).expanduser())
    raise RuntimeError("solc 0.8.28 not found; set SW_SOLC")


@dataclass
class SuiteRun:
    error: str | None = None                     # rejection, compile failure or timeout; None if it ran
    passed: dict[str, bool] = field(default_factory=dict)  # variant id -> every test passed
    false_alarm: bool = False                    # failed on a correct reference (the run stopped there)


class Workspace:
    """One forge project holding the harness and every variant of a challenge, compiled once.
    `refs` (correct references) run first; a suite that fails on one is not run further."""

    def __init__(self, base_sol: str, variants: dict[str, str], refs: Iterable[str] = ()):
        self.prefix = sandbox_prefix()
        forge = shutil.which("forge")
        if not forge:
            raise RuntimeError("forge not found")
        self.path = f"{Path(forge).parent}:/usr/bin:/bin"
        self.dir = Path(tempfile.mkdtemp(prefix="specwright-"))
        (self.dir / "src").mkdir()
        (self.dir / "test").mkdir()
        (self.dir / "foundry.toml").write_text(
            f'[profile.default]\nsolc = "{solc_path()}"\noffline = true\nffi = false\nast = true\n'
            f'gas_limit = {GAS_LIMIT}\nmemory_limit = {MEMORY_LIMIT}\n'
            'fs_permissions = [{ access = "read", path = "./out" }]\n\n[fuzz]\nruns = 64\nseed = "0x5eed"\n')
        (self.dir / "test" / "Base.sol").write_text(base_sol)
        self.refs = set(refs)
        self.ids = sorted(variants, key=lambda v: (v not in self.refs, v))
        for vid, source in variants.items():
            (self.dir / "src" / f"{vid}.sol").write_text(source)
        res = self._forge(["build", "--quiet"], timeout=300)
        if res.returncode != 0:
            raise RuntimeError(f"variants do not compile:\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}")

    def env(self, variant: str = "") -> dict[str, str]:
        return {"PATH": self.path, "HOME": str(self.dir), "SW_VARIANT": variant}

    def command(self, args: list[str]) -> list[str]:
        extra = ["--threads", str(FORGE_THREADS)] if args[0] == "test" else []
        return self.prefix + PRLIMIT + ["forge", *args, *extra]

    def _forge(self, args, variant="", timeout=PER_RUN_SECONDS):
        return subprocess.run(self.command(args), cwd=self.dir, capture_output=True, text=True,
                              timeout=timeout, env=self.env(variant))

    def run_suite(self, src: str, budget: float | None = SUITE_BUDGET_SECONDS) -> SuiteRun:
        """`budget` caps build plus runs in seconds; None (the owner's certification run) means no cap."""
        if len(src.encode()) > MAX_BYTES:
            return SuiteRun(error="too large")
        if "forge-config" in src.lower():
            return SuiteRun(error="static check: inline forge configuration")  # would override fuzz runs etc.
        deadline = time.monotonic() + (budget if budget is not None else float("inf"))
        path = self.dir / "test" / "Suite.t.sol"
        path.write_text(src)
        try:
            try:
                build = self._forge(["build", "--quiet"], timeout=BUILD_SECONDS)
            except subprocess.TimeoutExpired:
                return SuiteRun(error="build timed out")
            if build.returncode != 0:
                return SuiteRun(error="does not compile")
            try:
                ast = json.loads((self.dir / "out" / "Suite.t.sol" / "Suite.json").read_text())["ast"]
            except (OSError, KeyError, ValueError):
                return SuiteRun(error="no syntax tree")
            if (reason := ast_check(ast)) is not None:
                return SuiteRun(error=f"static check: {reason}")
            run = SuiteRun()
            for vid in self.ids:
                left = deadline - time.monotonic()
                if left <= 0:
                    break  # budget spent: unrun references count as failed, unrun mutants as not caught
                run.passed[vid] = self._passes(vid, min(PER_RUN_SECONDS, left))
                if not run.passed[vid] and vid in self.refs:
                    run.false_alarm = True
                    break
            return run
        finally:
            path.unlink(missing_ok=True)
            shutil.rmtree(self.dir / "out" / "Suite.t.sol", ignore_errors=True)

    def _passes(self, vid: str, timeout: float) -> bool:
        try:
            res = self._forge(["test", "--match-contract", "^Suite$", "--json"], variant=vid, timeout=timeout)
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
