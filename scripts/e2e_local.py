"""End-to-end run on a local subtensor chain (ws://127.0.0.1:9944): subnet lifecycle, then rounds of
pack -> miner commitments -> deadline -> reveals -> timelocked hidden set opens -> scoring -> weights.

Usage: python scripts/e2e_local.py [rounds]. Needs a running localnet (see README). Wallets are throwaway
local-only keys created under runs/<stamp>/wallets; the funding account is the public dev key Alice.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import bittensor as bt
from bittensor.keyfiles import Keypair
from bittensor.wallet import Wallet

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from specwright import chain, scoring  # noqa: E402
from specwright.miners import AlwaysFailMiner, EmptyMiner, FingerprintMiner, PinnedMiner, TemplateMiner, cosmetic_copy  # noqa: E402
from specwright.packs import Pack, build_pack  # noqa: E402
from specwright.validator import Submission, ValidatorState, score_round  # noqa: E402

NET = "local"
BTCLI = str(Path(sys.executable).parent / "btcli")
ALICE_SEED = "0xe5be9a5092b81bca64be81d212e7f2f9eba183bb7a90954f7b76361f6edb5c0a"  # public dev key, localnet only
COMMIT_WINDOW = 160  # blocks (40 s at 0.25 s fast blocks)
MINERS = ["honest", "sybil", "pinned", "always_fail", "empty", "fingerprint", "replayer", "copycat"]

RUN = Path(__file__).resolve().parents[1] / "runs" / time.strftime("%Y%m%d-%H%M%S")
WALLETS = RUN / "wallets"
os.environ["BT_WALLET_PATH"] = str(WALLETS)


def log(msg: str):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(RUN / "run.log", "a") as f:
        f.write(line + "\n")


def btcli(*args: str, tries: int = 1) -> str:
    """Run btcli; retry for MEV-shielded calls, whose 8-block era is only 2 s on fast blocks."""
    for i in range(tries):
        res = subprocess.run([BTCLI, *args, "--network", NET, "-y"], capture_output=True, text=True)
        if res.returncode == 0:
            return res.stdout
        log(f"  btcli {args[1] if len(args) > 1 else args[0]} attempt {i + 1}: {(res.stdout + res.stderr).strip().splitlines()[-1][:120]}")
    raise RuntimeError(f"btcli {' '.join(args)} failed")


def new_wallet(name: str, hotkeys: list[str]) -> None:
    w = Wallet(name=name, hotkey=hotkeys[0], path=str(WALLETS))
    w.create_new_coldkey(use_password=False, suppress=True)
    for hk in hotkeys:
        Wallet(name=name, hotkey=hk, path=str(WALLETS)).create_new_hotkey(suppress=True)


def setup(sub: bt.Subtensor) -> int:
    subprocess.run([BTCLI, "wallet", "regen-coldkey", "-w", "alice", "--no-password", "--seed", ALICE_SEED],
                   capture_output=True, check=True)
    new_wallet("owner", ["default"])
    new_wallet("validator", ["default"])
    new_wallet("miners", MINERS)
    for name, tao in (("owner", 1500), ("validator", 200), ("miners", 200)):
        btcli("tx", "transfer", "--dest", Wallet(name=name, path=str(WALLETS)).coldkeypub.ss58_address,
              "--amount-tao", str(tao), "-w", "alice")
    before = {s.netuid for s in sub.subnets.all()}
    btcli("tx", "register-subnet", "-w", "owner", "-H", "default", tries=5)
    netuid = max({s.netuid for s in sub.subnets.all()} - before)
    log(f"subnet registered: netuid {netuid}")
    btcli("tx", "start-call", "--netuid", str(netuid), "-w", "owner")
    # Localnet only: burned registration must be MEV-shielded, and a shielded call is signed for 8 blocks
    # (2 s on fast blocks), so it often expires. Alice (the dev sudo key) instead enables cheap PoW
    # registration. The freeze window equals the tempo (10 blocks) here, so it is opened first.
    alice = Keypair.create_from_uri("//Alice")
    A = bt.calls.AdminUtils
    for call in (A.sudo_set_admin_freeze_window(window=0),
                 A.sudo_set_network_pow_registration_allowed(netuid=netuid, registration_allowed=True),
                 A.sudo_set_min_difficulty(netuid=netuid, min_difficulty=1000),
                 A.sudo_set_difficulty(netuid=netuid, difficulty=1000)):
        if not sub.submit_call(bt.calls.Sudo.sudo(call=sub.compose(call)), alice, shielded=False).success:
            raise RuntimeError(f"sudo call failed: {call}")
    for name, hk in [("validator", "default")] + [("miners", m) for m in MINERS]:
        w = Wallet(name=name, hotkey=hk, path=str(WALLETS))
        intent = sub.mine_pow_registration(netuid, w.hotkeypub.ss58_address, w.coldkeypub.ss58_address, workers=4)
        if not sub.execute(intent, w).success:
            raise RuntimeError(f"PoW registration failed for {name}/{hk}")
    btcli("stake", "add", "--netuid", str(netuid), "-w", "validator", "-H", "default", "--amount-tao", "20",
          "--no-mev-shield", tries=5)
    log(f"registered validator + {len(MINERS)} miners by PoW, validator staked 20 TAO")
    return netuid


def main(rounds: int):
    RUN.mkdir(parents=True)
    for _ in range(60):  # the local chain needs ~20 s to start producing blocks
        try:
            sub = bt.Subtensor(NET)
            if sub.block > 5:
                break
        except Exception:
            pass
        time.sleep(2)
    log(f"run dir {RUN}; chain block {sub.block}")
    netuid = setup(sub)
    owner = Wallet(name="owner", hotkey="default", path=str(WALLETS))
    validator = Wallet(name="validator", hotkey="default", path=str(WALLETS))
    miner = {hk: Wallet(name="miners", hotkey=hk, path=str(WALLETS)) for hk in MINERS}
    hk_of = {name: w.hotkeypub.ss58_address for name, w in miner.items()}
    name_of = {v: k for k, v in hk_of.items()}
    state = ValidatorState()
    secret = random.SystemRandom().getrandbits(64)
    first_honest_suite = None

    for r in range(1, rounds + 1):
        rd = RUN / f"round{r}"
        (rd / "reveals").mkdir(parents=True)
        # Owner: build the pack, seal the hidden set until after the deadline, commit both hashes on chain.
        pack = build_pack(r, seed=secret + r)
        start = sub.block
        deadline = start + COMMIT_WINDOW
        sealed = bt.timelock.encrypt(pack.hidden_bytes(), reveal_in=f"{COMMIT_WINDOW * 0.25 + 5:.0f}s")
        (rd / "hidden.tle").write_text(sealed.hex())
        (rd / "challenge.json").write_text(json.dumps(asdict(pack.challenge()), indent=1))
        chain.commit(sub, owner, netuid, f"{chain.PACK_TAG}:{r}:{pack.public_hash()[:16]}:{scoring.suite_hash(sealed.hex())[:16]}")
        log(f"round {r}: pack committed at block {start}; deadline block {deadline}; hidden set sealed to drand round {sealed.reveal_round}; shown code is a {pack.classes[pack.shown_id]}")

        # Miners: write suites from the public challenge only, commit their hashes before the deadline.
        ch = pack.challenge()
        honest = TemplateMiner().write_suite(ch)
        first_honest_suite = first_honest_suite or honest
        suites = {
            "honest": honest,
            "sybil": cosmetic_copy(honest),
            "pinned": PinnedMiner().write_suite(ch),
            "always_fail": AlwaysFailMiner().write_suite(ch),
            "empty": EmptyMiner().write_suite(ch),
            "fingerprint": FingerprintMiner().write_suite(ch),
        }
        if r > 1:
            suites["replayer"] = cosmetic_copy(first_honest_suite)  # round 1's public suite, another hotkey
        for name, src in suites.items():
            chain.commit(sub, miner[name], netuid, f"{chain.SUITE_TAG}:{r}:{scoring.suite_hash(src)}")
        log(f"round {r}: {len(suites)} miners committed by block {sub.block}")

        sub.wait_for_block(deadline + 1)
        suites["copycat"] = cosmetic_copy(honest)  # copies the honest reveal, necessarily after the deadline
        chain.commit(sub, miner["copycat"], netuid, f"{chain.SUITE_TAG}:{r}:{scoring.suite_hash(suites['copycat'])}")
        for name, src in suites.items():  # reveal: publish the files (file:// stands in for any URL)
            (rd / "reveals" / f"{hk_of[name]}.sol").write_text(src)
        log(f"round {r}: deadline passed at block {sub.block}; copycat committed late; suites revealed")

        # Validator: read commitments from chain, open the hidden set, score, set weights.
        subs = []
        for hk in chain.hotkeys(sub, netuid):
            if hk not in name_of:
                continue
            c = chain.read_commitment(sub, netuid, hk)
            h = chain.parse_suite_commitment(c[1], r) if c else None
            f = rd / "reveals" / f"{hk}.sol"
            subs.append(Submission(hk, c[0] if h else None, h, f.read_text() if f.exists() else None))
        hidden = Pack.from_hidden(bt.timelock.decrypt((rd / "hidden.tle").read_text(), wait=True, timeout=120))
        report = score_round(state, hidden, subs, deadline)
        w = scoring.weights(state.averages, state.baseline_average, owner.hotkeypub.ss58_address)
        uid_of = {hk: i for i, hk in enumerate(chain.hotkeys(sub, netuid))}
        chain.set_weights(sub, validator, netuid, {uid_of[hk]: v for hk, v in w.items()})
        (rd / "report.json").write_text(json.dumps({name_of.get(k, k): v for k, v in report.items()}, indent=1))
        log(f"round {r}: weights set at block {sub.block} (commit-reveal): " +
            ", ".join(f"{name_of.get(k, 'owner')}={v:.3f}" for k, v in w.items()))
        for k, v in sorted(report.items(), key=lambda kv: -kv[1]["score"]):
            reason = v["reason"]
            for hk, nm in name_of.items():
                reason = reason.replace(hk[:8], nm)
            log(f"   {name_of.get(k, k):12s} score {v['score']:.3f}  {reason}")

    # Wait for the chain to reveal the committed weights and pay the next epoch.
    log("waiting for the weights reveal and an epoch")
    honest_uid = chain.hotkeys(sub, netuid).index(hk_of["honest"])
    for _ in range(60):
        mg = sub.subnets.metagraph(netuid=netuid)
        if mg.neurons[honest_uid].incentive > 0:
            break
        time.sleep(2)
    summary = {"netuid": netuid, "block": mg.block, "neurons": []}
    for n in mg.neurons:
        who = name_of.get(n.hotkey) or ("owner" if n.hotkey == owner.hotkeypub.ss58_address else "validator")
        summary["neurons"].append({"uid": n.uid, "role": who, "incentive": n.incentive, "dividends": n.dividends,
                                   "average_score": state.averages.get(n.hotkey)})
        log(f"uid {n.uid:2d} {who:12s} incentive {n.incentive:.4f}  dividends {n.dividends:.4f}")
    (RUN / "summary.json").write_text(json.dumps(summary, indent=1))
    log(f"metagraph read at block {mg.block}; summary in {RUN / 'summary.json'}")

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
