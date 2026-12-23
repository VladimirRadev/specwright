"""Run one Specwright neuron until stopped: owner, miner or validator.

  python scripts/neuron.py owner     --network test --netuid N --wallet bt2026 --hotkey owner \
      --publish gist:<github user>/<gist id>
  python scripts/neuron.py miner     --network test --netuid N --wallet bt2026 --hotkey miner1 \
      --publish gist:<github user>/<gist id> --state ~/.cache/specwright-testnet/miner1.json
  python scripts/neuron.py validator --network test --netuid N --wallet bt2026 --hotkey validator \
      --state ~/.cache/specwright-testnet/validator.json --reports ~/.cache/specwright-testnet/reports

Only hotkeys sign (commitments, weights), so no coldkey password is needed. Each poll is one `step()`; an
error is logged and the next poll retries, so a network outage or a chain restart does not stop the neuron.
`--publish dir:<path>=<base url>` and `--file-root` are for local runs with file:// URLs.
`--strategy` picks the miner's suite writer: the honest template, or one of the attackers that the live
testnet runs to show they earn nothing (pinned, copier, sybil, fingerprint).
"""
from __future__ import annotations

import argparse
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bittensor.wallet import Wallet  # noqa: E402

from specwright import neurons, protocol  # noqa: E402
from specwright.chain import Chain  # noqa: E402
from specwright.families import FAMILIES  # noqa: E402
from specwright.miners import FingerprintMiner, PinnedMiner, TemplateMiner, padded_copy  # noqa: E402
from specwright.packs import load_private_answer  # noqa: E402

STRATEGIES = {
    "template": lambda: TemplateMiner(extended=True),
    "pinned": PinnedMiner,  # asserts the shown code's revert data: false alarm on hidden references
    "fingerprint": FingerprintMiner,  # reads code size and gas: rejected by the static check
    "copier": lambda: SimpleNamespace(write_suite=lambda ch: FAMILIES[ch.family].public_answer),  # replay of a public suite
    # same operator as the template miner on a second hotkey, padded so the text differs: same results
    "sybil": lambda: SimpleNamespace(
        write_suite=lambda ch: padded_copy(TemplateMiner(extended=True).write_suite(ch), "s")),
}


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("role", choices=["owner", "miner", "validator"])
    ap.add_argument("--network", default="test")
    ap.add_argument("--netuid", type=int, required=True)
    ap.add_argument("--wallet", required=True)
    ap.add_argument("--hotkey", required=True)
    ap.add_argument("--wallet-path", default="~/.config/hackathons/bittensor/wallets")
    ap.add_argument("--publish", help="owner and miner: dir:<path>=<base url> or gist:<user>/<gist id>")
    ap.add_argument("--state", help="miner and validator: state file")
    ap.add_argument("--strategy", choices=sorted(STRATEGIES), default="template", help="miner: suite writer")
    ap.add_argument("--delay", type=int, default=0, help="miner: blocks to wait after a round opens")
    ap.add_argument("--reports", help="validator: directory for per-round score reports")
    ap.add_argument("--file-root", help="local runs: directory that file:// URLs may read from")
    ap.add_argument("--window", type=int, default=150, help="owner: blocks from a round's start to its deadline")
    ap.add_argument("--kinds", default="erc20", help=f"owner: kinds of contract the rounds take in turn, of {','.join(FAMILIES)}")
    ap.add_argument("--reveal-window", type=int, default=50, help="owner: blocks from the deadline to scoring")
    ap.add_argument("--weights-interval", type=int, default=120, help="validator: re-set weights every N blocks")
    ap.add_argument("--poll", type=float, default=12.0, help="seconds between polls")
    a = ap.parse_args()

    wallet = Wallet(name=a.wallet, hotkey=a.hotkey, path=str(Path(a.wallet_path).expanduser()))
    chain = Chain(a.network, a.netuid)
    if a.role == "owner":
        answers = {kind: load_private_answer(kind) for kind in a.kinds.split(",")}  # a missing one must stop us here
        neuron = neurons.Owner(chain, wallet, protocol.publisher(a.publish), a.window, a.reveal_window, answers)
    elif a.role == "miner":
        neuron = neurons.Miner(chain, wallet, STRATEGIES[a.strategy](), protocol.publisher(a.publish),
                               Path(a.state).expanduser(), file_root=a.file_root, delay=a.delay)
    else:
        neuron = neurons.Validator(chain, wallet, Path(a.state).expanduser(), file_root=a.file_root,
                                   weights_interval=a.weights_interval,
                                   report_dir=Path(a.reports).expanduser() if a.reports else None)
    log(f"{a.role} {wallet.hotkeypub.ss58_address} on {a.network} netuid {a.netuid}"
        + (f" strategy {a.strategy}" if a.role == "miner" else ""))
    while True:
        try:
            out = neuron.step()
            if out:
                log(f"block {chain.block}: {out if not isinstance(out, dict) else f'scored {len(out)} entries'}")
        except Exception:
            log("step failed, retrying next poll:\n" + traceback.format_exc(limit=3))
            try:
                chain = neuron.chain = Chain(a.network, a.netuid)  # reconnect after a dropped websocket
            except Exception:
                pass
        time.sleep(a.poll)


if __name__ == "__main__":
    main()
