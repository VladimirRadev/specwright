"""Item 7 of the review: the long-running owner, miner and validator neurons over a fake chain that has the
same methods as specwright.chain.Chain. Packs and scoring are real (forge); only drand is faked, because
opening a timelock needs the network."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from specwright import neurons, protocol
from specwright.families import FAMILIES
from specwright.miners import TemplateMiner
from specwright.validator import ValidatorState

CERT = (Path(__file__).parent / "certifier_for_tests.t.sol").read_text()  # stand-in for the private suite
T0 = 1_800_000_000.0


class FakeChain:
    def __init__(self, hotkeys):
        self.block, self.registered, self.log, self.weights = 1, list(hotkeys), {}, []

    def block_time(self):
        return 12.0

    def timestamp(self, block=None):
        return T0 + 12.0 * (self.block if block is None else block)

    def owner_hotkey(self):
        return self.registered[0]

    def hotkeys(self):
        return list(self.registered)

    def commit(self, wallet, text):
        self.block += 1
        self.log.setdefault(wallet.hotkeypub.ss58_address, []).append((self.block, text))

    def commitment(self, hotkey, block=None):
        rows = [r for r in self.log.get(hotkey, []) if block is None or r[0] <= block]
        return rows[-1] if rows else None

    def set_weights(self, wallet, by_uid):
        self.weights.append(by_uid)


def wallet(hk):
    return SimpleNamespace(hotkeypub=SimpleNamespace(ss58_address=hk))


class Copier:
    def write_suite(self, challenge):
        return FAMILIES[challenge.family].public_answer


@pytest.fixture
def fake_drand(monkeypatch):
    monkeypatch.setattr(protocol, "seal", lambda data, r: json.dumps({"r": r, "d": data.decode()}).encode().hex())
    monkeypatch.setattr(protocol, "sealed_round", lambda h: json.loads(bytes.fromhex(h))["r"])
    monkeypatch.setattr(protocol, "open_sealed", lambda h, timeout=120: json.loads(bytes.fromhex(h))["d"].encode())


@pytest.fixture
def net(tmp_path, fake_drand):
    ch = FakeChain(["owner", "validator", "honest", "copier", "copycat", "silent"])
    www = tmp_path / "www"
    pub = protocol.DirPublisher(www, f"file://{www}")
    val = neurons.Validator(ch, wallet("validator"), tmp_path / "validator.json", file_root=www,
                            report_dir=tmp_path / "reports")
    return SimpleNamespace(ch=ch, www=www, pub=pub, val=val, tmp=tmp_path)


def miner(net, hk, strategy):
    return neurons.Miner(net.ch, wallet(hk), strategy, net.pub, net.tmp / f"{hk}.json", file_root=net.www)


def test_round_lifecycle_late_copy_deregistration_and_persisted_state(net):
    ch = net.ch
    owner = neurons.Owner(ch, wallet("owner"), net.pub, window=20, reveal_window=10, answers={"erc20": CERT}, p_shown_mutant=0.0)
    info = owner.step()
    assert info.round == 1 and owner.step() is None  # the round is open: nothing to do
    assert miner(net, "honest", TemplateMiner(extended=True)).step() == "committed"
    assert miner(net, "copier", Copier()).step() == "committed"
    assert net.val.step() is None

    ch.block = info.deadline + 1
    assert miner(net, "honest", TemplateMiner(extended=True)).step() == "revealed"  # a restarted miner still reveals
    assert miner(net, "copier", Copier()).step() == "revealed"
    revealed = json.loads((net.www / "round1-honest.json").read_text())
    ch.commit(wallet("copycat"), protocol.format_suite_commitment(  # copies the reveal, necessarily after the deadline
        1, protocol.commitment_hash("copycat", 1, revealed["salt"], revealed["suite"]), net.pub.url("round1-honest.json")))

    ch.block = info.reveal_end + 1
    rep = net.val.step()
    assert rep["honest"]["valid"] and rep["honest"]["score"] > 0
    assert rep["copier"]["reason"].startswith("replay of public")
    assert rep["copycat"]["reason"].startswith("late commitment")
    assert rep["silent"]["reason"] == "no commitment"
    assert "owner" not in rep and "validator" not in rep
    assert ch.weights[-1] == {ch.registered.index("honest"): 1.0}
    assert json.loads((net.tmp / "reports" / "round1.json").read_text())["honest"]["valid"]
    assert ValidatorState.load(net.tmp / "validator.json").last_round == 1

    ch.registered[ch.registered.index("honest")] = "newcomer"  # honest is deregistered, its UID reused
    ch.block += 200
    assert net.val.step() is None
    assert "honest" not in ValidatorState.load(net.tmp / "validator.json").averages
    assert ch.weights[-1] == {0: 1.0}  # nobody registered beats the public suites: the owner UID (burn)
    assert owner.step().round == 2


def test_a_delayed_miner_hands_in_after_the_others(net):
    """The sybil's copy must come second in the first round of a new kind, when no validator remembers the original yet."""
    info = neurons.Owner(net.ch, wallet("owner"), net.pub, window=20, reveal_window=10, answers={"erc20": CERT}).step()
    late = neurons.Miner(net.ch, wallet("silent"), TemplateMiner(extended=True), net.pub, net.tmp / "late.json", file_root=net.www, delay=5)
    opened = net.ch.block
    assert late.step() is None and miner(net, "honest", TemplateMiner(extended=True)).step() == "committed"
    net.ch.block = opened + 4
    assert late.step() is None
    net.ch.block = opened + 5
    assert late.step() == "committed" and late.step() is None
    net.ch.block = info.deadline + 1
    assert late.step() == "revealed"


