interface IPlan {
    function earned() external view returns (uint256);
    function paid() external view returns (uint256);
    function claim(uint256 amount) external;
    function stop() external;
}

abstract contract Base is Harness {
    IPlan internal t;
    Coin internal coin;
    uint256 internal constant TOTAL = 1_000e18; // coins in the plan at the start, all there are
    uint256 internal constant WAIT = 90 days;
    uint256 internal constant YEAR = 365 days;

    function setUp() public virtual {
        coin = new Coin(TOTAL);
        t = IPlan(_create(abi.encode(address(coin), ALICE))); // this test contract is the employer, ALICE the worker
        coin.transfer(address(t), TOTAL);
    }
}
