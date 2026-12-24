"""Item 1 of the review: the static check works on solc's typed syntax tree, not on regexes."""
import pytest

import attack_suites as A
from specwright.evaluator import Workspace
from specwright.families import FAMILIES
from specwright.miners import TemplateMiner
from specwright.packs import Challenge

H = A.H
TOKEN, erc20 = FAMILIES["erc20"], FAMILIES["erc20"].render


@pytest.fixture(scope="module")
def ws():
    variants = {"Vref0": erc20.render("Vref0", erc20.Options()),
                "Vmut0": erc20.render("Vmut0", erc20.Options(), "overdraw_boundary")}
    with Workspace(TOKEN.base, variants, refs={"Vref0"}) as w:
        yield w


@pytest.mark.parametrize("name", ["COMMENT_IN_STRING", "SINGLE_QUOTE", "DOT_SPACE", "VM_ALIAS",
                                  "ANY_CHEAT", "GAS_PROBE", "IMPORT_NO_SPACE"])
def test_review_attack_suites_are_rejected(ws, name):
    run = ws.run_suite(getattr(A, name))
    assert run.error is not None and run.passed == {}, (name, run)


EXTRA = {
    "call option {value:}": H + "function test_x() public { address(t).call{value: 0}(\"\"); }\n}\n",
    "gasleft": H + "function test_x() public view { assert(gasleft() > 0); }\n}\n",
    "self call": H + "function f() external {}\nfunction test_x() public { this.f(); }\n}\n",
    "try/catch": H + "function test_x() public { try t.transfer(BOB, 1) {} catch {} }\n}\n",
    "IERC20 conversion": H + "function test_x() public { IERC20(address(1)).transfer(BOB, 1); }\n}\n",
    "vm variable passed on": H + "function test_x() public { Vm v = vm; v.prank(BOB); }\n}\n",
    "address(vm)": H + "function test_x() public view { assert(address(vm) != address(0)); }\n}\n",
    "codehash with space": H + "function test_x() public view { assert(address(t) . codehash != 0); }\n}\n",
    "second contract": H + "function test_x() public {}\n}\ncontract Other {}\n",
    "modifier": H + "modifier m() { _; }\nfunction test_x() public m {}\n}\n",
    "unlisted cheat code": H + "function test_x() public { vm.envString(\"HOME\"); }\n}\n",
    "inline forge config": H + "/// forge-config: default.fuzz.runs = 100000000\n"
                               "function test_x(uint256 a) public pure { assert(a == a); }\n}\n",
}


@pytest.mark.parametrize("name", list(EXTRA))
def test_more_escapes_are_rejected(ws, name):
    run = ws.run_suite(EXTRA[name])
    assert run.error is not None and run.passed == {}, (name, run)


def test_legitimate_suites_are_accepted(ws):
    ch = Challenge(0, "erc20", TOKEN.spec, TOKEN.base, "")
    for src in (TemplateMiner().write_suite(ch), TemplateMiner(extended=True).write_suite(ch), TOKEN.public_answer,
                H + "function test_x() public view { assert(address(this) != address(0)); }\n}\n"):
        run = ws.run_suite(src)
        assert run.error is None, run.error
