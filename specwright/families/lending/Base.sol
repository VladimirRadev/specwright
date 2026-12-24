interface IPool {
    function goldOf(address who) external view returns (uint256);
    function debtOf(address who) external view returns (uint256);
    function deposit(uint256 amount) external;
    function withdraw(uint256 amount) external;
    function borrow(uint256 amount) external;
    function repay(address borrower, uint256 amount) external;
    function collect(uint256 amount) external;
}

abstract contract Base is Harness {
    IPool internal t;
    Coin internal gold;
    Coin internal coin;
    uint256 internal constant POOL_COINS = 1_000_000e18; // coins in the pool at the start
    uint256 internal constant PURSE = 10_000e18; // gold and coins of ALICE, BOB and CAROL at the start, each

    function setUp() public virtual {
        gold = new Coin(3 * PURSE);
        coin = new Coin(POOL_COINS + 4 * PURSE);
        t = IPool(_create(abi.encode(address(gold), address(coin)))); // this test contract is the lender
        coin.transfer(address(t), POOL_COINS);
        coin.approve(address(t), type(uint256).max); // the lender keeps PURSE coins and no gold
        gold.approve(address(t), type(uint256).max);
        address[3] memory people = [ALICE, BOB, CAROL];
        for (uint256 i = 0; i < 3; i++) {
            gold.transfer(people[i], PURSE);
            coin.transfer(people[i], PURSE);
            vm.startPrank(people[i]);
            gold.approve(address(t), type(uint256).max);
            coin.approve(address(t), type(uint256).max);
            vm.stopPrank();
        }
    }
}
