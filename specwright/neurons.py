"""Long-running owner, miner and validator neurons. Each `step()` is one poll: read the chain, act if something
is due, persist state. A restart (or a reboot) continues where it stopped. No dev keys and no sudo: every call
is signed by the neuron's own hotkey. `chain` is a `specwright.chain.Chain` or a fake with the same methods."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path

from . import protocol, scoring
from .families import FAMILIES
from .packs import Challenge, Pack, build_pack
from .validator import Submission, ValidatorState, score_round


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def _save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data))
    os.chmod(tmp, 0o600)  # holds the unrevealed salt and suite
    os.replace(tmp, path)


def current_pack(chain) -> tuple[str, protocol.PackInfo | None]:
    owner = chain.owner_hotkey()
    c = chain.commitment(owner)
    return owner, (protocol.parse_pack_commitment(c[1]) if c else None)


class Owner:
    """Starts a round whenever the previous one's reveal window has ended. The round number comes from the
    owner's own commitment on chain, so the owner needs no local state. `answers` maps the kinds of contract the
    rounds take in turn to the suites that certify their mutants (production: the private answers)."""

    def __init__(self, chain, wallet, publisher, window: int, reveal_window: int, answers: dict[str, str],
                 margin: float = protocol.TIMELOCK_MARGIN_SECONDS, **pack_args):
        self.chain, self.wallet, self.publisher = chain, wallet, publisher
        self.window, self.reveal_window, self.margin = window, reveal_window, margin
        self.answers, self.pack_args = answers, pack_args

    def kind(self, r: int) -> str:
        return list(self.answers)[r % len(self.answers)]

    def step(self) -> protocol.PackInfo | None:
        _, cur = current_pack(self.chain)
        if cur is not None and self.chain.block <= cur.reveal_end:
            return None
        return self.start_round(cur.round + 1 if cur else 1)

    def start_round(self, r: int) -> protocol.PackInfo:
        kind = self.kind(r)
        pack = build_pack(r, seed=secrets.randbits(64), answer=self.answers[kind], kind=kind, **self.pack_args)
        block, now = self.chain.block, self.chain.timestamp()
        deadline = block + self.window
        # The testnet slows to 14-15 s per block at times: estimate with the slower of 12 s and the last 300 blocks.
        n = min(300, block - 1)
        per_block = max(self.chain.block_time(), (now - self.chain.timestamp(block - n)) / n if n > 0 else 0.0)
        deadline_ts = now + self.window * per_block
        sealed = protocol.seal(pack.hidden_bytes(), protocol.reveal_round_for(deadline_ts, self.margin)).encode()
        challenge = pack.challenge().to_json()
        self.publisher.write(f"round{r}-challenge.json", challenge)
        self.publisher.write(f"round{r}-hidden.tle", sealed)
        info = protocol.PackInfo(r, deadline, deadline + self.reveal_window, _sha(challenge), _sha(sealed),
                                 self.publisher.base_url)
        self.chain.commit(self.wallet, protocol.format_pack_commitment(info))
        return info


class Miner:
    """Commits sha256(hotkey | round | salt | suite) plus its reveal URL before the deadline, at the earliest `delay`
    blocks after the round was opened, and publishes the reveal document after the deadline. The pending salt and
    suite are kept in `state_path` (mode 0600)."""

    def __init__(self, chain, wallet, strategy, publisher, state_path, file_root=None, delay: int = 0):
        self.chain, self.wallet, self.strategy, self.publisher = chain, wallet, strategy, publisher
        self.delay = delay
        self.state_path, self.file_root = Path(state_path), file_root
        self.hotkey = wallet.hotkeypub.ss58_address

    def step(self) -> str | None:
        st, block = _load(self.state_path), self.chain.block
        if st and not st["revealed"] and st["deadline"] < block <= st["reveal_end"]:
            self.publisher.write(st["rel"], protocol.reveal_document(self.hotkey, st["round"], st["salt"], st["suite"]))
            _save(self.state_path, {**st, "revealed": True})
            return "revealed"
        owner, info = current_pack(self.chain)
        if info is not None and st.get("round", 0) < info.round and block < info.deadline:
            if self.delay and block < self.chain.commitment(owner)[0] + self.delay:
                return None
            data = protocol.fetch(info.url("challenge.json"), file_root=self.file_root)
            if _sha(data) != info.challenge_sha256:
                raise RuntimeError("challenge.json does not match the owner's commitment")
            suite = self.strategy.write_suite(Challenge.from_json(data))
            salt, rel = secrets.token_hex(32), f"round{info.round}-{self.hotkey}.json"
            h = protocol.commitment_hash(self.hotkey, info.round, salt, suite)
            self.chain.commit(self.wallet, protocol.format_suite_commitment(info.round, h, self.publisher.url(rel)))
            _save(self.state_path, {"round": info.round, "deadline": info.deadline, "reveal_end": info.reveal_end,
                                    "salt": salt, "suite": suite, "rel": rel, "revealed": False})
            return "committed"
        return None


class Validator:
    """After a round's reveal window: verify the owner's files against the owner's commitment, reject a hidden
    set that opened before the deadline block, read each hotkey's commitment as of the deadline block, fetch
    and verify reveals, score, set weights. Also re-sets weights every `weights_interval` blocks."""

    def __init__(self, chain, wallet, state_path, file_root=None, weights_interval: int = 120, report_dir=None):
        self.chain, self.wallet, self.state_path = chain, wallet, Path(state_path)
        self.file_root, self.weights_interval = file_root, weights_interval
        self.report_dir = Path(report_dir) if report_dir else None
        self.hotkey = wallet.hotkeypub.ss58_address
        self.kind = None  # kind of contract of the round scored last, None if that round was rejected

    def step(self) -> dict | None:
        state = ValidatorState.load(self.state_path)
        owner, seen = current_pack(self.chain)
        pending = protocol.parse_pack_commitment(state.pending) if state.pending else None
        # The owner starts round N+1 a few blocks after round N's reveal window, so an unscored round N is kept
        # until it is scored; it is given up only when scoring has failed for a whole round (owner two rounds on).
        unscored = pending is not None and pending.round > state.last_round
        if seen is not None and seen.round > max(state.last_round, pending.round if pending else 0) \
                and not (unscored and seen.round == pending.round + 1):
            pending = seen  # the first commitment seen for a round fixes its deadline; later edits are ignored
            state.pending = protocol.format_pack_commitment(seen)
        block, report, info = self.chain.block, None, pending
        hotkeys = self.chain.hotkeys()
        if info is not None and info.round > state.last_round and block > info.reveal_end:
            report = self.score(state, info, owner, hotkeys)
            state.last_round, state.weights_due = info.round, True
            if self.report_dir:
                self.report_dir.mkdir(parents=True, exist_ok=True)
                (self.report_dir / f"round{info.round}.json").write_text(json.dumps(report, indent=1))
        state.prune(set(hotkeys))
        state.save(self.state_path)  # the round stays recorded even if setting weights fails below
        if state.weights_due or block - state.last_weights_block >= self.weights_interval:
            uid_of = {hk: uid for uid, hk in enumerate(hotkeys)}
            w = scoring.weights(state.averages, state.baseline_average or 0.0, owner)
            by_uid = {uid_of[hk]: v for hk, v in w.items() if hk in uid_of}
            if by_uid:
                self.chain.set_weights(self.wallet, by_uid)  # on failure weights_due stays set: the next poll retries
                state.weights = {hk: v for hk, v in w.items() if hk in uid_of}
            state.last_weights_block, state.weights_due = block, False
            state.save(self.state_path)
        return report

    def fetch(self, url: str) -> bytes:
        return protocol.fetch(url, file_root=self.file_root)

    def score(self, state: ValidatorState, info: protocol.PackInfo, owner: str, hotkeys: list[str]) -> dict:
        self.kind = None
        challenge = self.fetch(info.url("challenge.json"))
        sealed = self.fetch(info.url("hidden.tle"))
        if _sha(challenge) != info.challenge_sha256 or _sha(sealed) != info.sealed_sha256:
            return {"round rejected": {"score": 0.0, "reason": "owner files do not match the owner's commitment"}}
        if not protocol.timelock_ok(protocol.sealed_round(sealed.decode()), self.chain.timestamp(info.deadline)):
            return {"round rejected": {"score": 0.0, "reason": "hidden set was decryptable before the deadline block"}}
        pack = Pack.from_hidden(protocol.open_sealed(sealed.decode()))
        if pack.family not in FAMILIES:
            return {"round rejected": {"score": 0.0, "reason": f"unknown kind of contract: {pack.family}"}}
        if pack.round != info.round or pack.challenge().to_json() != challenge:
            return {"round rejected": {"score": 0.0, "reason": "hidden set does not match the public challenge"}}
        self.kind = pack.family
        subs = [self.submission(hk, info) for hk in hotkeys if hk not in (owner, self.hotkey)]
        return score_round(state, pack, subs, info.deadline)

    def submission(self, hk: str, info: protocol.PackInfo) -> Submission:
        c = self.chain.commitment(hk, block=info.deadline)  # what was committed by the deadline
        parsed = protocol.parse_suite_commitment(c[1], info.round) if c else None
        if parsed is None:
            latest = self.chain.commitment(hk)
            late = protocol.parse_suite_commitment(latest[1], info.round) if latest else None
            return Submission(hk, latest[0], late[0], None, None) if late else Submission(hk, None, None, None, None)
        commit_hash, url = parsed
        try:
            revealed = protocol.read_reveal(self.fetch(url), hk, info.round)
        except protocol.FetchError:
            revealed = None
        return Submission(hk, c[0], commit_hash, *(revealed or (None, None)))
