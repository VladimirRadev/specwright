"""The kind of contract is a property of the round. Old rounds are all token rounds and must be judged exactly as before;
every kind must leave honest miners room (many correct versions), catch its bugs and give the cheaters nothing."""
import hashlib
import sys
from dataclasses import fields
from pathlib import Path

import pytest
from test_neurons import CERT, fake_drand, miner, net, wallet  # noqa: F401  (net, fake_drand are fixtures)

from specwright import neurons, packs, protocol, scoring
from specwright.families import FAMILIES
from specwright.miners import HEADER, PinnedMiner, TemplateMiner
from specwright.packs import Challenge, Pack
from specwright.replay import Replay, rounds_on_chain
from specwright.validator import ValidatorState

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import one_line  # noqa: E402
import try_kind  # noqa: E402

TOKEN_ROUND = Pack.from_hidden((ROOT / "play/round105.json").read_bytes())  # the real set of round 105


def sha(text) -> str:
    return hashlib.sha256(text if isinstance(text, bytes) else text.encode()).hexdigest()


# ---- the token kind, as it has judged every round since 9 December: SHA-256 taken before the kinds were added

def test_the_token_files_and_suites_did_not_change():
    ch, render = TOKEN_ROUND.challenge(), FAMILIES["erc20"].render
    assert sha(ch.to_json()) == "e5d29a713feeb9074e23b0739f148d347252da46f9d2da8ae0ee307aaaa2a1bb"  # the hash on chain
    assert sha(TemplateMiner().write_suite(ch)) == "b543f7bc5f3b91f4e63995c3bdba2810da1bebf9dc2d00481970f591c1b0bfdb"
    assert sha(PinnedMiner().write_suite(ch)) == "25cc3ba84c373e0e261763a903724d7d1d9589b32fc49026344c94c72d764706"
    assert sha(FAMILIES["erc20"].public_answer) == "87dbb2e6b9437b873bacfde501222ac099613d0ed679aef4854850094a84bac8"
    assert TemplateMiner(extended=True).write_suite(ch) == one_line.miner_suite()  # what miner1 has handed in since round 1
    everything = "".join(render.render("X", o, b) for o in render.all_options() for b in (None, *sorted(render.BUGS)))
    assert sha(everything) == "67eb3058e473fbceecdbcd98ee0c1dd79950e67ae9e5c49e4f91870d3b9c3a4b"


@pytest.mark.parametrize("kind, files", [
    ("lending", "acf1b4c69444a106fa119bdb69917cf745cb01dd36a5f06ea477c5b84ae14995"),
    ("vesting", "d8d6a7f32d390eeeee8cf16e699fe579b50427afbe6a7616bf68aa131044c622"),
    ("auction", "5bdf6402db0a1626900b53b3d185659e8e4f3e6e36b8fd1d25019851196c6ec8")])
def test_what_miners_get_and_the_public_suites_are_frozen(kind, files):
    """After its first round on the subnet a kind must not change: its old rounds would be thrown out or judged anew."""
    family = FAMILIES[kind]
    assert sha("\0".join([family.spec, family.base, *scoring.public_suites(kind).values()])) == files


# ---- the kind of a round

def test_public_suites_and_challenge_follow_the_kind_of_the_round():
    names = set()
    for kind, family in FAMILIES.items():
        suites = scoring.public_suites(kind)
        assert tuple(suites) == scoring.PUBLIC and suites[scoring.PUBLIC_ANSWER] == family.public_answer
        ch = Pack(1, kind, "V1", {"V1": family.render.render("V1", family.render.Options())}, {"V1": "ref"}, {"V1": ""}).challenge()
        assert (ch.spec, ch.base) == (family.spec, family.base) and f"contract {family.contract} " in ch.shown
        assert suites[scoring.PUBLIC_TEMPLATE] == TemplateMiner().write_suite(ch)
        names.add(family.word)
        assert suites[scoring.PUBLIC_TEMPLATE].count("function test") == len(family.rules.RULES)  # each finds its rule in the text
        assert TemplateMiner(extended=True).write_suite(ch).count("function test") == len(family.rules.RULES + family.rules.EXTENDED_RULES)
    assert len(names) == len(FAMILIES)


