// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

// Our own small copy of the mistake that hit bZx in September 2020. This is NOT bZx's code, only the same error:
// the receiver's balance is read one step too early. For two different people nothing goes wrong. If sender and
// receiver are the same person, the last line puts back the old balance plus the amount: send 100 to yourself, own 200.
contract OneLine {
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    uint256 public constant totalSupply = 1_000_000e18;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    constructor() {
        balanceOf[msg.sender] = totalSupply;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        move(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        allowance[from][msg.sender] -= amount;
        move(from, to, amount);
        return true;
    }

    function move(address from, address to, uint256 amount) private {
        uint256 senderHas = balanceOf[from];
        uint256 receiverHas = balanceOf[to]; // the one line: it belongs below the next one
        balanceOf[from] = senderHas - amount;
        balanceOf[to] = receiverHas + amount;
        emit Transfer(from, to, amount);
    }
}
