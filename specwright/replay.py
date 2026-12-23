"""Replay finished rounds from public data alone: the commitments and block times come from the chain's history,
the files from the published gists (checked against the hashes on chain), the scores from the validator's own
code. No key, no local state of the operator, nothing sent by the operator's machine."""
from __future__ import annotations

import time
from types import SimpleNamespace

from . import protocol
from .neurons import Validator
from .validator import ValidatorState

NOT_PLAYED = ("no commitment", "not revealed")


class AsOf:
    """The chain as it stood right after a round's reveal window, when validators score the round."""

    def __init__(self, chain, block: int):
        self.chain, self.block, self.seen = chain, block, {}

    def commitment(self, hotkey: str, block: int | None = None):
        found = self.chain.commitment(hotkey, block=block or self.block)
        self.seen[hotkey] = found
        return found

    def timestamp(self, block: int | None = None) -> float:
        return self.chain.timestamp(block or self.block)


class Replay(Validator):
    def __init__(self, chain, state: ValidatorState | None = None, file_root=None, pause: float = 5.0):
        super().__init__(chain, SimpleNamespace(hotkeypub=SimpleNamespace(ss58_address="")), "", file_root=file_root)
        self.live, self.state, self.pause = chain, state or ValidatorState.new(), pause

    def fetch(self, url: str) -> bytes:
        """A file that does not exist counts against its author. A server that does not answer must not: retry,
        then stop the replay instead of recording a zero."""
        for attempt in range(4):
            try:
                return super().fetch(url)
            except protocol.FetchError as e:
                if not str(e).startswith("fetch failed") or "HTTP Error 404" in str(e):
                    raise
                error = e
                time.sleep(self.pause * 2 ** attempt)
        raise RuntimeError(f"{url}: {error}")

    def round(self, opened: int, info: protocol.PackInfo) -> dict:
        hotkeys = self.live.hotkeys()
        # shortcut: UIDs as of today; right while the subnet has free UIDs (7 of 256 used), so none is reused
        pay = dict(zip(hotkeys, self.live.incentives(info.reveal_end)))
        blocks = {"opened": opened, "deadline": info.deadline, "closed": info.reveal_end}
        times = {name: int(self.live.timestamp(block)) for name, block in blocks.items()}
        self.chain = AsOf(self.live, info.reveal_end + 1)
        report = self.score(self.state, info, self.live.owner_hotkey(), hotkeys)
        self.state.last_round = info.round
        entries = {}
        for who, rec in report.items():
            if who == "round rejected" or rec["reason"] == "no commitment":
                continue
            entries[who] = {k: rec[k] for k in ("score", "reason", "kills", "mutants") if k in rec}
            if who in pay:
                block, text = self.chain.seen[who]
                entries[who] |= {"block": block, "commitment": text, "pay": round(pay[who], 6)}
        return {"round": info.round, "rejected": report.get("round rejected", {}).get("reason"), "entries": entries,
                "commitment": protocol.format_pack_commitment(info),
                **{f"{name}_block": block for name, block in blocks.items()},
                **{f"{name}_time": t for name, t in times.items()}}


def rounds_on_chain(chain, after: int = 0, limit: int | None = None) -> list[tuple[int, protocol.PackInfo]]:
    """[(block it was opened at, round)], oldest first: the newest `limit` rounds later than `after`. Walks the owner's
    commitments back through the chain's history: the state one block before a commitment holds the one before
    it. The first commitment of a round fixes it, as in the validator."""
    owner, found, block = chain.owner_hotkey(), {}, None
    while (c := chain.commitment(owner, block=block)) is not None:
        info = protocol.parse_pack_commitment(c[1])
        if info is not None:
            if info.round <= after or (limit and info.round not in found and len(found) == limit):
                break
            found[info.round] = (c[0], info)
        block = c[0] - 1
    return [found[r] for r in sorted(found)]


def played(entry: dict | None) -> bool:
    """A suite was committed in time and published: it was judged, not just absent."""
    return entry is not None and entry["reason"] not in NOT_PLAYED
