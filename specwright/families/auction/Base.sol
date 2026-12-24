interface IAuction {
    function leader() external view returns (address);
    function price() external view returns (uint256);
    function closes() external view returns (uint256);
    function refundOf(address who) external view returns (uint256);
    function bid(uint256 amount) external;
    function refund() external;
    function finish() external;
}

abstract contract Base is Harness {
    IAuction internal t;
    Coin internal coin;
    Coin internal item; // there is one unit of it: whoever holds it owns the item
    uint256 internal constant PURSE = 1_000_000; // coins of ALICE, BOB, CAROL and the seller at the start, each
    uint256 internal constant MINIMUM = 100;
    uint256 internal constant DURATION = 1 days;
    uint256 internal constant EXTENSION = 10 minutes;

    function setUp() public virtual {
        coin = new Coin(4 * PURSE);
        item = new Coin(1);
        t = IAuction(_create(abi.encode(address(coin), address(item)))); // this test contract is the seller
        item.transfer(address(t), 1);
        coin.approve(address(t), type(uint256).max);
        address[3] memory people = [ALICE, BOB, CAROL];
        for (uint256 i = 0; i < 3; i++) {
            coin.transfer(people[i], PURSE);
            vm.prank(people[i]);
            coin.approve(address(t), type(uint256).max);
        }
    }
}
