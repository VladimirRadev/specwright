<img src="docs/logo.png" width="96" align="right" alt="Specwright logo">

# Specwright

**One line. Eight million dollars. Two audits missed it.**

In September 2020 the lending service bZx read one balance one step too early. Whoever sent tokens to themselves got them
twice, and an attacker took about 8 million dollars. Two audit firms had read the code. (bZx got the money back within two
days. [Sources](#the-bzx-mistake).)

Specwright is a Bittensor subnet built to pay for the tests that catch such mistakes.

**[Can you catch it? Play a round](https://vladimirradev.github.io/specwright/play/)**: 22 versions of one small token, 19 broken,
3 correct. Tick what must be true, press Run. Nothing to install.
**[The live subnet](https://vladimirradev.github.io/specwright/)**: one fair miner, four cheaters, judged again by GitHub from the public chain.

Miners write **executable specifications**: Foundry test suites for Solidity contracts. A suite earns only if it

1. **passes on every correct implementation** of the specification, including hidden ones that differ in
   details the specification leaves open (revert data, max-allowance handling, extra events, code shape), and
2. **fails on more hidden buggy implementations (mutants) than the public suites do.**

Scoring is plain code execution (forge), never an LLM judge. Built for the 2026 Bittensor Global Hackathon,
Track 1 (Build a Subnet).

### For the judges

| Criterion | Where to look first |
|---|---|
| Incentive mechanism | [Play a round](https://vladimirradev.github.io/specwright/play/): one false alarm makes an answer worth zero. Then [Scoring](#scoring-specwrightscoringpy-specwrightvalidatorpy) and the table of attacks below it |
| Technical execution | [The live page](https://vladimirradev.github.io/specwright/), built from the chain by GitHub, and [one command](#check-it-yourself) that judges every round again without a key |
| Market | [The bZx mistake](#the-bzx-mistake); buyers in the [pitch deck](docs/specwright-pitch-deck.pdf) |
| Why Bittensor | Thinking of every test that matters is hard; checking one version takes about 0.2 seconds, and anybody can run the check again |
| Scalability | [Kinds of contracts](#kinds-of-contracts): a token, a lending pool, pay over time, an auction; a new kind is one folder. The subnet takes them in turn since round 229 |
| Go-to-market | [Pitch deck](docs/specwright-pitch-deck.pdf). No customer has paid yet |

**Live on Bittensor testnet as NetUID 698** (registered 9 Dec 2026). An owner, two validators, an honest
miner and four attack miners run on one computer of ours; when it stops, the subnet pauses ([pauses](#pauses)). In every
scored round in which the miners took part the honest one is the only one with a score, and each attacker scores 0 for the
reason the mechanism predicts. See [Live testnet](#live-testnet-netuid-698), or
[check every round yourself](#check-it-yourself) with one command and no key.

**Pitch deck (10 slides, PDF):** [docs/specwright-pitch-deck.pdf](docs/specwright-pitch-deck.pdf): the mistake, the game, how a
round works, attacks, how to check us, why Bittensor, the plan for customers, what is missing.

**Video (3:04):** https://youtu.be/oxgfKafHEU4 (the mistake, one round played on the real page, who is paid, four cheaters with zero
points, how to check us, what is missing). For the technical side: https://youtu.be/t-NgT4EAwK4 (3:51, the live testnet
subnet, the validator reports, weights and incentive on chain; real terminal output only, from the time of token rounds
only), and the first cut https://youtu.be/AZyTythr4Qw (2:18, local chain, static check, sandbox, timelock).

## Live testnet (NetUID 698)

Subnet 698 on the Bittensor testnet (`--network test`) was registered on 9 Dec 2026 at block 8,625,335 by the
coldkey `5CV9NdPToLdp4p6CwntyKH9xBmvWWPFJikC2YFmh3qWw8PYE`; its on-chain identity is "Specwright"
(`btcli query subnet-identity --netuid 698 --network test`). The registration is extrinsic 8625335-7 in
[block 8,625,335](https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai%3A443#/explorer/query/8625335)
(Polkadot.js Apps on the public testnet endpoint; the testnet Taostats site needs a staff login).

**What runs.** One process per neuron, started by `scripts/testnet.sh` (below). A round lasts one tempo: 300 blocks
until the deadline plus 60 blocks for reveals (72 minutes).

| UID | Hotkey | Role | What it does | Expected result |
|---|---|---|---|---|
| 0 | `5F3xFP74…8phc` | owner | publishes a challenge pack every round; also runs the validator code (see note) | - |
| 1 | `5CdBuBPA…FQu4K` | validator | verifies, scores and sets weights | - |
| 2 | `5Cm2SqEZ…cQhaW` | miner1 | honest template miner (`--strategy template`) | beats the public suites, gets the weight |
| 3 | `5DLB2hhJ…ReJJ3e` | pinned | asserts the shown implementation's revert data | false alarm on a hidden correct reference: 0 |
| 4 | `5ECL3C6m…X1vuqM` | copier | submits the public answer suite | replay of a public suite: 0 |
| 5 | `5H6gMhZD…dvi1` | sybil | the honest miner's suite, padded, on a second hotkey | same results / replay: 0 |
| 6 | `5C55xwHP…AjN9Xp` | fingerprint | reads the implementation's code size | rejected by the static check: 0 |

**Results on chain** (validator reports, `evidence/testnet-698/round<N>.json`; hotkeys mapped to roles in
`names.json`). A score is the miner's share of the round's mutants, split among the valid suites that catch each one:

| Participant | Round 1 | Round 2 | Round 3 | Reason (round 3) |
|---|---|---|---|---|
| miner1 | 0.380 | 0.386 | 0.377 | valid, catches 19/19 mutants |
| public answer suite | 0.324 | 0.333 | 0.325 | valid, catches 18/19 mutants |
| public template | 0.296 | 0.281 | 0.298 | valid, catches 17/19 mutants |
| pinned | 0.000 | 0.000 | 0.000 | false alarm on a correct reference |
| copier | 0.000 | 0.000 | 0.000 | replay of the public answer suite |
| sybil | 0.000 | 0.000 | 0.000 | round 1: same results as miner1; later rounds: replay of miner1's round-1 suite |
| fingerprint | 0.000 | 0.000 | 0.000 | static check: forbidden address member `code` |

After round 3 the validator's moving averages are miner1 0.380, the best public suite 0.325, every attacker 0.000,
so its weights give miner1 100% (`btcli query weights --netuid 698 --network test` printed `{"1": {"2": 1.0}}`
on 10 Dec).

**All rounds.** The validator's own reports, written when each round was scored, are in `evidence/testnet-698/`; those of
the owner hotkey's validator are in `evidence/testnet-698/ownerval/` and fill the rounds that the first one missed.

<!-- results: scripts/readme_numbers.py writes this block -->

**Rounds 1-231: 222 scored**, 2 rejected by the timelock rule (32-33), 7 without a report (4-6, 13, 20, 28-29).

| Participant | Role | Rounds judged | Rounds with a score above 0 | Average score | All hidden mutants caught |
|---|---|---|---|---|---|
| miner1 | honest | 216 | 216 | 0.382 | 213 of 216 |
| public answer suite | baseline, public | 222 | 222 | 0.328 | 0 of 222 |
| public template | baseline, public | 222 | 222 | 0.298 | 0 of 222 |
| pinned | attacker | 216 | 0 | 0.000 | - |
| copier | attacker | 215 | 0 | 0.000 | - |
| sybil | attacker | 216 | 0 | 0.000 | - |
| fingerprint | attacker | 216 | 0 | 0.000 | - |

In 6 scored rounds (31, 57, 75, 81, 123, 126) no miner revealed a suite; the neurons stopped before the reveal, and a pause follows each of these rounds. They are left out of the table for the miners.

<!-- end of results -->

Why rounds are missing or rejected: a validator bug dropped a round when the owner posted the next one before the
validator's first poll after the reveal window (fixed on 11 Dec; regression tests in `tests/test_neurons.py`), and round 20
also started 513 blocks after the end of round 19, after a restart. In rounds 32-33 slow testnet blocks let the hidden set open before the
deadline block, so the validators refused both (fixed on 11 Dec by a larger timelock margin). In round 68 the two
validators disagree on how many mutants two suites catch and on whether one attacker revealed: most likely forge runs
and one download ran out of time on a busy host. When a suite's 240 seconds are used up, the mutants it was not yet run
on count as not caught (since 23 Dec the reports mark such a result with `timed_out`). No attacker scored in either.

A replay of all 200 rounds from public data alone ([how](#check-it-yourself), 23 Dec) gives the same score and the same
reason as the validator's report in 1,319 of 1,323 entries; the other four are all in round 68. A second replay on
[GitHub's Linux machine](https://github.com/VladimirRadev/specwright/actions/runs/51235514430) printed the same table for all
200 rounds. Both also score the seven rounds without a report: miner1 is valid there and every attacker scores 0.

**Incentive on chain** (11 Dec 2026, block 8,636,290): both weight rows give miner1 100%
(`btcli query weights --netuid 698 --network test --json` printed `{"0":{"2":1.0},"1":{"2":1.0}}`), and the
metagraph shows miner1 (UID 2) with consensus 1.0 and **incentive 1.0**; the four attacker hotkeys have incentive 0
(`evidence/testnet-698/metagraph.txt`, read again at block 8,720,741). Miner1's incentive first turned non-zero at block
8,627,157 on 10 Dec. All seven hotkeys belong to one coldkey, the subnet owner's, and the chain burns the incentive of the
owner's own hotkeys: the 1.0 shows whom Yuma consensus pays, but miner1's balance stays 0.

### Pauses

The rounds are only as steady as the computer they run on. The chain's own record of rounds 1-200 shows 8 pauses of
more than 30 minutes, 22,781 of 95,262 blocks (24%, about 76 of 318 hours); the longest are 9,447 blocks from
12 December and 7,220 blocks from 18 December. The last one, on 22 December, was not a fault of the neurons: a command
for another project on the same computer (`pkill -f <name> -n`, which on macOS reads `-n` as a second pattern and so
matched `--network` and `--netuid`) stopped all eight processes at once. A guard now starts a stopped neuron again within
ten minutes.

**What a pause costs.** A miner that misses a round gets 0 for it. In six of the pauses this pulled miner1's moving average
below that of the better public suite (after round 31: 0.3413 against 0.3419), and then the rule gives all weight to the owner
hotkey, whose share the chain burns. At the end of 176 of the 200 rounds miner1 held 100% of the miners' incentive, at the end
of 20 the owner hotkey did, at the end of the first 4 nobody, and never an attacker.

### Check it yourself

```bash
pip install bittensor==11.3.7
python scripts/check_rounds.py --last 5    # round 1 and the newest five; without --last: every round
```

No key, wallet or account. The command walks the owner's commitments back through the public chain's history, downloads
the challenge, the hidden set and every revealed suite, checks them against the hashes on chain, runs the validator's code
again and prints one line per round: every score, and who held the miners' incentive on chain when the round closed. All 200
rounds took 37 minutes on an M4 Max. It needs Linux or macOS, Foundry 1.10.0 (`foundryup --install v1.10.0`) and solc 0.8.28
(`forge build --use 0.8.28` in any Foundry project downloads it, or set `SW_SOLC`). Ubuntu 24.04 blocks the sandbox's user
namespaces by default: `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0` allows them until the next restart.

`.github/workflows/live.yml` runs the same command on GitHub's machines and builds a page from it (`scripts/build_page.py`).
`--compare <page>` checks a page against the chain, and the workflow does so for round 1 and the two newest rounds of every
page it builds.
`--out DIR` also writes `state.json`, which is a validator's state file: a new validator should start from it
(see [Notes and limits](#notes-and-limits)).

The raw chain data with btcli:

```bash
btcli query commitments --netuid 698 --network test --json   # owner pack commitments (swp1:...) and miner commitments (sw1:...)
btcli query neurons     --netuid 698 --network test --json   # stake, weights age, incentive, dividends
btcli query weights     --netuid 698 --network test --json   # revealed weight rows {validator uid: {miner uid: fraction}}
btcli query timelocked-weight-commits --netuid 698 --network test --json   # weights waiting for their drand reveal
```

The owner's files for round N are at
`https://gist.githubusercontent.com/VladimirRadev/c74471beb0a86d8bce81c42ccda5d9e7/raw/round<N>-challenge.json`
and `.../round<N>-hidden.tle`; their SHA-256 hashes are in the owner's commitment. Miner reveals are in one public
gist per miner: [miner1](https://gist.github.com/VladimirRadev/f0a1b590500aa21fdbcd6675310ecdf2),
[pinned](https://gist.github.com/VladimirRadev/4613c0ee37bab316efdc1c2ac26e5ab3),
[copier](https://gist.github.com/VladimirRadev/6024150a00a0d0d9f87ecc19f0f19e14),
[sybil](https://gist.github.com/VladimirRadev/4e93bc3bea7ad3c19c6b22616d9d4847),
[fingerprint](https://gist.github.com/VladimirRadev/dfd85a8e66f1098156ba6f50445b13b0).

**Note on stake weight.** On a new subnet the owner hotkey receives the owner cut and ends up with most of the
subnet's stake weight (92% at block 8,626,430, against 8% for the staked validator). Yuma consensus is
stake-weighted with kappa 0.5, so while the owner hotkey set no weights, every miner's consensus weight was 0 and no
miner received incentive, although the validator's weights already pointed to miner1. Two fixes are in place: the
owner hotkey delegates 100% of its stake weight to the validator hotkey as a childkey (`btcli tx set-children`,
active after the chain's 7,200-block cooldown; the chain's `ChildKeys` storage shows it in force at block
8,638,583), and the owner hotkey also runs the same deterministic validator code, so both weight rows follow the
same scores.

**Operating it.** `scripts/testnet.sh start | stop | restart | status | snapshot`. Each neuron is a detached process
(`nohup`, on Linux with `setsid`) that logs to `~/.cache/specwright-testnet/logs/`; `status` prints the processes and the metagraph;
`snapshot` copies both validators' round reports into `evidence/testnet-698/`. A user crontab line
(`scripts/testnet.sh cron` prints it) starts the neurons again after the machine restarts. Registration on subnet 698
burns the chain's floating cost (τ0.0005 at the floor, half-life 360 blocks).

## The bZx mistake

`story/OneLine.sol` is our own small copy of the mistake, not bZx's code. The receiver's balance is read before the sender's
is written; if both are the same person, the last line puts back the old balance plus the payment.

```bash
python scripts/one_line.py    # needs Foundry and solc as in "Check it yourself", no network
```

It takes the answer that miner1 committed for round 1 (9 December 2026, block 8,625,429), checks it against the fingerprint
copied from that block and runs it with the validator's evaluator. With the line in its right place all 12 tests pass. With the line
one step too early two of them fail: `test_self_transfer_keeps_balance` and `test_self_transferFrom_keeps_balance`. Time to the
verdict: median 0.20 s of 11 runs on an M4 Max, start of forge included, compiling not. The same kind of mistake
(`self_transfer_mints`) was in every one of the rounds 1 to 202, in 200 of them hidden, in rounds 14 and 40 as the shown example.

Both public suites catch this mistake too, so catching it alone earns nothing. The subnet pays only for what lies above them.

Sources: [bZx's report](https://web.archive.org/web/20200916064715/https://bzx.network/blog/incident) of 15 September 2020 (the
amounts, which were worth [about 8.1 million dollars](https://news.bitcoin.com/defi-platform-bzx-recovers-stolen-8-1-million-from-hacker/), and "all funds are recovered"); the
[repair](https://github.com/OokiTrade/contractsV2/commit/862d44ae5782263f6d99e32bfc270d58e7c2dd56), which moves the line down; the
audit reports of [1 September](https://web.archive.org/web/20200921015531/https://bzx.network/pdfs/peckshield-audit-report-bZxV2-v1.0rc1.pdf)
and [4 September 2020](https://web.archive.org/web/20201030183854/https://bzx.network/pdfs/bZx_v2_Audit%E2%80%93Report_CertiK.pdf). Each
report names the commit it covers (`e0c7ec0`, `471dce9`), and the line stands in both; neither report mentions it.
A co-founder of 1inch [counted about 1.7 million](https://www.newsbtc.com/news/1inch-exchange-co-founder-disputes-claims-bzx-attackers-stole-8m-in-defi-exploit).

### The game

[`play/`](play) is the page "Can you catch what two audits missed?". Its 22 tokens are the set of round 105: 21 were hidden,
one broken one was the example shown to everybody. `play/round105.json` was opened after the deadline; without that file the
script downloads the sealed set, checks it against the hash in the owner's commitment and opens it again. The eight fair sentences are together exactly miner1's 12 tests;
three more claim something that the shown example does and the specification leaves open. The page calculates nothing: all
2,047 combinations were run through the evaluator before (`play/results.json`).

```bash
python scripts/build_game.py check       # 40 random combinations again; "check 0" runs all of them
python scripts/build_game.py page site/play   # writes site/play/index.html
```

## How Specwright differs from earlier work

The organisers' model project from their previous round is **Proven** (1st place, HackQuest Bittensor Subnet Hackathon
Round 2, April 2026; facts from github.com/TheoJustin/proven, read 10 Dec 2026). It also pays for tests that kill
mutants. The differences:

| | Proven | Specwright |
|---|---|---|
| Work product | browser end-to-end scripts for one fixed web app | Foundry suites for Solidity specifications, a new challenge every round |
| Correctness gate | one clean reference app | several **hidden** correct references that differ where the spec leaves room; failing any one scores 0 |
| Credit | each miner's own kill ratio | each mutant is one point **split** among the suites that kill it; identical results count once |
| Pay rule | a transform of the miner's score | squared margin over two public baseline suites, so copying them earns 0 |
| Copying | AST plagiarism check | hotkey-bound commitments before the deadline, result dedupe, replay check against earlier rounds |
| Sandbox | none (its README lists this as a critical mainnet blocker) | every forge run without network and with resource limits (a user namespace on Linux, `sandbox-exec` on macOS), after a static check on solc's syntax tree |

Two other Track 1 projects in this hackathon also use Foundry: **AuditMesh** pays for exploits and patches of mutated
vulnerable contracts, and **GasForge** pays for cheaper bytecode. Specwright pays for specifications: tests that encode
what a contract must do, which is the defensive work before an audit and the one shortcut (snapshot tests) its scoring
makes worthless.

## How a round works

Three long-running neurons (`specwright/neurons.py`, started by `scripts/neuron.py`) sign only with their own
hotkeys; no dev key and no sudo.

1. **Owner.** Takes the next [kind of contract](#kinds-of-contracts) and builds a challenge pack
   (`specwright/packs.py`): the kind's specification, one *shown* implementation (buggy with probability 0.3, so
   miners cannot treat it as the truth) and a hidden set of 3 correct references plus up to 18 mutants. The shown
   one and the references are picked so that they never all agree on a point the specification leaves open. A mutant is
   kept only if the owner's **private answer suite** kills it. That suite is not in this repository; only its
   SHA-256 is (`specwright/families/<kind>/private_answer.sha256`), and the pack builder refuses a file with
   another hash. The hidden set is sealed with the drand timelock to the round
   at the deadline block's expected time plus 300 seconds. The owner publishes `round<N>-challenge.json` and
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

## Kinds of contracts

The kind is a property of the round. One folder in `specwright/families/` holds everything that belongs to a kind: the
specification and the harness that miners get, the maker of correct and broken versions, the public answers and the
SHA-256 of the private one. The evaluator, the scoring, the neurons and the public check are the same code for all kinds.

| Kind | In plain words | What can go wrong | Of 17 bug patterns the public answer / miner1 / the private answer catches |
|---|---|---|---|
| `erc20` | A token: who has how much, and who may send it | Tokens appear twice, or somebody sends yours | 16 / 17 / 17 |
| `lending` | Leave gold as security, borrow coins for up to half of it, pay back with 10% interest a year | The security leaves although a debt is open; interest is lost or charged twice | 9 / 15 / 17 |
| `vesting` | Pay that is earned second by second over a year; the employer can stop it | Pay comes too early, twice, or is lost when the plan is stopped | 10 / 15 / 17 |
| `auction` | The highest bid gets the item, everybody else gets their coins back | A lost bid is not given back, or the seller is never paid | 10 / 15 / 17 |

Each kind has 192 correct versions. They differ in what its specification leaves open and in the way they are written, and
the two public suites, miner1's suite and the private answer pass on all of them. Miner1 misses two bug patterns in each of
the three newer kinds, so there is something left to earn for a better miner.

The main risk of a new kind is a rule that says less than our tests demand: it would punish honest miners. So a second reader, a
separate AI agent, was asked to write three programs and one suite per kind from the specification alone, before reading our
versions. All our suites accept its nine programs ([`tests/second_reader/`](tests/second_reader)); its suites pass on all 192
correct versions and catch at least 16 of the 17 bug patterns.

**State on 24 December 2026.** Subnet 698 takes the four kinds in turn since round 229. The first live round of each new kind:

| Round | Kind | miner1 | Public answer suite | Public template | Four cheaters |
|---|---|---|---|---|---|
| 229 | `lending` | 16 of 18 | 10 of 18 | 6 of 18 | 0 points |
| 230 | `vesting` | 16 of 18 | 11 of 18 | 7 of 18 | 0 points |
| 231 | `auction` | 17 of 19 | 12 of 19 | 7 of 19 | 0 points |

Both validators gave every entry the same score. All miners in these rounds are ours. Before the switch the kinds ran in local rounds, with the pack
builder, the miners' strategies and the validator's scoring in one process and one memory for all kinds, without a chain:
48 rounds, 12 of each kind. Miner1 was valid and better than both public suites in all 48, and the four cheaters got 0 points in
192 tries ([record](evidence/local-kinds-2026-12-24)).

```bash
python scripts/try_kind.py versions lending                             # all correct versions and all bugs, needs the owner's private answers
python scripts/try_kind.py rounds erc20,lending,vesting,auction 48      # the rounds above
```

**Mistakes of the same sort in real programs.** The first is the [bZx mistake](#the-bzx-mistake) for the token. In March 2023
the lending protocol Euler was exploited for about 197 million dollars; Euler
[named the cause](https://www.euler.finance/blog/war-peace-behind-the-scenes-of-eulers-240m-exploit-recovery) "a single missing
line of code": one function let security leave without checking the debt (all of it came back). Our `withdraw_ignores_debt` is
that sort of mistake. An [auction contract](https://sourcify.dev/server/v2/contract/1/0xF42c318dbfBaab0EEE040279C6a2588Fa01a961d?fields=sources)
on Ethereum pays its seller only when a count of refunds has reached a count of bids, and the two count different things:
11,539.5 ether were still locked in it on 23 December 2026. Our `finish_waits_for_refunds` is that sort of mistake. These are
our own small programs, not copies of theirs.

**A new kind** is one folder and one line in `specwright/families/__init__.py`. Once a kind has been used on the subnet, its
specification, harness and public answers must not change, because every validator judges the old rounds with them.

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
files, no core dumps). On macOS, which has neither tool, each run is `/usr/bin/sandbox-exec` with a profile
that denies all network access (DNS, loopback and Unix sockets included) and every file write outside the run's
work folder (plus `/dev/null` and the terminal), and the same limits are set with `setrlimit` by a small Python
wrapper that then execs forge; the evaluator refuses to run without `sandbox-exec`. macOS cannot enforce the
8 GB address-space limit (every process already reserves about 460 GB of address space for the system
libraries), so there memory is bounded only by forge's `memory_limit`, the gas limit and the timeouts.
Forge gets only `PATH`, a workspace `HOME` and `SW_VARIANT`, never the validator's
environment. The generated `foundry.toml` sets `offline = true`, `ffi = false`, `gas_limit = 30000000` per test
and `memory_limit = 32 MB`; tests run with `--threads 1`. After every suite the inputs that forge keeps from failed tests are
deleted, so a verdict does not depend on who was judged before, and forge does not search for the smallest failing input. Limits: 120 s build, 30 s per variant, 240 s total per
suite. Correct references run first and the run stops at the first false alarm; a timeout counts as a failure.

## Scoring (`specwright/scoring.py`, `specwright/validator.py`)

- A suite that fails on **any** correct reference scores 0 for the round (false alarm).
- Each mutant is worth one point, **split equally among the valid suites that kill it**; the sum is divided by
  the number of mutants.
- Two **public suites** of the round's kind take part in every round as if committed before everyone: the public
  template miner's output and the public answer suite (`specwright/families/<kind>/public_answer.t.sol`, correct
  but deliberately weaker than the private one).
- Suites with **identical pass/fail results are one entry**; the earliest commitment keeps the credit and the
  others score 0 ("same results as ..."). This is what stops an operator from padding copies of one suite
  across many hotkeys: without it, every copy would take an extra share of each mutant's point.
- A suite that repeats a public suite, or a suite another hotkey had evaluated in an earlier round, is a replay and scores 0.
  It repeats it if nearly all statements are the same (Jaccard similarity of at least 0.9), or if it contains at least 90%
  of that suite's statements, among them 75% of the statements that stand in no public suite (padding does not help).
  A suite with fewer than 8 statements of its own is too small for the second rule: otherwise one tiny suite of common
  statements would turn every later one into its copy.
- Only evaluated suites are remembered, and of look-alikes in one round only the one committed first. Building on a public
  suite is allowed. A suite its hotkey has published before is compared only with those published up to then: a later
  look-alike cannot take its points.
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
| Publishing a part of the honest suite, or a few common statements, so that the honest one counts as its copy | the honest suite is not compared with later ones, and tiny suites are not compared at all | `test_a_later_look_alike_does_not_turn_an_earlier_suite_into_a_replay`, `test_a_few_common_statements_do_not_make_an_honest_suite_a_copy` |
| Owner seals the hidden set to open before the deadline | validators reject the round | `test_hidden_set_that_opens_before_the_deadline_rejects_the_round` |
| Owner moves the deadline after seeing commitments | validators keep the first deadline they saw | `test_validator_keeps_the_first_deadline_it_saw` |

## Miners

`specwright/miners.py`. A strategy is any object with `write_suite(challenge) -> str`.

- `TemplateMiner`: fixed test templates of the round's kind (`specwright/families/<kind>/rules.py`), selected by rules
  matched against the specification's requirement lines. `TemplateMiner()` is the public template (a public suite, so
  it earns nothing); `TemplateMiner(extended=True)` adds more rules (three for the token) and is the demo miner
  `scripts/neuron.py miner` runs.
- `PinnedMiner`, `AlwaysFailMiner`, `EmptyMiner`, `FingerprintMiner`, `cosmetic_copy`, `padded_copy`: attackers
  used by the tests and the local run.
- **LLM miner (not included):** implement `write_suite` by sending `challenge.spec`, `challenge.base` and
  `challenge.shown` to any OpenAI-compatible endpoint and returning the suite text. Nothing else changes.

## Run

Python 3.12 with `bittensor==11.3.7` and `pytest==8.4.2`; Foundry 1.10.0 with solc 0.8.28; `unshare` and
`prlimit` (util-linux) on Linux, `/usr/bin/sandbox-exec` (part of the system) on macOS.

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
its private answer suites, one file `<kind>_private_answer.t.sol` for each kind it uses, in
`~/.config/hackathons/bittensor/` (or the folder `SW_PRIVATE_ANSWERS`). The local chain run uses token rounds; without
the private answer it certifies with the test stand-in `tests/certifier_for_tests.t.sol`.

**Testnet.** One process per neuron (see the docstring of `scripts/neuron.py`); `scripts/testnet.sh` runs the
live subnet 698 this way:

```bash
python scripts/neuron.py owner     --netuid N --wallet W --hotkey owner     --publish gist:<user>/<gist id> --kinds erc20,lending
python scripts/neuron.py validator --netuid N --wallet W --hotkey validator --state validator.json --reports reports/
python scripts/neuron.py miner     --netuid N --wallet W --hotkey miner1    --publish gist:<user>/<gist id> --state miner1.json
```

The default round is 150 blocks to the deadline plus 50 blocks of reveal window (40 minutes at 12-second
blocks); subnet 698 runs 300 + 60 (one tempo). `--kinds` names the kinds of contracts the rounds take in turn (default: `erc20` only). Miners take `--strategy template|pinned|copier|sybil|fingerprint`.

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

- All miners on subnet 698 are ours, the attackers included. Nobody from outside has attacked it yet. Miner1 is a fixed
  template: it handed in the same suite every time. It shows that the scoring works, not how good miners can get.
- A validator recognises a copied suite by its memory of earlier rounds. One that starts with an empty memory sees
  the honest miner and its copy on a second hotkey as equals and pays whichever committed first; the copy still adds
  nothing to what the pair earns together. Such a validator should start from the `state.json` that
  `scripts/check_rounds.py --out DIR` rebuilds from the chain. The first round of a new kind is such a moment for every
  validator; `scripts/testnet.sh` therefore lets our copy wait for 25 blocks after a round opens.
- Every round on subnet 698 so far was about a token. The three newer [kinds](#kinds-of-contracts) have run in local rounds
  only.
- The bug patterns of every kind are public (`BUGS` in `specwright/families/<kind>/render.py`), so a miner can write a test
  for each of them. That is good practice, but it says little about mistakes nobody has listed yet.
- The owner is trusted not to leak the hidden set or the private answer suite before a deadline. The timelock,
  the on-chain hashes and the first-seen deadline stop the owner from changing a round after the fact, not from
  telling a friend.
- The sandbox is a user and network namespace (on macOS a `sandbox-exec` profile) with resource limits, not a container;
  it does not hide the file system. What keeps a suite from reading files or the environment is the static check (no cheat codes
  outside the allow-list, `ffi = false`). Production validators should also run the evaluator in a container
  without network.
- Gas: `gasleft()` and gas call options are rejected, but a test that runs out of its 30M gas still fails, so a
  suite could in principle react to large gas differences between implementations. Such a suite risks false
  alarms on the hidden references, which differ in code shape.
