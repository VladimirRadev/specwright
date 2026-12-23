"""End-to-end run on a local subtensor chain (ws://127.0.0.1:9944) with the same Owner, Miner and Validator
neurons that run on testnet (specwright/neurons.py), stepped in a fixed order so the run is reproducible:
owner commits a pack -> miners commit sha256(hotkey|round|salt|suite) + reveal URL -> deadline -> miners
reveal, a copycat commits late -> reveal window ends -> validator verifies, opens the timelock, scores, sets
weights.

Usage: python scripts/e2e_local.py [rounds]. Needs a running localnet (see README). Wallets are throwaway
local-only keys under runs/<stamp>/wallets. Setup only (subnet registration and cheap PoW registration on fast
blocks) uses the public dev key Alice and its sudo; the neurons sign with their own hotkeys. Reveals use
file:// URLs under runs/<stamp>/www instead of a gist.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import bittensor as bt
from bittensor.keyfiles import Keypair
from bittensor.wallet import Wallet

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from specwright import neurons, protocol  # noqa: E402
from specwright.chain import Chain  # noqa: E402
from specwright.families import FAMILIES  # noqa: E402
from specwright.miners import (AlwaysFailMiner, EmptyMiner, FingerprintMiner, PinnedMiner, TemplateMiner,  # noqa: E402
                               padded_copy)
from specwright.packs import load_private_answer  # noqa: E402

NET = "local"
BTCLI = str(Path(sys.executable).parent / "btcli")
ALICE_SEED = "0xe5be9a5092b81bca64be81d212e7f2f9eba183bb7a90954f7b76361f6edb5c0a"  # public dev key, localnet only
WINDOW, REVEAL_WINDOW, MARGIN = 160, 80, 40  # blocks, blocks, seconds; fast blocks are 0.25 s, slower under load
MINERS = ["honest", "sybil", "copier", "pinned", "always_fail", "empty", "fingerprint", "replayer", "copycat"]

RUN = REPO / "runs" / time.strftime("%Y%m%d-%H%M%S")
WALLETS, WWW = RUN / "wallets", RUN / "www"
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
    # Localnet setup only: burned registration must be MEV-shielded, and a shielded call is signed for 8 blocks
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
        for attempt in range(3):  # a solution is valid for 5 blocks (1.25 s): submit the call directly, unshielded
            pow_ = sub.mine_pow_registration(netuid, w.hotkeypub.ss58_address, w.coldkeypub.ss58_address, workers=4)
            call = bt.calls.SubtensorModule.pow_register(netuid=netuid, work_block=pow_.work_block, nonce=pow_.nonce,
                                                         work=bytes.fromhex(pow_.work_hex), hotkey=pow_.hotkey_ss58)
            if sub.submit_call(call, w, shielded=False, wait_for_finalization=False).success:
                break
            log(f"  PoW registration of {name}/{hk} attempt {attempt + 1} failed")
        else:
            raise RuntimeError(f"PoW registration failed for {name}/{hk}")
    btcli("stake", "add", "--netuid", str(netuid), "-w", "validator", "-H", "default", "--amount-tao", "20",
          "--no-mev-shield", tries=5)
    log(f"registered validator + {len(MINERS)} miners by PoW, validator staked 20 TAO")
    return netuid


class Fixed:
    """A strategy whose suite the run script decides (attackers)."""

    def __init__(self, fn):
        self.fn = fn

    def write_suite(self, challenge):
        return self.fn(challenge)


def answer_suite() -> str:
    try:
        return load_private_answer("erc20")
    except (OSError, RuntimeError):
        log("private answer suite not found: certifying with tests/certifier_for_tests.t.sol (local runs only)")
        return (REPO / "tests" / "certifier_for_tests.t.sol").read_text()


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
    log(f"run dir {RUN.relative_to(REPO)}; chain block {sub.block}")
    netuid = setup(sub)
    chain = Chain(NET, netuid)
    pub = protocol.DirPublisher(WWW, f"file://{WWW}")
    wallet = {hk: Wallet(name="miners", hotkey=hk, path=str(WALLETS)) for hk in MINERS}
    owner_w = Wallet(name="owner", hotkey="default", path=str(WALLETS))
    validator_w = Wallet(name="validator", hotkey="default", path=str(WALLETS))
    name_of = {w.hotkeypub.ss58_address: n for n, w in wallet.items()}
    name_of[owner_w.hotkeypub.ss58_address] = "owner"
    name_of[validator_w.hotkeypub.ss58_address] = "validator"

    first_honest: list[str] = []
    honest = TemplateMiner(extended=True)
    strategies = {
        "honest": honest,
        "sybil": Fixed(lambda ch: padded_copy(honest.write_suite(ch), "s")),  # same operator, second hotkey
        "copier": Fixed(lambda ch: FAMILIES[ch.family].public_answer),
        "pinned": PinnedMiner(), "always_fail": AlwaysFailMiner(), "empty": EmptyMiner(),
        "fingerprint": FingerprintMiner(),
        "replayer": Fixed(lambda ch: padded_copy(first_honest[0], "r")),  # another miner's round-1 suite
    }
    miner = {n: neurons.Miner(chain, wallet[n], s, pub, RUN / "miners" / f"{n}.json", file_root=WWW)
             for n, s in strategies.items()}
    (RUN / "miners").mkdir()
    owner = neurons.Owner(chain, owner_w, pub, WINDOW, REVEAL_WINDOW, {"erc20": answer_suite()}, margin=MARGIN)
    validator = neurons.Validator(chain, validator_w, RUN / "validator.json", file_root=WWW,
                                  weights_interval=10 ** 9, report_dir=RUN / "reports")

    for r in range(1, rounds + 1):
        info = owner.step()
        log(f"round {r}: pack committed by the owner hotkey; deadline block {info.deadline}, reveal end "
            f"{info.reveal_end}; hidden set sealed to drand round "
            f"{protocol.sealed_round((WWW / f'round{r}-hidden.tle').read_text())}")
        active = [n for n in miner if n != "replayer" or r > 1]
        for n in active:
            miner[n].step()
        if r == 1:
            first_honest.append(json.loads((RUN / "miners" / "honest.json").read_text())["suite"])
        log(f"round {r}: {len(active)} miners committed by block {chain.block}")

        chain.sub.wait_for_block(info.deadline + 1)
        for n in active:
            miner[n].step()
        doc = json.loads((WWW / f"round{r}-{wallet['honest'].hotkeypub.ss58_address}.json").read_text())
        cc = wallet["copycat"].hotkeypub.ss58_address
        rel = f"round{r}-{cc}.json"
        pub.write(rel, protocol.reveal_document(cc, r, doc["salt"], doc["suite"]))
        chain.commit(wallet["copycat"], protocol.format_suite_commitment(
            r, protocol.commitment_hash(cc, r, doc["salt"], doc["suite"]), pub.url(rel)))
        log(f"round {r}: deadline passed at block {chain.block}; suites revealed; copycat copied the honest reveal")

        chain.sub.wait_for_block(info.reveal_end + 1)
        # Like the neuron loop, a failed weight call is retried on the next poll. On fast blocks under CPU load the
        # SDK's timelocked weight commit is often refused ("reveal round is older than the stored drand round").
        for attempt in range(40):
            try:
                validator.step()
                break
            except RuntimeError as e:
                log(f"  validator step attempt {attempt + 1}: {str(e)[:120]}")
                time.sleep(5)
        report = json.loads((RUN / "reports" / f"round{r}.json").read_text())
        st = json.loads((RUN / "validator.json").read_text())
        log(f"round {r}: weights set at block {st['last_weights_block']} (commit-reveal): " +
            ", ".join(f"{name_of.get(k, k)}={v:.3f}" for k, v in st["weights"].items()))
        for k, v in sorted(report.items(), key=lambda kv: -kv[1]["score"]):
            reason = v["reason"]
            for hk, nm in name_of.items():
                reason = reason.replace(hk, nm)
            log(f"   {name_of.get(k, k):20s} score {v['score']:.3f}  {reason}")

    log("waiting for the weights reveal and an epoch")
    sub = chain.sub
    honest_uid = chain.hotkeys().index(wallet["honest"].hotkeypub.ss58_address)
    for _ in range(60):
        mg = sub.subnets.metagraph(netuid=netuid)
        if mg.neurons[honest_uid].incentive > 0:
            break
        time.sleep(2)
    averages = json.loads((RUN / "validator.json").read_text())["averages"]
    summary = {"netuid": netuid, "block": mg.block, "neurons": []}
    for n in mg.neurons:
        who = name_of.get(n.hotkey, n.hotkey)
        summary["neurons"].append({"uid": n.uid, "role": who, "incentive": n.incentive, "dividends": n.dividends,
                                   "average_score": averages.get(n.hotkey)})
        log(f"uid {n.uid:2d} {who:12s} incentive {n.incentive:.4f}  dividends {n.dividends:.4f}")
    (RUN / "summary.json").write_text(json.dumps(summary, indent=1))
    log(f"metagraph read at block {mg.block}; summary in {(RUN / 'summary.json').relative_to(REPO)}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
