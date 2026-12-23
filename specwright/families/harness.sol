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

// An ordinary ERC-20 token: a transfer moves exactly the amount and returns true, or it reverts because the balance
// or the allowance is too small. It calls nobody. Its creator receives the whole supply.
contract Coin {
    uint256 public immutable totalSupply;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    constructor(uint256 supply) {
        totalSupply = supply;
        balanceOf[msg.sender] = supply;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        return _move(msg.sender, to, amount);
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(allowance[from][msg.sender] >= amount, "coin: allowance");
        if (allowance[from][msg.sender] != type(uint256).max) allowance[from][msg.sender] -= amount;
        return _move(from, to, amount);
    }

    function _move(address from, address to, uint256 amount) private returns (bool) {
        require(balanceOf[from] >= amount, "coin: balance");
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        return true;
    }
}

abstract contract Harness {
    Vm internal constant vm = Vm(0x7109709ECfa91a80626fF3989D68f67F5b1DD12D);
    address internal constant ALICE = address(0xA11CE);
    address internal constant BOB = address(0xB0B);
    address internal constant CAROL = address(0xCA401);
    uint256 internal constant START = 1_800_000_000; // the time at which the contract under test is created

    // Creates the implementation under test with these constructor arguments; the test contract is its creator.
    function _create(bytes memory args) internal returns (address a) {
        vm.warp(START);
        string memory v = vm.envString("SW_VARIANT");
        bytes memory code = bytes.concat(vm.getCode(string.concat(v, ".sol:", v)), args);
        assembly { a := create(0, add(code, 0x20), mload(code)) }
        require(a != address(0), "harness: deploy failed");
    }

    function bound(uint256 x, uint256 lo, uint256 hi) internal pure returns (uint256) {
        return hi == lo ? lo : lo + (x % (hi - lo + 1));
    }
}
