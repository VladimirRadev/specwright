"""Item 2 of the review: minimal environment, limits, refs first, no silent fallback."""
import ast
import signal
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from specwright import evaluator
from specwright.evaluator import Workspace
from specwright.families import FAMILIES

H = 'pragma solidity 0.8.28;\nimport "./Base.sol";\ncontract Suite is Base {\n'
erc20 = FAMILIES["erc20"].render
VARIANTS = {"Vref0": erc20.render("Vref0", erc20.Options()),
            "Vref1": erc20.render("Vref1", erc20.Options(revert="custom")),
            "Vmut0": erc20.render("Vmut0", erc20.Options(), "overdraw_boundary"),
            "Vmut1": erc20.render("Vmut1", erc20.Options(), "approve_adds")}


@pytest.fixture(scope="module")
def ws():
    with Workspace(FAMILIES["erc20"].base, VARIANTS, refs={"Vref0", "Vref1"}) as w:
        yield w


def test_forge_gets_only_path_home_and_variant(ws):
    env = ws.env("Vref0")
    assert set(env) == {"PATH", "HOME", "SW_VARIANT"}
    assert env["HOME"] == str(ws.dir) and env["SW_VARIANT"] == "Vref0"


def test_generated_config_limits_gas_and_threads(ws):
    toml = (ws.dir / "foundry.toml").read_text()
    assert f"gas_limit = {evaluator.GAS_LIMIT}" in toml and evaluator.GAS_LIMIT <= 100_000_000
    assert "ffi = false" in toml and "offline = true" in toml
    assert "shrink_run_limit = 0" in toml  # looking for the smallest failing input took up to 18 s of the 30 s of a run
    cmd = ws.command(["test"])
    if sys.platform == "darwin":
        assert cmd[:2] == ["/usr/bin/sandbox-exec", "-p"] and "(deny network*)" in cmd[2]
        assert cmd[3:6] == [sys.executable, "-I", "-c"] and "setrlimit" in cmd[6] and cmd[7] == "forge"
    else:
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


def _platform(monkeypatch, name):
    monkeypatch.setattr(evaluator, "sys", SimpleNamespace(platform=name, executable=sys.executable))


def test_refuses_to_run_without_unshare(monkeypatch):
    _platform(monkeypatch, "linux")
    monkeypatch.setattr(evaluator.shutil, "which", lambda name: None if name == "unshare" else "/usr/bin/" + name)
    with pytest.raises(RuntimeError, match="unshare"):
        evaluator.sandbox_prefix()


def test_refuses_to_run_without_prlimit(monkeypatch):
    _platform(monkeypatch, "linux")
    monkeypatch.setattr(evaluator.shutil, "which", lambda name: None if name == "prlimit" else "/usr/bin/" + name)
    with pytest.raises(RuntimeError, match="prlimit"):
        evaluator.sandbox_prefix()


def test_linux_sandbox_is_unchanged(monkeypatch, tmp_path):
    _platform(monkeypatch, "linux")
    monkeypatch.setattr(evaluator.shutil, "which", lambda name: "/usr/bin/" + name)
    assert evaluator.sandbox_prefix(tmp_path) == ["unshare", "--user", "--map-root-user", "--net"]
    assert evaluator.limits_prefix() == evaluator.PRLIMIT == [
        "prlimit", "--cpu=120", "--as=8589934592", "--fsize=268435456", "--nofile=1024", "--core=0", "--"]


def test_refuses_to_run_without_sandbox_exec_on_macos(monkeypatch, tmp_path):
    _platform(monkeypatch, "darwin")
    monkeypatch.setattr(evaluator.shutil, "which", lambda name: None if "sandbox-exec" in name else "/usr/bin/" + name)
    with pytest.raises(RuntimeError, match="sandbox-exec"):
        evaluator.sandbox_prefix(tmp_path)


def test_macos_profile_needs_a_work_folder_and_refuses_odd_paths(monkeypatch, tmp_path):
    _platform(monkeypatch, "darwin")
    monkeypatch.setattr(evaluator.shutil, "which", lambda name: name)
    with pytest.raises(ValueError, match="work folder"):
        evaluator.sandbox_prefix()
    with pytest.raises(ValueError, match="work folder"):
        evaluator.darwin_profile('/tmp/a")(allow file-write*')


# Positive and negative controls: real commands through the real sandbox of this platform.

CONNECT = """import socket, sys
try:
    socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=5)
except OSError as e:
    print("blocked:", e); sys.exit(3)
print("connected")
"""
WRITE = """import sys
try:
    open(sys.argv[1], "w").write("x")
except OSError as e:
    print("blocked:", e); sys.exit(3)
print("written")
"""


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def _sandboxed(work, cmd):
    return evaluator.sandbox_prefix(work) + evaluator.limits_prefix() + cmd


