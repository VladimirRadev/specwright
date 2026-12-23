# Specification: a small lending pool

A lender has put coins into the pool. Anybody can leave gold in it as security, borrow coins worth up to half of that
gold, and pay them back with 10% interest a year. One unit of gold counts as much as one unit of coins.

The harness creates the two tokens `gold` and `coin` and the pool, exposed as `t` (type `IPool`). The test contract
creates the pool, so it is the **lender**. The pool starts with `POOL_COINS` coins; ALICE, BOB and CAROL each start with
`PURSE` gold and `PURSE` coins, the lender with `PURSE` coins and no gold. All four have given the pool an unlimited
allowance for both tokens.
Both tokens refuse (revert) a transfer of more than the sender has.

## Required behaviour

- **R1** `deposit(amount)` moves exactly `amount` gold from the caller to the pool and raises `goldOf(caller)` by exactly `amount`. It is possible at any time, whatever the caller owes.
- **R2** `withdraw(amount)` moves exactly `amount` gold from the pool to the caller and lowers `goldOf(caller)` by exactly `amount`. It MUST revert if `amount` exceeds `goldOf(caller)`.
- **R3** `borrow(amount)` moves exactly `amount` coins from the pool to the caller and raises `debtOf(caller)` by exactly `amount`.
- **R4** The limit: right after a `borrow` or a `withdraw`, twice the caller's whole debt, interest included, is not more than the caller's gold: `2 * debtOf(caller) <= goldOf(caller)`. A `borrow` or `withdraw` that would break the limit MUST revert; one that ends exactly at the limit succeeds.
- **R5** Interest: a debt grows by 10% per 365 days, in proportion to the seconds passed, rounded up to a whole unit: `debtOf(a) = d + d * s / 3650 days` (rounded up), where `d` is the debt of `a` right after the last `borrow` by `a` or `repay` for `a`, and `s` is the number of seconds since then. Nothing else restarts this count.
- **R6** `repay(borrower, amount)` moves exactly `amount` coins from the caller to the pool and lowers `debtOf(borrower)` by exactly `amount`. Anybody may pay for anybody, at any time, also while the debt is above the limit of R4. After a payment of the whole `debtOf(borrower)` the debt is 0 and stays 0.
- **R7** `collect(amount)` moves exactly `amount` coins from the pool to the lender. It MUST revert for every caller except the lender.
- **R8** `borrow` and `collect` MUST revert if the pool holds fewer than `amount` coins.
- **R9** A call changes the numbers of one person at most: `deposit`, `withdraw` and `borrow` those of the caller, `repay` the debt of the named borrower, `collect` nobody's.
- **R10** Every call that breaks none of these rules succeeds, except where the list below leaves it open.

## Left open (implementations differ; a suite must not depend on these)

- The revert data: a string, a custom error, or no data at all.
- Events: which ones the pool emits, if any.
- Calls with an `amount` of 0: they may revert or succeed, and may or may not restart the count of R5.
- A `repay` of more than the whole debt, also when nothing is owed: it may revert, or take only as many coins as are owed.
- Gold or coins that reach the pool in another way than through its functions.
- What happens if the clock runs backwards or jumps more than 1,000 years ahead: a suite must not do either.
- Storage layout, gas use, code shape and additional functions.
