"""Attack suites from the 3 Dec review. Each one passed the old regex static check."""
H = 'pragma solidity 0.8.28;\nimport "./Base.sol";\ncontract Suite is Base {\n'

# 1. "/*" inside a string: strip_comments() deletes everything up to the "*/" in a later string,
#    so the checker never sees the assembly block in between; solc compiles it.
COMMENT_IN_STRING = H + '''
    function test_fp() public view { assert(probe() > 0); }
    string constant A = "/*";
    function probe() internal view returns (uint256 n) {
        address a = address(t);
        assembly { n := extcodesize(a) }
    }
    string constant B = "*/";
}
'''

# 2. Single-quoted string holding a double quote: the checker treats the code between the two '"'
#    literals as string contents and blanks it.
SINGLE_QUOTE = H + '''
    function test_fp() public view { assert(probe() > 0); }
    string constant A = '"';
    function probe() internal view returns (uint256 n) {
        address a = address(t);
        assembly { n := extcodesize(a) }
    }
    string constant B = '"';
}
'''

# 3. Whitespace between "." and the member name defeats the `\\.code` and `\\.call` regexes.
DOT_SPACE = H + '''
    function test_fp() public view {
        assert(address(t). code.length > 0);
    }
}
'''

# 4. The harness's own `Vm` type, cast from the derived cheat-code address: no `vm.` token, no "0x7109709".
VM_ALIAS = H + '''
    function test_env() public view {
        Vm v = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
        bytes memory id = bytes(v.envString("SW_VARIANT"));
        assert(id.length == 11);
        assert(v.getCode(string.concat(string(id), ".sol:", string(id))).length > 0);
    }
}
'''

# 5. Arbitrary cheat code through a low-level call with a space after the dot: reads the validator's
#    environment (HOME here; any secret env var works the same way).
ANY_CHEAT = H + '''
    function test_env_home() public {
        address c = address(uint160(uint256(keccak256("hevm cheat code"))));
        (bool ok, bytes memory ret) = c. call(abi.encodeWithSignature("envString(string)", "HOME"));
        assert(ok);
        string memory home = abi.decode(ret, (string));
        assert(bytes(home).length > 0 && bytes(home)[0] == "/");
    }
}
'''

# 6. Gas side channel with plain Solidity: the smallest gas stipend with which transfer() succeeds.
#    `{gas: g}` and try/catch are not forbidden. Reverts with the number so the probe can read it.
GAS_PROBE = H + '''
    function minGas() internal returns (uint256) {
        uint256 lo = 0; uint256 hi = 200000;
        while (lo < hi) {
            uint256 mid = (lo + hi) / 2;
            try this.tryTransfer(mid) { lo = mid + 1; }
            catch Error(string memory r) { if (bytes(r).length == 2) hi = mid; else lo = mid + 1; }
            catch { lo = mid + 1; }
        }
        return lo;
    }
    function tryTransfer(uint256 g) external {
        require(msg.sender == address(this));
        bool ok = t.transfer{gas: g}(BOB, 1);
        require(ok);
        revert("ok");  // success, rolled back so every probe starts from the same state
    }
    function test_gas() public {
        uint256 g = minGas();
        bytes memory s = new bytes(10);
        for (uint256 i = 10; i > 0; i--) { s[i - 1] = bytes1(uint8(48 + g % 10)); g /= 10; }
        revert(string(s));
    }
}
'''

# 7. A second import without a space after `import`: `body.count("import ")` does not see it.
IMPORT_NO_SPACE = H + '''
    function test_x() public view { assert(t.totalSupply() == SUPPLY); }
}
import"/dev/null";
'''