def test_network_connection_fails_inside_the_sandbox_and_works_outside(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as server:
        cmd = [sys.executable, "-I", "-c", CONNECT, str(server.getsockname()[1])]
        outside = _run(cmd)
        inside = _run(_sandboxed(tmp_path, cmd))
    assert (outside.returncode, outside.stdout) == (0, "connected\n"), outside
    assert inside.returncode == 3 and inside.stdout.startswith("blocked:"), inside


@pytest.mark.skipif(sys.platform != "darwin", reason="only the macOS sandbox restricts file writes")
def test_writes_outside_the_work_folder_fail_inside_the_sandbox(tmp_path):
    work, elsewhere = tmp_path / "work", tmp_path / "elsewhere"
    work.mkdir(), elsewhere.mkdir()
    (work / "link").symlink_to(elsewhere)
    in_work = _run(_sandboxed(work, [sys.executable, "-I", "-c", WRITE, str(work / "a.txt")]))
    outside = _run(_sandboxed(work, [sys.executable, "-I", "-c", WRITE, str(elsewhere / "b.txt")]))
    via_link = _run(_sandboxed(work, [sys.executable, "-I", "-c", WRITE, str(work / "link" / "c.txt")]))
    unsandboxed = _run([sys.executable, "-I", "-c", WRITE, str(elsewhere / "d.txt")])
    assert in_work.returncode == 0 and (work / "a.txt").read_text() == "x", in_work
    assert outside.returncode == 3 and "Operation not permitted" in outside.stdout, outside
    assert via_link.returncode == 3 and "Operation not permitted" in via_link.stdout, via_link
    assert not (elsewhere / "b.txt").exists() and not (elsewhere / "c.txt").exists()
    assert unsandboxed.returncode == 0 and (elsewhere / "d.txt").read_text() == "x", unsandboxed


def test_resource_limits_hold_inside_the_sandbox(tmp_path):
    names = [a[2:].split("=")[0] for a in evaluator.PRLIMIT[1:-1]]
    code = ("import resource\nprint({n: resource.getrlimit(getattr(resource, 'RLIMIT_' + n.upper())) for n in %r})"
            % names)
    res = _run(_sandboxed(tmp_path, [sys.executable, "-I", "-c", code]))
    assert res.returncode == 0, res
    got = ast.literal_eval(res.stdout)
    for arg in evaluator.PRLIMIT[1:-1]:
        name, value = arg[2:].split("=")
        if sys.platform == "darwin" and name in evaluator.DARWIN_UNENFORCED:
            continue
        assert got[name] == (int(value), int(value)), (name, got)


@pytest.mark.parametrize("limit, code, failure", [
    ({"cpu": 1}, "import time\nt = time.time()\nwhile time.time() - t < 20: pass", -signal.SIGXCPU),
    ({"fsize": 1000}, "import sys\nwith open(sys.argv[1], 'wb') as f: f.write(b'x' * 5000)", "File too large"),
    ({"nofile": 16}, "fs = [open('/dev/null') for _ in range(32)]", "Too many open files"),
])
def test_setrlimit_wrapper_enforces_each_limit(tmp_path, limit, code, failure):
    """The macOS wrapper with a small limit fails the command; the same command without it succeeds."""
    limited = _run(evaluator.rlimit_wrapper(limit) + [sys.executable, "-I", "-c", code, str(tmp_path / "big")])
    if isinstance(failure, int):
        # soft and hard limit are equal: macOS sends SIGXCPU, Linux kills at the hard limit
        assert limited.returncode in (failure, -signal.SIGKILL), limited
    else:
        assert limited.returncode != 0 and failure in limited.stderr, limited
    if "fsize" in limit:
        assert (tmp_path / "big").stat().st_size == limit["fsize"]
    quick = code.replace("< 20", "< 2")
    unlimited = _run(evaluator.rlimit_wrapper({}) + [sys.executable, "-I", "-c", quick, str(tmp_path / "ok")])
    assert unlimited.returncode == 0, unlimited


def test_a_failing_input_of_one_suite_is_not_tried_on_the_next(ws):
    """forge keeps the inputs that broke a test and tries them first on the next test of the same name. Then a verdict
    would depend on who was judged before."""
    def suite(condition):
        return H + f"function test_f(uint256 x) public {{ assert({condition}); t.approve(BOB, x); }}\n}}\n"
    rare = suite("keccak256(abi.encode(x)) != 0x42fe2c6839609ffb230e0fccfa1a19826c7f011657eabe33f62bc4ae927b8df8")  # wrong for x = 987654321 only
    alone = ws.run_suite(rare)
    assert ws.run_suite(suite("x < 987654321")).false_alarm  # forge reduces the number that breaks this one to 987654321
    assert ws.run_suite(rare).passed == alone.passed and not alone.false_alarm
