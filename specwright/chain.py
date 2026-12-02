"""Thin chain layer over the bittensor 11 SDK: commitments, weights, metagraph."""
from __future__ import annotations

import bittensor as bt
from bittensor.intents.commitments import commitment_info

SUITE_TAG = "sw1"   # miner:  sw1:<round>:<sha256 of suite>
PACK_TAG = "swp1"   # owner:  swp1:<round>:<sha256 of public challenge>:<sha256 of sealed hidden set>


def commit(sub: bt.Subtensor, wallet, netuid: int, text: str):
    """Publish a plaintext commitment signed by the wallet's hotkey (hotkey calls are fee-free, never shielded)."""
    info, _ = commitment_info(text)
    result = sub.submit_call(bt.calls.Commitments.set_commitment(netuid=netuid, info=info), wallet, signer="hotkey")
    if not result.success:
        raise RuntimeError(f"commitment failed: {result.error}")
    return result


def read_commitment(sub: bt.Subtensor, netuid: int, hotkey: str) -> tuple[int, str] | None:
    """(block, text) of the hotkey's current commitment on the subnet, or None."""
    c = sub.identity.commitment(netuid=netuid, hotkey_ss58=hotkey)
    if c is None:
        return None
    data = c.data.decode(errors="replace") if isinstance(c.data, (bytes, bytearray)) else str(c.data)
    return c.block, data


def parse_suite_commitment(text: str, round_no: int) -> str | None:
    parts = text.split(":")
    if len(parts) == 3 and parts[0] == SUITE_TAG and parts[1] == str(round_no) and len(parts[2]) == 64:
        return parts[2]
    return None


def set_weights(sub: bt.Subtensor, wallet, netuid: int, by_uid: dict[int, float]):
    uids = sorted(by_uid)
    result = sub.execute(bt.SetWeights(netuid=netuid, uids=uids, weights=[by_uid[u] for u in uids]), wallet)
    if not result.success:
        raise RuntimeError(f"set_weights failed: {result.error}")
    return result


def hotkeys(sub: bt.Subtensor, netuid: int) -> list[str]:
    return list(sub.subnets.metagraph(netuid=netuid).hotkeys)
