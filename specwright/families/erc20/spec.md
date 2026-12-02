# Specification: ERC-20 token core

The contract under test is deployed by the test contract with no constructor arguments. The deployer
receives the whole supply of `1_000_000e18` tokens. The harness exposes the contract as `t` (type `IERC20`)
and declares the `Transfer` and `Approval` events for `vm.expectEmit`.

## Required behaviour

- **R1** `totalSupply()` returns `1_000_000e18` and never changes: no call creates or destroys tokens.
- **R2** `transfer(to, amount)` moves exactly `amount` from the caller's balance to the balance of `to` and returns `true`.
- **R3** `transfer` MUST revert if `amount` exceeds the caller's balance; sending the whole balance succeeds.
- **R4** A transfer to the sender itself leaves the sender's balance unchanged.
- **R5** Every successful `transfer` and `transferFrom` MUST emit `Transfer(from, to, amount)`.
- **R6** `approve(spender, amount)` sets the allowance to exactly `amount` (it overwrites, it does not add), returns `true` and MUST emit `Approval(owner, spender, amount)`.
- **R7** `transferFrom(from, to, amount)` called by a spender moves `amount` from `from` to `to` and returns `true`; it MUST revert if `amount` exceeds the allowance of `from` for the caller, or exceeds the balance of `from`.
- **R8** `transferFrom` decreases the allowance by exactly `amount` whenever the allowance is below `type(uint256).max`.
- **R9** Transfers of 0 MUST be treated as normal transfers: they succeed and emit `Transfer`.

## Left open (implementations differ; a suite must not depend on these)

- The revert data: a string, a custom error, or no data at all.
- What happens to an allowance equal to `type(uint256).max` after `transferFrom` (it may stay or decrease).
- Whether `transferFrom` also emits `Approval`.
- Whether transfers to `address(0)` revert.
- Whether the constructor emits a `Transfer` event.
- Storage layout, gas use and code shape.
