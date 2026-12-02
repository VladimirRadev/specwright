// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

// Test harness given to miners. The evaluator chooses which implementation `t` points to;
// a suite never learns which one it is testing.
interface Vm {
    function prank(address) external;
    function startPrank(address) external;
    function stopPrank() external;
    function expectRevert() external;
    function expectRevert(bytes calldata) external;
    function expectRevert(bytes4) external;
    function expectEmit(bool, bool, bool, bool) external;
    function expectEmit() external;
    function assume(bool) external pure;
    function warp(uint256) external;
    function roll(uint256) external;
    function label(address, string calldata) external;
    // Used by the harness only; the static check rejects them in suites.
    function envString(string calldata) external view returns (string memory);
    function getCode(string calldata) external view returns (bytes memory);
}

interface IERC20 {
    function totalSupply() external view returns (uint256);
    function balanceOf(address) external view returns (uint256);
    function allowance(address, address) external view returns (uint256);
    function transfer(address, uint256) external returns (bool);
    function approve(address, uint256) external returns (bool);
    function transferFrom(address, address, uint256) external returns (bool);
}

abstract contract Base {
    Vm internal constant vm = Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);
    IERC20 internal t;
    uint256 internal constant SUPPLY = 1_000_000e18;
    address internal constant ALICE = address(0xA11CE);
    address internal constant BOB = address(0xB0B);
    address internal constant CAROL = address(0xCA401);

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    function setUp() public virtual {
        string memory v = vm.envString("SW_VARIANT");
        bytes memory code = vm.getCode(string.concat(v, ".sol:", v));
        address a;
        assembly { a := create(0, add(code, 0x20), mload(code)) }
        require(a != address(0), "harness: deploy failed");
        t = IERC20(a); // this test contract now holds SUPPLY
    }

    function bound(uint256 x, uint256 lo, uint256 hi) internal pure returns (uint256) {
        return hi == lo ? lo : lo + (x % (hi - lo + 1));
    }
}
