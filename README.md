# Specwright

A Bittensor subnet where miners write **executable specifications**: Foundry test suites for Solidity
contracts. A suite earns only if it

1. **passes on every correct implementation** of the specification, including hidden ones that differ in
   details the specification leaves open (revert data, max-allowance handling, extra events, code shape), and
2. **fails on more hidden buggy implementations (mutants) than the public suites do.**

Scoring is plain code execution (forge), never an LLM judge. Built for the 2026 Bittensor Global Hackathon,
Track 1 (Build a Subnet).

**Demo video (2:18):** https://youtu.be/AZyTythr4Qw (the mechanism, the local-chain run, the static check,
the sandbox, commit-reveal and the timelock, the testnet plan; real terminal output only).

## How a round works

Three long-running neurons (`specwright/neurons.py`, started by `scripts/neuron.py`) sign only with their own
hotkeys; no dev key and no sudo.

1. **Owner.** Builds a challenge pack (`specwright/packs.py`): the specification, one *shown* implementation
   (buggy with probability 0.3, so miners cannot treat it as the truth) and a hidden set of 3 correct references
   plus up to 18 mutants. A mutant is kept only if the owner's **private answer suite** kills it. That suite is
   not in this repository; only its SHA-256 is (`specwright/families/erc20/private_answer.sha256`), and the
   pack builder refuses a file with another hash. The hidden set is sealed with the drand timelock to the round
   at the deadline block's expected time plus 60 seconds. The owner publishes `round<N>-challenge.json` and
   `round<N>-hidden.tle` at its base URL and commits on chain
   `swp1:<round>:<deadline block>:<reveal end block>:<sha256 challenge>:<sha256 sealed set>:<base URL>`.
2. **Miners.** Write a suite from the public challenge and commit, before the deadline block,
   `sw1:<round>:<sha256(hotkey | round | salt | suite)>:<reveal URL>`. After the deadline they publish the
   reveal document `{"version": 1, "round", "hotkey", "salt", "suite"}` at that URL (a GitHub gist on testnet,
   a `file://` directory in the local run). Binding the hotkey and round into the hash means a copied
   commitment never verifies for another hotkey or a later round.
3. **Validator.** After the reveal end block it
   - takes the round's deadline from the first owner commitment it saw for that round (later edits are ignored);
   - checks both owner files against the hashes in that commitment;
   - **rejects the whole round** if the sealed set's drand round is earlier than the round at the deadline
     block's real timestamp (it could have been opened before the deadline);
   - opens the hidden set and checks that it matches the public challenge;
   - reads every hotkey's commitment **as of the deadline block**; a commitment for the round made after it
     is reported as late and scores 0;
   - fetches each reveal (https from `raw.githubusercontent.com` or `gist.githubusercontent.com` only, no
     redirects, at most 256 KB; `file://` only inside an explicit root for local runs) and checks it against
     the commitment;
   - evaluates and scores (below), updates moving averages, sets weights, and saves its state to a JSON file.
     Hotkeys that are no longer registered are dropped from the state, so a re-registered UID starts fresh.
     Weights are re-set every 120 blocks even without a new round.

## Evaluator (`specwright/evaluator.py`)

**Static check on solc's typed syntax tree** (`forge build` with `ast = true`), not on regexes:

- file level: only the `solidity` pragma, exactly one import (`"./Base.sol"`) and exactly one
  `contract Suite is Base`;
- an allow-list of node types: anything else is rejected, including inline assembly, call options such as
  `{gas: ...}` and `{value: ...}`, `try`/`catch`, modifiers and function types;
- the cheat-code contract is reachable only as `vm.<allowed>(...)` on the harness's own `vm`
  (`prank`, `startPrank`, `stopPrank`, `expectRevert`, `expectEmit`, `assume`, `warp`, `roll`, `label`); any other
  use of the `Vm` type, including `Vm(address(...))` built from the cheat-code hash, `address(vm)` or passing
  `vm` on, is rejected;
- conversions to any contract type, contract creation, `this` other than `address(this)`, `gasleft()`,
  `tx`, `selfdestruct`, and the address members `code`, `codehash`, `call`, `delegatecall`, `staticcall`, `send`,
  `transfer` are rejected. Because the check reads the syntax tree, comments, strings and spaces (`a . code`)
  cannot hide anything;
