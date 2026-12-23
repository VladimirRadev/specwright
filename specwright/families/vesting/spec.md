# Specification: pay that is released over time

An employer puts `TOTAL` coins aside for one worker. The worker earns them second by second over one year, but can
take nothing before the first 90 days are over. The employer can stop the plan before the year is over: what has been
earned by then stays with the worker, the rest goes back.

The harness creates the token `coin` and the plan, exposed as `t` (type `IPlan`), at the time `START`. The test contract
creates the plan, so it is the **employer**; ALICE is the **worker**. The plan holds all `TOTAL` coins at the start.
`WAIT` is 90 days and `YEAR` is 365 days, both in seconds. The token refuses (reverts) a transfer of more than the
sender has.

## Required behaviour

- **R1** As long as the plan was not stopped (then R7 holds), `earned()` is 0 while fewer than `WAIT` seconds have passed since `START`. From `START + WAIT` on, that second included, it is `TOTAL * s / YEAR`, rounded down, where `s` is the number of seconds since `START`: the waiting time counts too. From `START + YEAR` on it is `TOTAL`.
- **R2** `paid()` is the sum of all coins that `claim` has moved to the worker so far. A payment does not change `earned()`.
- **R3** `claim(amount)`, called by the worker, moves exactly `amount` coins from the plan to the worker. This is possible at any time, also after the plan was stopped.
- **R4** `claim` MUST revert if `amount` exceeds `earned() - paid()`; a claim of exactly that much succeeds.
- **R5** `claim` MUST revert for every caller except the worker.
- **R6** `stop()`, called by the employer before `START + YEAR`, moves exactly `TOTAL - earned()` coins from the plan to the employer. What is earned and not yet claimed stays in the plan for the worker.
- **R7** After a stop `earned()` keeps the value it had at that moment for ever.
- **R8** `stop` MUST revert for every caller except the employer, and it MUST revert if the plan was stopped before.
- **R9** Every call that breaks none of these rules succeeds, except where the list below leaves it open.

## Left open (implementations differ; a suite must not depend on these)

- The revert data: a string, a custom error, or no data at all.
- Events: which ones the plan emits, if any.
- A `claim` of 0: it may revert or succeed.
- A first `stop` at `START + YEAR` or later, when nothing is left to give back: it may revert, or succeed without moving coins.
- Coins that reach the plan in another way than at the start.
- What happens if the clock runs backwards or jumps more than 1,000 years ahead: a suite must not do either.
- Storage layout, gas use, code shape and additional functions.