def test_every_kinds_public_answer_is_remembered_also_by_a_running_validator(tmp_path):
    """A validator that has run since before the kinds were added has only the token's public suites in its memory."""
    old = ValidatorState()
    for name, src in scoring.public_suites("erc20").items():
        old.history[scoring.fingerprint(src)] = (name, 0, src)
    old.averages, old.last_round = {"miner1": 0.38}, 214
    old.save(tmp_path / "state.json")
    for state in (ValidatorState.new(), ValidatorState.load(tmp_path / "state.json")):
        for kind, family in FAMILIES.items():
            out = scoring.exclusions([scoring.Entry("copier", 1, family.public_answer)], state.history, 215)
            assert out == {"copier": "replay of public answer suite from round 0"}, kind
    assert state.averages == {"miner1": 0.38} and state.last_round == 214


def test_the_owner_takes_the_kinds_in_turn():
    owner = neurons.Owner(None, None, None, 1, 1, answers={"erc20": "a", "lending": "b", "other": "c"})
    assert [owner.kind(r) for r in range(3, 9)] == ["erc20", "lending", "other", "erc20", "lending", "other"]


def test_the_private_answers_are_checked_against_the_published_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(packs, "PRIVATE_ANSWERS", str(tmp_path))
    for kind in FAMILIES:
        (tmp_path / f"{kind}_private_answer.t.sol").write_text("something else")
        with pytest.raises(RuntimeError, match="published private answer hash"):
            packs.load_private_answer(kind)


def test_a_round_of_an_unknown_kind_is_rejected(net, monkeypatch):  # noqa: F811
    info = neurons.Owner(net.ch, wallet("owner"), net.pub, window=20, reveal_window=10, answers={"erc20": CERT}).step()
    opened = protocol.open_sealed
    monkeypatch.setattr(protocol, "open_sealed", lambda h: opened(h).replace(b'"family": "erc20"', b'"family": "bridge"'))
    net.ch.block = info.reveal_end + 1
    assert net.val.step() == {"round rejected": {"score": 0.0, "reason": "unknown kind of contract: bridge"}}


# ---- what every kind added after the token must keep: a sample here, everything with scripts/try_kind.py

NEW = [k for k in FAMILIES if k != "erc20"]


def stand_in(kind: str) -> str:
    """A certifier for tests, in place of the private answer: the public answer and miner1's tests in one suite."""
    miner1 = try_kind.fair_suites(kind)["miner1"]
    return FAMILIES[kind].public_answer.rstrip()[:-1] + miner1.split("contract Suite is Base {", 1)[1]


@pytest.mark.parametrize("kind", NEW)
def test_there_are_many_correct_versions_and_no_two_are_alike(kind):
    render = FAMILIES[kind].render
    texts = {render.render("X", o) for o in render.all_options()}
    assert len(texts) == len(render.all_options()) >= 48
    assert 10 <= len(render.BUGS) <= 17  # every bug fits into every round (18 broken versions, one may be the example)
    for bug in render.BUGS:
        assert all(render.render("X", o, bug) not in texts for o in render.all_options())


@pytest.mark.parametrize("kind", NEW)
def test_fair_suites_never_call_a_correct_version_broken(kind):
    suites = {**try_kind.fair_suites(kind), "stand-in": stand_in(kind)}
    assert try_kind.false_alarms(kind, suites, step=11) == {name: [] for name in suites}  # 11: every option in both values


@pytest.mark.parametrize("kind", NEW)
def test_fair_suites_accept_correct_programs_that_somebody_else_wrote(kind):
    """A second reader wrote three programs per kind from spec.md alone, before seeing ours: other data structures, other
    order of work, every open point decided differently. The danger is a rule that says less than our tests demand."""
    parts = (ROOT / f"tests/second_reader/{kind}.sol.txt").read_text().split("=== ")[1:]
    programs = {part.split("\n", 1)[0].strip(): part.split("\n", 1)[1] for part in parts}
    suites = {**try_kind.fair_suites(kind), "stand-in": stand_in(kind)}
    if packs.private_answer_path(kind).exists():
        suites["private answer"] = packs.load_private_answer(kind)
    got = try_kind.matrix(kind, programs, suites)
    assert len(programs) == 3 and got == {name: dict.fromkeys(programs, True) for name in suites}


@pytest.mark.parametrize("kind", NEW)
def test_the_public_answers_leave_something_to_earn(kind):
    missed = try_kind.missed_bugs(kind, try_kind.fair_suites(kind), styles=1)
    assert len(missed[scoring.PUBLIC_TEMPLATE]) > len(missed[scoring.PUBLIC_ANSWER]) >= 2
    assert 0 < len(missed["miner1"]) < len(missed[scoring.PUBLIC_ANSWER])  # better than public, and still beatable
    assert set(missed["miner1"]) < set(missed[scoring.PUBLIC_ANSWER])