- inline Foundry configuration (`forge-config` anywhere in the file) is rejected;
- at most 64 KB and 200 tests.

**Sandbox.** Each forge run is `unshare --user --map-root-user --net` (no network; the evaluator refuses to run
if `unshare` or `prlimit` is missing) plus `prlimit` (120 s CPU, 8 GB address space, 256 MB files, 1024 open
files, no core dumps). Forge gets only `PATH`, a workspace `HOME` and `SW_VARIANT`, never the validator's
environment. The generated `foundry.toml` sets `offline = true`, `ffi = false`, `gas_limit = 30000000` per test
and `memory_limit = 32 MB`; tests run with `--threads 1`. Limits: 120 s build, 30 s per variant, 240 s total per
suite. Correct references run first and the run stops at the first false alarm; a timeout counts as a failure.

## Scoring (`specwright/scoring.py`, `specwright/validator.py`)

- A suite that fails on **any** correct reference scores 0 for the round (false alarm).
- Each mutant is worth one point, **split equally among the valid suites that kill it**; the sum is divided by
  the number of mutants.
- Two **public suites** take part in every round as if committed before everyone: the public template miner's
  output and the public answer suite (`specwright/families/erc20/public_answer.t.sol`, correct but deliberately
  weaker than the private one).
- Suites with **identical pass/fail results are one entry**; the earliest commitment keeps the credit and the
  others score 0 ("same results as ..."). This is what stops an operator from padding copies of one suite
  across many hotkeys: without it, every copy would take an extra share of each mutant's point.
- A suite that matches a public suite or a suite another hotkey had evaluated in an earlier round (statement
  Jaccard similarity of at least 0.9), or contains at least 90% of such a miner's suite, is a replay and
  scores 0. Only evaluated suites are remembered for this. Building on a public suite is allowed.
- Moving average per miner: `E <- 0.9 E + 0.1 score`. Weights: `w ~ max(0, E - E_public)^2`, where `E_public`
  is the moving average of the better public suite. If nobody beats it, all weight goes to the owner hotkey,
  whose miner emission the chain burns.

