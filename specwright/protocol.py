"""Wire formats shared by owner, miners and validators, plus safe fetching and the timelock rule.

Owner commitment:  swp1:<round>:<deadline block>:<reveal end block>:<sha256 challenge.json>:<sha256 hidden.tle>:<base url>
                   files at <base url>/round<N>-challenge.json and <base url>/round<N>-hidden.tle (flat names, so a
                   GitHub gist works as well as a repository or a local directory)
Miner commitment:  sw1:<round>:<sha256(hotkey | round | salt | suite)>:<reveal url>
Reveal document:   JSON {"version": 1, "round", "hotkey", "salt", "suite"} published at the reveal url after the
                   deadline and before the reveal end block
"""
from __future__ import annotations

import hashlib
import http.client
import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import bittensor as bt

SUITE_TAG, PACK_TAG = "sw1", "swp1"
TIMELOCK_MARGIN_SECONDS = 300  # covers 1 s per block of drift over a 297-block window; opens inside the 720 s reveal window
ALLOWED_HOSTS = ("raw.githubusercontent.com", "gist.githubusercontent.com")
MAX_FETCH_BYTES = 262_144


class FetchError(Exception):
    pass


@dataclass(frozen=True)
class PackInfo:
    round: int
    deadline: int
    reveal_end: int
    challenge_sha256: str
    sealed_sha256: str
    base_url: str

    def url(self, name: str) -> str:
        return f"{self.base_url.rstrip('/')}/round{self.round}-{name}"


def format_pack_commitment(i: PackInfo) -> str:
    return f"{PACK_TAG}:{i.round}:{i.deadline}:{i.reveal_end}:{i.challenge_sha256}:{i.sealed_sha256}:{i.base_url}"


def parse_pack_commitment(text: str) -> PackInfo | None:
    parts = text.split(":", 6)
    try:
        if len(parts) == 7 and parts[0] == PACK_TAG and all(len(parts[k]) == 64 for k in (4, 5)):
            info = PackInfo(int(parts[1]), int(parts[2]), int(parts[3]), parts[4], parts[5], parts[6])
            return info if info.round > 0 and info.reveal_end > info.deadline else None
    except ValueError:
        pass
    return None


def format_suite_commitment(round_no: int, commit_hash: str, url: str) -> str:
    return f"{SUITE_TAG}:{round_no}:{commit_hash}:{url}"


def parse_suite_commitment(text: str, round_no: int) -> tuple[str, str] | None:
    parts = text.split(":", 3)
    if len(parts) == 4 and parts[0] == SUITE_TAG and parts[1] == str(round_no) and len(parts[2]) == 64:
        return parts[2], parts[3]
    return None


def commitment_hash(hotkey: str, round_no: int, salt_hex: str, suite: str) -> str:
    """Binds the suite to the committing hotkey and round, so a copied commitment never verifies."""
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        salt = b"invalid-salt:" + salt_hex.encode()
    return hashlib.sha256(b"\x00".join([hotkey.encode(), str(round_no).encode(), salt, suite.encode()])).hexdigest()


def reveal_document(hotkey: str, round_no: int, salt_hex: str, suite: str) -> bytes:
    return json.dumps({"version": 1, "round": round_no, "hotkey": hotkey, "salt": salt_hex, "suite": suite}).encode()


def read_reveal(doc: bytes, hotkey: str, round_no: int) -> tuple[str, str] | None:
    try:
        d = json.loads(doc)
        if d.get("version") == 1 and d.get("hotkey") == hotkey and d.get("round") == round_no \
                and isinstance(d.get("salt"), str) and isinstance(d.get("suite"), str):
            (d["salt"] + d["suite"]).encode()  # a lone surrogate cannot be hashed or written to a file
            return d["salt"], d["suite"]
    except (ValueError, AttributeError, RecursionError):
        pass
    return None