@pytest.mark.parametrize("kind", NEW)
def test_every_open_point_is_a_difference_that_a_strict_suite_trips_over(kind):
    render, rules = FAMILIES[kind].render, FAMILIES[kind].rules
    a, b = render.Options(), render.Options("custom", *[False] * (len(fields(render.Options)) - 1))
    shown = {"Va": render.render("Va", a), "Vb": render.render("Vb", b)}
    strict = {f"{f}={v}": (f, v, HEADER + code + "\n}\n") for f, tests in rules.STRICT.items() for v, code in tests.items()}
    got = try_kind.matrix(kind, shown, {name: code for name, (_, _, code) in strict.items()})
    for name, (field, value, _) in strict.items():
        assert got[name] == {"Va": getattr(a, field) == value, "Vb": getattr(b, field) == value}, name
    for o, source in ((a, shown["Va"]), (b, shown["Vb"])):  # and the pinned attacker reads each of them correctly
        demanded = [code for f, tests in rules.STRICT.items() for v, code in tests.items() if getattr(o, f) == v]
        assert all(code in rules.pins(source) for code in demanded) and rules.pins(source).count("function test") == len(demanded)


@pytest.mark.parametrize("kind", NEW)
def test_the_honest_suite_is_never_taken_for_a_copy(kind):
    """Statements it shares with the public template and with the pinned attacker stay below the copy limit. The
    attacker's suite stays below it too: it must fail because a correct version refutes it, not as a copy."""
    family, mine = FAMILIES[kind], try_kind.fair_suites(kind)["miner1"]
    for o in family.render.all_options():
        pinned = PinnedMiner().write_suite(Challenge(1, kind, family.spec, family.base, family.render.render("X", o)))
        assert scoring.containment(pinned, mine) < scoring.NEAR_DUPLICATE
        assert all(scoring.similarity(pinned, src) < scoring.NEAR_DUPLICATE for src in (mine, *scoring.public_suites(kind).values()))
    assert all(scoring.similarity(src, mine) < scoring.NEAR_DUPLICATE for src in scoring.public_suites(kind).values())


@pytest.mark.parametrize("kind", NEW)
def test_the_owners_private_answer_certifies_the_kind(kind):
    if not packs.private_answer_path(kind).exists():
        pytest.skip("owner machine only")
    private = {"private": packs.load_private_answer(kind)}
    assert try_kind.false_alarms(kind, private, step=11) == {"private": []}
    assert try_kind.missed_bugs(kind, private, styles=1) == {"private": {}}


def test_whole_rounds_of_every_kind(net):  # noqa: F811
    """Owner, honest miner, the four cheaters and the validator over a fake chain, one round of every kind and a second
    one of the first; the public check then finds the same."""
    from neuron import STRATEGIES
    kinds = list(FAMILIES)
    net.ch.registered[:] = ["owner", "validator", "miner1", "sybil", "pinned", "copier", "fingerprint"]
    owner = neurons.Owner(net.ch, wallet("owner"), net.pub, window=30, reveal_window=10,
                          answers={"erc20": CERT} | {k: stand_in(k) for k in NEW}, p_shown_mutant=0.0)
    players = [miner(net, w, STRATEGIES[s]()) for w, s in try_kind.WHO.items()]
    net.ch.incentives = lambda block=None: [0.0] * 7
    replay, seen = Replay(net.ch, file_root=net.www), []
    for _ in range(len(kinds) + 1):
        info = owner.step()
        assert [p.step() for p in players] == ["committed"] * 5
        net.ch.block = info.deadline + 1
        assert [p.step() for p in players] == ["revealed"] * 5
        net.ch.block = info.reveal_end + 1
        report = net.val.step()
        assert report["miner1"]["score"] > max(report[p]["score"] for p in scoring.PUBLIC) > 0
        assert [report[w]["score"] for w in ("sybil", "pinned", "copier", "fingerprint")] == [0, 0, 0, 0]
        assert net.ch.weights[-1] == {2: 1.0}
        rec = replay.round(*rounds_on_chain(net.ch, limit=1)[0])
        assert rec["kind"] == owner.kind(info.round) and not rec["rejected"]
        assert {w: e["score"] for w, e in rec["entries"].items()} == {w: e["score"] for w, e in report.items() if e["reason"] != "no commitment"}
        sealed = (net.www / f"round{info.round}-hidden.tle").read_bytes()
        assert len(sealed) + 2000 < protocol.MAX_FETCH_BYTES  # the real seal adds a few hundred bytes to this fake one
        seen.append(rec["kind"])
    assert sorted(set(seen)) == sorted(kinds) and seen[0] == seen[-1]