| Attack | Outcome | Test |
|---|---|---|
| Version pinning (assert the shown code's revert data, max-allowance behaviour) | false alarm on a hidden correct reference → 0 | `test_version_pinning_is_a_false_alarm` |
| Always-fail suite | false alarm → 0 | `test_always_fail_is_a_false_alarm_and_empty_kills_nothing` |
| Empty / always-pass suite | valid, kills nothing → 0 | same |
| Fingerprinting the implementation (`.code`, `gasleft`, assembly, cheat codes, the `Vm` type, gas options) | rejected statically | `test_fingerprinting_is_rejected_statically`, `tests/test_static_check.py` |
| Submitting the public answer suite | replay of a public suite → 0 | `test_public_answer_suite_copier_earns_nothing` |
| Padding the public template so its text differs | same results as the public suite → 0 | `test_padded_copy_of_the_public_template_has_the_public_results` |
| Padded copies of one suite on several hotkeys (Sybil) | same results → only the earliest commitment scores | `test_operator_with_padded_copies_gets_no_share`, `test_sybil_copy_with_the_same_results_gets_nothing` |
| Copying a revealed suite | its commitment is after the deadline → 0 | `test_copying_after_the_deadline_is_a_late_commitment`, `tests/test_neurons.py` |
| Copying another hotkey's commitment, or revealing something else | hash binds hotkey, round and salt → 0 | `test_reveal_must_match_hotkey_round_and_salt` |
| Replaying (or padding) another miner's suite from an earlier round | replay → 0 | `test_padded_replay_of_an_earlier_suite_is_excluded` |
| Owner seals the hidden set to open before the deadline | validators reject the round | `test_hidden_set_that_opens_before_the_deadline_rejects_the_round` |
| Owner moves the deadline after seeing commitments | validators keep the first deadline they saw | `test_validator_keeps_the_first_deadline_it_saw` |

## Miners

`specwright/miners.py`. A strategy is any object with `write_suite(challenge) -> str`.

- `TemplateMiner`: fixed test templates selected by rules matched against the specification's requirement
  lines. `TemplateMiner()` is the public template (a public suite, so it earns nothing);
  `TemplateMiner(extended=True)` adds three rules and is the demo miner `scripts/neuron.py miner` runs.
- `PinnedMiner`, `AlwaysFailMiner`, `EmptyMiner`, `FingerprintMiner`, `cosmetic_copy`, `padded_copy`: attackers
  used by the tests and the local run.
- **LLM miner (not included):** implement `write_suite` by sending `challenge.spec`, `challenge.base` and
  `challenge.shown` to any OpenAI-compatible endpoint and returning the suite text. Nothing else changes.

## Run

Python 3.12 with `bittensor==11.3.7` and `pytest==8.4.2`; Foundry 1.10.0 with solc 0.8.28; `unshare` and
`prlimit` (util-linux).

```bash
python -m pytest -q                 # unit, static-check, sandbox, incentive and neuron tests with real forge runs
scripts/localnet.sh up              # local subtensor chain, fast blocks
python scripts/e2e_local.py 3       # subnet setup + 3 rounds with the real neurons; output in runs/<stamp>/
scripts/localnet.sh down            # stops the chain and deletes its state (~35 MB per minute)
```

Evidence of the local run after the review fixes: `evidence/local-e2e-2026-12-03-fixed/` (log, per-round
reports keyed by hotkey, `names.json` mapping hotkeys to roles, final metagraph). `evidence/local-e2e-2026-12-03/`
is the earlier run, before the fixes.

If your shell exports a foreign `PYTHONPATH` (ROS does), run Python with `env -u PYTHONPATH`. The owner needs
its private answer suite at `~/.config/hackathons/bittensor/erc20_private_answer.t.sol` (or `SW_PRIVATE_ANSWER`);
without it the local run certifies with the test stand-in `tests/certifier_for_tests.t.sol`.

**Testnet.** One process per neuron (see the docstring of `scripts/neuron.py`):

```bash
python scripts/neuron.py owner     --netuid N --wallet W --hotkey owner     --publish gist:<user>/<gist id>
python scripts/neuron.py validator --netuid N --wallet W --hotkey validator --state validator.json --reports reports/
python scripts/neuron.py miner     --netuid N --wallet W --hotkey miner1    --publish gist:<user>/<gist id> --state miner1.json
```

A round is 150 blocks to the deadline plus 50 blocks of reveal window (40 minutes at 12-second blocks). The
operator machine starts the neurons from a cron `@reboot` script, so they come back after a restart.

### Local chain

`scripts/localnet.sh` uses Docker and `ghcr.io/raofoundation/subtensor-localnet:devnet` when available.
Without Docker it runs the same image's binaries extracted to `$SUBTENSOR_LOCALNET_DIR`
(`rootfs/target/fast-runtime/release/node-subtensor` is a wrapper that starts the real binary through the
image's own Ubuntu 24.04 loader and libraries, because the binary needs glibc 2.39).

On fast blocks (0.25 s) the MEV-shielded `burned_register` is signed for only 8 blocks (2 s) and often expires,
and the owner's admin window is closed because the freeze window equals the tempo. The local run's **setup**
therefore uses the dev sudo key Alice to open the window and enable cheap proof-of-work registration; the
neurons themselves never use it. Testnet uses 12-second blocks and normal registration.

Under CPU load the fast-block chain runs slower than 0.25 s per block, so the local run seals hidden sets with a
40-second margin (the validator rejected a round sealed with 10 seconds, as designed). On fast blocks the SDK's
timelocked weight commit is also sometimes refused ("reveal round is older than the most recently stored DRAND
round"); the validator keeps the scored round and retries the weight call on the next poll.

## Notes and limits

- One contract family so far (ERC-20 core, `specwright/families/erc20`), with 192 correct variants and
  17 bug patterns plus generic syntactic mutants.
- The owner is trusted not to leak the hidden set or the private answer suite before a deadline. The timelock,
  the on-chain hashes and the first-seen deadline stop the owner from changing a round after the fact, not from
  telling a friend.
- The sandbox is a user and network namespace with resource limits, not a container; it does not hide the
  file system. What keeps a suite from reading files or the environment is the static check (no cheat codes
  outside the allow-list, `ffi = false`). Production validators should also run the evaluator in a container
  without network.
- Gas: `gasleft()` and gas call options are rejected, but a test that runs out of its 30M gas still fails, so a
  suite could in principle react to large gas differences between implementations. Such a suite risks false
  alarms on the hidden references, which differ in code shape.
