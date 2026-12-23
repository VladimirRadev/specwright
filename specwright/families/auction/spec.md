# Specification: an auction for one item

One item is for sale. Whoever has bid most when the auction closes gets the item, and the seller gets that bid. Everybody
who was outbid can take their coins back.

The harness creates the token `coin`, the token `item` (one single unit: whoever holds it owns the item) and the auction,
exposed as `t` (type `IAuction`), at the time `START`. The test contract creates the auction, so it is the **seller**. The
auction holds the item from the start. ALICE, BOB, CAROL and the seller each start with `PURSE` coins and have given the
auction an unlimited allowance. The token refuses (reverts) a transfer of more than the sender has. `MINIMUM` is 100
coins, `DURATION` one day and `EXTENSION` ten minutes, both in seconds.

## Required behaviour

- **R1** `bid(amount)` moves exactly `amount` coins from the caller to the auction; then `leader()` is the caller and `price()` is `amount`. Before the first bid `leader()` is `address(0)` and `price()` is 0.
- **R2** The first bid MUST revert if it is lower than `MINIMUM`; a bid of exactly `MINIMUM` succeeds. Every later bid MUST revert unless it is higher than `price()`: an equal bid is refused.
- **R3** Bids are taken before the time `closes()`. In the second `closes()` and at any later time `bid` MUST revert, also after `finish`.
- **R4** `closes()` is `START + DURATION` at first. A bid made when fewer than `EXTENSION` seconds are left moves `closes()` to the time of that bid plus `EXTENSION`; every other bid leaves it as it is.
- **R5** A new bid adds the whole bid that led before to `refundOf(its bidder)`, on top of what already waits there. This also holds when leaders raise their own bid. The leading bid itself is not part of `refundOf`.
- **R6** `refund()` moves exactly `refundOf(caller)` coins from the auction to the caller and sets `refundOf(caller)` to 0. It is possible at any time, before and after the auction closes and after `finish`.
- **R7** `finish()` can be called by anybody from the second `closes()` on. It moves the leading bid, exactly as many coins as `price()` showed until then, to the seller and the item to the person who was `leader()` until then, whether or not all refunds were taken.
- **R8** If there was no bid, `finish()` moves the item back to the seller, and no coins.
- **R9** `finish()` MUST revert before the time `closes()`, and it MUST revert if it succeeded before.
- **R10** Every call that breaks none of these rules succeeds, except where the list below leaves it open.

## Left open (implementations differ; a suite must not depend on these)

- The revert data: a string, a custom error, or no data at all.
- Events: which ones the auction emits, if any.
- A `refund` when nothing waits for the caller, also when the caller leads: it may revert, or succeed without moving coins.
- Whether the seller may bid.
- What `leader()`, `price()` and `closes()` return after `finish`.
- Coins or items that reach the auction in another way than described above.
- What happens if the clock runs backwards or jumps more than 1,000 years ahead: a suite must not do either.
- Storage layout, gas use, code shape and additional functions.