def reveal_round_for(deadline_ts: float, margin: float = TIMELOCK_MARGIN_SECONDS) -> int:
    """The drand round to seal a hidden set to: the deadline block's expected time plus a margin."""
    return bt.timelock.round_at(deadline_ts + margin)


def timelock_ok(reveal_round: int, deadline_ts: float) -> bool:
    """A hidden set must not be decryptable before the deadline block was produced."""
    return reveal_round >= bt.timelock.round_at(deadline_ts)


def seal(data: bytes, reveal_round: int) -> str:
    """Hex ciphertext that drand opens at `reveal_round` (the round number is embedded in it)."""
    return bt.timelock.encrypt(data, reveal_round=reveal_round).hex()


def sealed_round(sealed_hex: str) -> int:
    return bt.timelock.Timelocked.parse(sealed_hex).reveal_round


def open_sealed(sealed_hex: str, timeout: float = 120) -> bytes:
    return bt.timelock.decrypt(sealed_hex, wait=True, timeout=timeout)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise FetchError("redirects are not followed")


def fetch(url: str, *, file_root: str | Path | None = None, allowed_hosts=ALLOWED_HOSTS,
          max_bytes: int = MAX_FETCH_BYTES, timeout: float = 10) -> bytes:
    """https from allow-listed hosts (no redirects), or file:// strictly inside `file_root` (local runs)."""
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError as e:
        raise FetchError(f"URL not allowed: {e}") from None
    if u.scheme == "file":
        if file_root is None:
            raise FetchError("file URLs need an explicit file_root")
        root = Path(file_root).resolve()
        path = Path(urllib.parse.unquote(u.path)).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise FetchError(f"file outside the allowed root: {url}")
        data = path.read_bytes()
    elif u.scheme == "https" and u.hostname in allowed_hosts and port in (None, 443):
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(url, timeout=timeout) as resp:
                data = resp.read(max_bytes + 1)
        except (http.client.InvalidURL, ValueError) as e:
            raise FetchError(f"URL not allowed: {e}") from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise FetchError(f"fetch failed: {e}") from None
    else:
        raise FetchError(f"URL not allowed: {url}")
    if len(data) > max_bytes:
        raise FetchError("too large")
    return data


class DirPublisher:
    """Writes files under `root`; `base_url` is where those files are served (file:// locally, or e.g. a
    GitHub repository's raw URL once the directory is pushed there by the operator)."""

    def __init__(self, root: str | Path, base_url: str):
        self.root, self.base_url = Path(root), base_url.rstrip("/")

    def url(self, rel: str) -> str:
        return f"{self.base_url}/{rel}"

    def write(self, rel: str, data: bytes) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)


class GistPublisher:
    """Writes files into one GitHub gist through the `gh` CLI (testnet transport). Files are served at
    https://gist.githubusercontent.com/<user>/<gist id>/raw/<name>, which always returns the latest revision."""

    def __init__(self, user: str, gist_id: str):
        self.gist_id = gist_id
        self.base_url = f"https://gist.githubusercontent.com/{user}/{gist_id}/raw"

    def url(self, rel: str) -> str:
        return f"{self.base_url}/{rel}"

    def write(self, rel: str, data: bytes) -> None:
        body = json.dumps({"files": {rel: {"content": data.decode()}}})
        subprocess.run(["gh", "api", "--method", "PATCH", f"/gists/{self.gist_id}", "--input", "-"],
                       input=body, text=True, capture_output=True, check=True, timeout=60)


def publisher(spec: str):
    """`dir:<path>=<base url>` or `gist:<user>/<gist id>`."""
    kind, _, rest = spec.partition(":")
    if kind == "dir" and "=" in rest:
        root, base = rest.split("=", 1)
        return DirPublisher(Path(root).expanduser(), base)
    if kind == "gist" and rest.count("/") == 1:
        return GistPublisher(*rest.split("/"))
    raise ValueError(f"bad publisher spec: {spec}")
