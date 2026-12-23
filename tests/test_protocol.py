"""Items 3, 6, 7 of the review: commitment formats, timelock rule, fetch allow-list, persisted state."""
import json

import pytest

from specwright import protocol, scoring
from specwright.validator import ValidatorState


def test_commitment_hash_binds_hotkey_round_salt_and_suite():
    h = protocol.commitment_hash("5Hot", 3, "00" * 32, "suite")
    assert h != protocol.commitment_hash("5Other", 3, "00" * 32, "suite")
    assert h != protocol.commitment_hash("5Hot", 4, "00" * 32, "suite")
    assert h != protocol.commitment_hash("5Hot", 3, "01" * 32, "suite")
    assert h != protocol.commitment_hash("5Hot", 3, "00" * 32, "suite2")


def test_suite_commitment_round_trip_and_wrong_round():
    text = protocol.format_suite_commitment(7, "a" * 64, "https://raw.githubusercontent.com/u/r/main/7.json")
    assert protocol.parse_suite_commitment(text, 7) == ("a" * 64, "https://raw.githubusercontent.com/u/r/main/7.json")
    assert protocol.parse_suite_commitment(text, 8) is None
    assert len(text.encode()) <= 512


def test_pack_commitment_round_trip():
    info = protocol.PackInfo(5, 1000, 1040, "b" * 64, "c" * 64, "https://gist.githubusercontent.com/u/x/raw")
    assert protocol.parse_pack_commitment(protocol.format_pack_commitment(info)) == info
    assert protocol.parse_pack_commitment("sw1:garbage") is None


def test_reveal_document_round_trip_and_mismatch():
    doc = protocol.reveal_document("5Hot", 2, "00" * 32, "suite")
    assert protocol.read_reveal(doc, "5Hot", 2) == ("00" * 32, "suite")
    assert protocol.read_reveal(doc, "5Other", 2) is None
    assert protocol.read_reveal(b"not json", "5Hot", 2) is None


def test_timelock_round_is_after_the_deadline_and_early_rounds_are_rejected():
    deadline_ts = 1_800_000_000.0
    r = protocol.reveal_round_for(deadline_ts)
    assert protocol.timelock_ok(r, deadline_ts)
    assert not protocol.timelock_ok(protocol.reveal_round_for(deadline_ts - 60, margin=0), deadline_ts)


def test_fetch_allows_listed_https_hosts_and_files_under_the_root_only(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    (root / "ok.json").write_text("{}")
    (tmp_path / "secret").write_text("x")
    assert protocol.fetch(f"file://{root}/ok.json", file_root=root) == b"{}"
    for bad in (f"file://{tmp_path}/secret", f"file://{root}/../secret", "http://raw.githubusercontent.com/x",
                "https://169.254.169.254/latest", "https://evil.example/raw.githubusercontent.com"):
        with pytest.raises(protocol.FetchError):
            protocol.fetch(bad, file_root=root)
    with pytest.raises(protocol.FetchError):
        protocol.fetch(f"file://{root}/ok.json")  # file URLs need an explicit root


@pytest.mark.parametrize("url", ["https://gist.githubusercontent.com:x/a", "https://[/a", "https://gist.githubusercontent.com/a b",
                                 "https://gist.githubusercontent.com/\u00e4"])
def test_a_senseless_url_is_a_fetch_error_and_cannot_stop_a_validator(url):
    with pytest.raises(protocol.FetchError, match="URL not allowed"):
        protocol.fetch(url, timeout=1)


@pytest.mark.parametrize("doc", [b"[" * 200_000, b"\xff", json.dumps({"version": 1, "round": 3, "hotkey": "h", "salt": "00", "suite": "\ud800"}).encode()])
def test_a_senseless_reveal_is_no_reveal_and_cannot_stop_a_validator(doc):
    assert protocol.read_reveal(doc, "h", 3) is None


def test_validator_state_persists_and_drops_deregistered_hotkeys(tmp_path):
    s = ValidatorState.new()
    s.averages = {"a": 0.5, "gone": 0.3}
    s.baseline_average, s.last_round = 0.2, 4
    path = tmp_path / "state.json"
    s.save(path)
    t = ValidatorState.load(path)
    assert (t.averages, t.baseline_average, t.last_round) == (s.averages, 0.2, 4)
    assert len(t.history) == len(s.history) >= 2  # public suites are seeded
    t.prune({"a", "new"})
    assert t.averages == {"a": 0.5}
    assert json.loads(path.read_text())["last_round"] == 4


def test_weights_never_go_to_unknown_hotkeys():
    w = scoring.weights({"a": 0.9, "b": 0.1}, 0.2, "owner")
    assert set(w) == {"a"}


def test_commitment_fields_decode_from_hex_and_from_text():
    from specwright.chain import field_bytes
    assert field_bytes("0x" + b"sw1:3:ab".hex()) == b"sw1:3:ab"  # Raw<n>
    assert field_bytes("swp1:1:530:610:x") == b"swp1:1:530:610:x"  # BigRaw (over 128 bytes)
    assert field_bytes([115, 119]) == b"sw"
