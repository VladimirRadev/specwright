"""Thin chain layer over the bittensor 11 SDK: the few reads and writes the neurons need. Tests and the
offline checks use a fake with the same methods (tests/test_neurons.py)."""
from __future__ import annotations

import bittensor as bt
from bittensor.intents.commitments import commitment_info


def field_bytes(value) -> bytes:
    """A Raw<n> commitment field arrives as 0x-hex, a BigRaw field as plain text."""
    if isinstance(value, (bytes, bytearray, list, tuple)):
        return bytes(value)
    if value.startswith("0x"):
        try:
            return bytes.fromhex(value[2:])
        except ValueError:
            pass
    return value.encode()


class Chain:
    def __init__(self, network: str, netuid: int):
        self.sub = bt.Subtensor(network)
        self.netuid = netuid

    @property
    def block(self) -> int:
        return self.sub.block

    def block_time(self) -> float:
        return self.sub.block_time()

    def timestamp(self, block: int | None = None) -> float:
        """Unix time of `block` (default: the head), from the Timestamp pallet."""
        return float(self.sub.chain.timestamp(block=block)["unix"])

    def owner_hotkey(self) -> str:
        return str(self.sub.query(bt.storage.SubtensorModule.SubnetOwnerHotkey, [self.netuid]))

    def hotkeys(self) -> list[str]:
        """Registered hotkeys by UID; a deregistered hotkey disappears, a new one takes its UID."""
        return list(self.sub.subnets.metagraph(netuid=self.netuid, commitments=False).hotkeys)

    def commit(self, wallet, text: str):
        """Publish a plaintext commitment signed by the wallet's hotkey (hotkey calls are fee-free)."""
        info, _ = commitment_info(text)
        result = self.sub.submit_call(bt.calls.Commitments.set_commitment(netuid=self.netuid, info=info), wallet,
                                      signer="hotkey")
        if not result.success:
            raise RuntimeError(f"commitment failed: {result.error}")
        return result

    def commitment(self, hotkey: str, block: int | None = None) -> tuple[int, str] | None:
        """(block it was set at, text) of the hotkey's commitment as of `block` (default: now), or None.
        Reads storage directly: the SDK 11.3.7 reader fails on fields over 128 bytes (BigRaw comes back as text)."""
        rec = self.sub.query(bt.storage.Commitments.CommitmentOf, [self.netuid, hotkey], block=block)
        if not rec:
            return None
        data = b"".join(field_bytes(v) for f in rec["info"]["fields"] for k, v in f.items()
                        if k.startswith("Raw") or k == "BigRaw")
        return int(rec["block"]), data.decode(errors="replace")

    def incentives(self, block: int | None = None) -> list[float]:
        """By UID: the share of the miners' pay that the chain gives each hotkey (sums to 1, or all zero)."""
        raw = self.sub.query(bt.storage.SubtensorModule.Incentive, [self.netuid], block=block)
        return [v / 65535 for v in raw]

    def set_weights(self, wallet, by_uid: dict[int, float]):
        uids = sorted(by_uid)
        result = self.sub.execute(bt.SetWeights(netuid=self.netuid, uids=uids, weights=[by_uid[u] for u in uids]),
                                  wallet)
        if not result.success:
            raise RuntimeError(f"set_weights failed: {result.error}")
        return result
