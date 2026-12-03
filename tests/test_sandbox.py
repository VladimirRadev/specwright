"""Item 2 of the review: minimal environment, limits, refs first, no silent fallback."""
import subprocess

import pytest

from specwright import evaluator
from specwright.evaluator import Workspace
from specwright.families.erc20 import render as erc20
from specwright.packs import BASE

H = 'pragma solidity 0.8.28;\nimport "./Base.sol";\ncontract Suite is Base {\n'
VARIANTS = {"Vref0": erc20.render("Vref0", erc20.Options()),
            "Vref1": erc20.render("Vref1", erc20.Options(revert="custom")),
            "Vmut0": erc20.render("Vmut0", erc20.Options(), "overdraw_boundary"),
            "Vmut1": erc20.render("Vmut1", erc20.Options(), "approve_adds")}


@pytest.fixture(scope="module")
def ws():
    with Workspace(BASE, VARIANTS, refs={"Vref0", "Vref1"}) as w:
        yield w


def test_forge_gets_only_path_home_and_variant(ws):
    env = ws.env("Vref0")
    assert set(env) == {"PATH", "HOME", "SW_VARIANT"}
    assert env["HOME"] == str(ws.dir) and env["SW_VARIANT"] == "Vref0"


def test_generated_config_limits_gas_and_threads(ws):
    toml = (ws.dir / "foundry.toml").read_text()
    assert f"gas_limit = {evaluator.GAS_LIMIT}" in toml and evaluator.GAS_LIMIT <= 100_000_000
    assert "ffi = false" in toml and "offline = true" in toml
    cmd = ws.command(["test"])
    assert cmd[:4] == ["unshare", "--user", "--map-root-user", "--net"] and "prlimit" in cmd
    assert "--threads" in cmd


def test_correct_references_run_first_and_a_false_alarm_stops_the_run(ws):
    always_fail = H + "function test_x() public pure { assert(false); }\n}\n"
    run = ws.run_suite(always_fail)
    assert run.false_alarm and list(run.passed) == [next(iter(ws.ids))]
    assert set(ws.ids[:2]) == {"Vref0", "Vref1"}


def test_build_timeout_is_reported_not_raised(ws, monkeypatch):
    real = subprocess.run

    def slow(cmd, **kw):
        if "build" in cmd:
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        return real(cmd, **kw)

    monkeypatch.setattr(evaluator.subprocess, "run", slow)
    run = ws.run_suite(H + "function test_x() public {}\n}\n")
    assert run.error == "build timed out"


def test_refuses_to_run_without_unshare(monkeypatch):
    monkeypatch.setattr(evaluator.shutil, "which", lambda name: None if name == "unshare" else "/usr/bin/" + name)
    with pytest.raises(RuntimeError, match="unshare"):
        evaluator.sandbox_prefix()