def test_hidden_set_that_opens_before_the_deadline_rejects_the_round(net):
    owner = neurons.Owner(net.ch, wallet("owner"), net.pub, window=20, reveal_window=10, margin=-120, answers={"erc20": CERT})
    info = owner.step()
    net.ch.block = info.reveal_end + 1
    rep = net.val.step()
    assert rep == {"round rejected": {"score": 0.0, "reason": "hidden set was decryptable before the deadline block"}}
    assert ValidatorState.load(net.tmp / "validator.json").averages == {}


def test_failed_weight_call_keeps_the_round_and_retries(net, monkeypatch):
    info = neurons.Owner(net.ch, wallet("owner"), net.pub, window=20, reveal_window=10, margin=-120, answers={"erc20": CERT}).step()
    net.ch.block = info.reveal_end + 1
    monkeypatch.setattr(net.ch, "set_weights", lambda w, by_uid: (_ for _ in ()).throw(RuntimeError("pool rejected")))
    with pytest.raises(RuntimeError):
        net.val.step()
    st = ValidatorState.load(net.tmp / "validator.json")
    assert st.last_round == 1 and st.weights_due
    monkeypatch.undo()
    assert net.val.step() is None and net.ch.weights == [{0: 1.0}]
    assert not ValidatorState.load(net.tmp / "validator.json").weights_due


def test_validator_keeps_the_first_deadline_it_saw(net):
    ch = net.ch
    info = protocol.PackInfo(1, 30, 40, "a" * 64, "b" * 64, f"file://{net.www}")
    ch.commit(wallet("owner"), protocol.format_pack_commitment(info))
    net.val.step()
    ch.commit(wallet("owner"), protocol.format_pack_commitment(protocol.PackInfo(1, 90, 99, "a" * 64, "b" * 64, info.base_url)))
    net.val.step()
    assert protocol.parse_pack_commitment(ValidatorState.load(net.tmp / "validator.json").pending).deadline == 30


def test_round_is_scored_even_after_the_owner_starts_the_next_one(net):
    # Testnet 698 lost rounds 4-6, 13, 20, 27 and 28 this way: the owner posts round N+1 five blocks after round
    # N's reveal window, and a validator whose poll came later replaced the unscored round N with round N+1.
    ch = net.ch
    owner = neurons.Owner(ch, wallet("owner"), net.pub, window=20, reveal_window=10, margin=-120, answers={"erc20": CERT})
    first = owner.step()
    assert net.val.step() is None  # round 1 seen while it is open
    ch.block = first.reveal_end + 1
    second = owner.step()
    assert second.round == 2
    assert "round rejected" in net.val.step()  # round 1 is still scored
    assert (net.tmp / "reports" / "round1.json").exists()
    assert net.val.step() is None  # now round 2 is adopted
    ch.block = second.reveal_end + 1
    assert "round rejected" in net.val.step()
    assert ValidatorState.load(net.tmp / "validator.json").last_round == 2


def test_round_that_cannot_be_scored_for_a_whole_round_is_given_up(net, monkeypatch):
    ch = net.ch
    owner = neurons.Owner(ch, wallet("owner"), net.pub, window=20, reveal_window=10, margin=-120, answers={"erc20": CERT})
    first = owner.step()
    net.val.step()
    monkeypatch.setattr(net.val, "score", lambda *a: (_ for _ in ()).throw(RuntimeError("gist unreachable")))
    ch.block = first.reveal_end + 1
    second = owner.step()
    with pytest.raises(RuntimeError):
        net.val.step()  # round 1 is kept while the owner is one round ahead
    ch.block = second.reveal_end + 1
    owner.step()
    assert net.val.step() is None  # two rounds ahead: round 1 is dropped and round 3 adopted
    st = ValidatorState.load(net.tmp / "validator.json")
    assert protocol.parse_pack_commitment(st.pending).round == 3 and st.last_round == 0


def test_owner_seals_past_the_deadline_when_blocks_are_slower_than_12_s(net, monkeypatch):
    # Testnet 698 round 32: blocks came every 14 s, not 12, so the deadline block arrived 600 s after the owner's
    # estimate, the hidden set opened before it, and every validator rejected the round.
    ch = net.ch
    ch.block = 1000
    monkeypatch.setattr(ch, "timestamp", lambda block=None: T0 + 15.0 * (ch.block if block is None else block))
    info = neurons.Owner(ch, wallet("owner"), net.pub, window=297, reveal_window=60, answers={"erc20": CERT}).step()
    sealed = (net.www / f"round{info.round}-hidden.tle").read_text()
    assert protocol.timelock_ok(protocol.sealed_round(sealed), ch.timestamp(info.deadline))
