# Specwright

A Bittensor subnet where miners write **executable specifications**: Foundry test suites for Solidity
contracts. A suite earns only if it

1. **passes on every correct implementation** of the specification, including hidden ones that differ in
   details the specification leaves open (revert data, max-allowance handling, extra events, code shape), and
2. **fails on as many hidden buggy implementations (mutants) as possible.**

Scoring is plain code execution (forge), never an LLM judge. Built for the 2026 Bittensor Global Hackathon,
Track 1 (Build a Subnet).

## How a round works

1. **Owner** builds a challenge pack (`specwright/packs.py`): the specification, one *shown* implementation
   (buggy with probability 0.3, so miners cannot treat it as the truth), and a hidden set of 3 correct
   references plus about 12 mutants. A mutant is kept only if the owner's answer suite kills it, so every
   scored mutant really violates the specification. The hidden set is sealed with the drand timelock
   (`bt.timelock.encrypt`) until after the deadline; both hashes are committed on chain.
2. **Miners** write a suite from the public challenge and commit `sw1:<round>:<sha256 of suite>` on chain
   (hotkey-signed commitment) before the deadline block, then reveal the file after it.
3. **Validator** reads the commitments, drops late or mismatching ones, checks each suite statically
   (`specwright/evaluator.py`), opens the hidden set, runs every suite against every variant in a
   network-less sandbox, scores (`specwright/scoring.py`) and sets weights (commit-reveal is on by default).

## Scoring

- A suite that fails on **any** correct reference scores 0 for the round (false alarm).
- Each mutant is worth one point, **split equally among the valid suites that kill it**; the sum is divided by
  the number of mutants. A free public baseline (`miners.baseline()`) takes part in the split.
- Within a round, near-identical suites keep only the **earliest commitment**; a suite matching one that
  **another hotkey published in an earlier round** is a replay and scores 0.
- Moving average per miner: `E <- 0.9 E + 0.1 score`. Weights: `w ~ max(0, E - E_baseline)^2`; if nobody beats
  the baseline, all weight goes to the owner hotkey, whose miner emission the chain burns.

| Attack | Outcome | Test |
|---|---|---|
| Version pinning (assert the shown code's revert text, max-allowance behaviour) | false alarm on a hidden correct reference → 0 | `test_version_pinning_is_a_false_alarm` |
| Always-fail suite | false alarm → 0 | `test_always_fail_is_a_false_alarm_and_empty_kills_nothing` |
| Empty / always-pass suite | valid, kills nothing → 0 | same |
| Fingerprinting the implementation (`.code`, `gasleft`, assembly, extra cheat codes) | rejected statically | `test_fingerprinting_is_rejected_statically` |
| Duplicate suite from a second hotkey (Sybil) | earliest commitment keeps it, copy → 0 | `test_duplicate_suite_from_second_hotkey_gets_nothing` |
| Copying a revealed suite | its commitment is after the deadline → 0 | `test_copying_after_the_deadline_is_a_late_commitment` |
| Revealing something other than what was committed | hash mismatch → 0 | `test_reveal_must_match_the_commitment` |
| Replaying another miner's suite from an earlier round | replay → 0 | `test_replay_of_an_earlier_public_suite_is_excluded` |

## Miners

`specwright/miners.py`. A strategy is any object with `write_suite(challenge) -> str`.

- `TemplateMiner` (the honest baseline in this repository): fixed test templates selected by rules matched
  against the specification's requirement lines (R1..R9). No paid API.
- `baseline()`: the same miner restricted to two rules; validators compare everyone against it.
- `PinnedMiner`, `AlwaysFailMiner`, `EmptyMiner`, `FingerprintMiner`, `cosmetic_copy`: attackers used by tests
  and by the local run.
- **LLM miner (not included):** implement `write_suite` by sending `challenge.spec`, `challenge.base` and
  `challenge.shown` to any OpenAI-compatible endpoint and returning the suite text. Nothing else changes.

## Run

Python 3.12 with `bittensor==11.3.7` and `pytest==8.4.2`; Foundry with solc 0.8.28.

```bash
python -m pytest -q                 # scoring unit tests + attack tests against real forge runs (~2 min)
scripts/localnet.sh up              # local subtensor chain, fast blocks
python scripts/e2e_local.py 3       # full lifecycle + 3 rounds; output in runs/<stamp>/
scripts/localnet.sh down            # stops the chain and deletes its state (~35 MB per minute)
```

If your shell exports a foreign `PYTHONPATH` (ROS does), run Python with `env -u PYTHONPATH`.

### Local chain

`scripts/localnet.sh` uses Docker and `ghcr.io/raofoundation/subtensor-localnet:devnet` when available.
Without Docker it runs the same image's binaries extracted to `$SUBTENSOR_LOCALNET_DIR`
(`rootfs/target/fast-runtime/release/node-subtensor` is a wrapper that starts the real binary through the
image's own Ubuntu 24.04 loader and libraries, because the binary needs glibc 2.39).

On fast blocks (0.25 s) the MEV-shielded `burned_register` is signed for only 8 blocks (2 s) and often expires,
and the owner's admin window is closed because the freeze window equals the tempo. The local run therefore
uses the dev sudo key Alice to open the window and enable cheap proof-of-work registration. This applies to
the local chain only; testnet uses 12-second blocks.

## Notes and limits

- One contract family so far (ERC-20 core, `specwright/families/erc20`), with 192 correct variants and
  14 bug patterns plus generic syntactic mutants.
- In production the answer suite and the pack seed stay private to the owner; here they are public.
- The sandbox is a user + network namespace (`unshare`) with offline forge and FFI disabled; production
  validators should run the evaluator in a container without network.
- Suites are revealed as files (`runs/<stamp>/roundN/reveals/`); on testnet the commitment carries the hash and
  the file is fetched from the miner's URL.
