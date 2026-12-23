"""The public check and the live page: a replay from the chain and the published files must give the validator's own
results, a silent server must not become a zero, and the page must show what the replay found, pauses included."""
import copy
import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest
from test_neurons import CERT, Copier, miner, net, fake_drand, wallet  # noqa: F401  (net, fake_drand are fixtures)

from specwright import evaluator, neurons, protocol
from specwright.miners import TemplateMiner
from specwright.replay import Replay, rounds_on_chain

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_page  # noqa: E402
import check_rounds  # noqa: E402
import readme_numbers  # noqa: E402

HOTKEY = {name: hk for hk, name in check_rounds.names().items()}


def play(net, rounds=2):  # noqa: F811
    """Owner, honest miner and copier for some rounds; returns the validator's live reports by round."""
    owner = neurons.Owner(net.ch, wallet("owner"), net.pub, window=20, reveal_window=10, answers={"erc20": CERT}, p_shown_mutant=0.0)
    honest, copier, live = miner(net, "honest", TemplateMiner(extended=True)), miner(net, "copier", Copier()), {}
    for _ in range(rounds):
        info = owner.step()
        honest.step(), copier.step()
        net.ch.block = info.deadline + 1
        honest.step(), copier.step()
        net.ch.block = info.reveal_end + 1
        live[info.round] = net.val.step()
    net.ch.incentives = lambda block=None: [0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    return live


def test_replay_gives_the_validators_own_results(net):  # noqa: F811
    live = play(net)
    found = rounds_on_chain(net.ch)
    assert [i.round for _, i in found] == [1, 2] and [i.round for _, i in rounds_on_chain(net.ch, after=1)] == [2]
    assert [i.round for _, i in rounds_on_chain(net.ch, limit=1)] == [2]
    net.ch.commit(wallet("honest"), "sw1:3:later")  # what happens later must not change a finished round
    replay = Replay(net.ch, file_root=net.www)
    for opened, info in found:
        rec = replay.round(opened, info)
        for who, entry in live[info.round].items():
            if entry["reason"] == "no commitment":
                assert who not in rec["entries"]
            else:
                assert {k: rec["entries"][who][k] for k in ("score", "reason")} == {k: entry[k] for k in ("score", "reason")}
        assert rec["pay"] == {"honest": 1.0} and rec["entries"]["copier"]["score"] == 0
        assert rec["closed_time"] == int(net.ch.timestamp(info.reveal_end))


def test_the_first_commitment_of_a_round_counts(net):  # noqa: F811
    play(net, rounds=1)
    opened, info = rounds_on_chain(net.ch)[0]
    moved = protocol.PackInfo(info.round, info.deadline + 5, info.reveal_end + 5, *(["f" * 64] * 2), info.base_url)
    net.ch.commit(wallet("owner"), protocol.format_pack_commitment(moved))
    assert rounds_on_chain(net.ch) == [(opened, info)]


def test_a_silent_server_stops_the_replay_and_a_missing_file_does_not(net, monkeypatch):  # noqa: F811
    replay = Replay(net.ch, file_root=net.www, pause=0)

    def answer(code):
        def fetch(url, **_):
            raise protocol.FetchError(f"fetch failed: {urllib.error.HTTPError(url, code, 'x', None, None)}")
        monkeypatch.setattr(protocol, "fetch", fetch)
    for code in (400, 404):
        answer(code)
        with pytest.raises(protocol.FetchError):  # the validator's code turns this into "not revealed"
            replay.fetch("https://gist.githubusercontent.com/a")
    for code in (429, 503):
        answer(code)
        with pytest.raises(RuntimeError):
            replay.fetch("https://gist.githubusercontent.com/a")


def test_a_later_run_continues_and_repeats_no_round(net, monkeypatch, tmp_path):  # noqa: F811
    fetch = protocol.fetch
    monkeypatch.setattr(protocol, "fetch", lambda url, **_: fetch(url, file_root=net.www))
    monkeypatch.setattr("specwright.chain.Chain", lambda *_: net.ch)
    out = tmp_path / "live"
    play(net, rounds=1)
    assert [r["round"] for r in check_rounds.replay(out, None)["rounds"]] == [1]
    play(net, rounds=1)
    for _ in range(2):
        assert [r["round"] for r in check_rounds.replay(out, None)["rounds"]] == [1, 2]
    assert json.loads((out / "state.json").read_text())["last_round"] == 2
    kept = json.loads((out / "data.json").read_text())
    (out / "data.json").write_text(json.dumps({**kept, "rounds": kept["rounds"][:1]}))  # stopped between the two files
    assert [r["round"] for r in check_rounds.replay(out, None)["rounds"]] == [1, 2]


def test_a_round_that_was_cut_off_is_judged_again_and_marked(net, monkeypatch):  # noqa: F811
    play(net, rounds=1)
    passes, calls = evaluator.Workspace._passes, []

    def slow_computer(limit):
        def _passes(self, vid, timeout):
            calls.append(vid)
            return None if len(calls) <= limit else passes(self, vid, timeout)
        calls.clear()
        monkeypatch.setattr(evaluator.Workspace, "_passes", _passes)
    replay = Replay(net.ch, file_root=net.www)
    slow_computer(1)
    rec = replay.round(*rounds_on_chain(net.ch)[0])
    assert rec["entries"]["honest"]["score"] > 0 and not any(e.get("timed_out") for e in rec["entries"].values())
    slow_computer(10 ** 6)
    rec = Replay(net.ch, file_root=net.www).round(*rounds_on_chain(net.ch)[0])
    assert rec["entries"]["honest"]["timed_out"]
    monkeypatch.setitem(rec["entries"], HOTKEY["miner1"], rec["entries"]["honest"])
    assert check_rounds.cell(rec, HOTKEY["miner1"]).endswith("(timed out)")


def made_up(n=6):
    """Rounds in the form that replay writes, with the real hotkeys. Round 3 is followed by a pause of three hours."""
    reasons = {"miner1": (0.38, "valid, catches 19/19 mutants"), "copier": (0.0, "replay of public answer suite from round 0"),
               "sybil": (0.0, "replay of X from round 1"), "pinned": (0.0, "false alarm on a correct reference"),
               "fingerprint": (0.0, "static check: forbidden address member: code")}
    rounds, t = [], 1_796_000_000
    for r in range(1, n + 1):
        t += 10_800 if r == 4 else 60
        entries = {HOTKEY[w]: {"score": s, "reason": why, "kills": 19, "mutants": 19, "block": r * 360,
                               "commitment": f"sw1:{r}:{'a' * 64}:https://gist.githubusercontent.com/x/round{r}.json"}
                   for w, (s, why) in reasons.items()}
        rounds.append({"round": r, "kind": "erc20", "rejected": None, "entries": entries, "pay": {HOTKEY["miner1"]: 1.0}, "opened_block": r * 360, "opened_time": t,
                       "deadline_block": r * 360 + 300, "deadline_time": t + 3600, "closed_block": r * 360 + 360, "closed_time": t + 4320,
                       "commitment": protocol.format_pack_commitment(protocol.PackInfo(r, 1, 2, "a" * 64, "b" * 64, "https://gist.githubusercontent.com/x"))})
        t += 4320
    return {"rounds": rounds, "netuid": 698, "head_block": 1, "head_time": t + 60, "running": None}


def page(data, tmp_path):
    return build_page.build(data, (ROOT / "scripts/page.html").read_text(), tmp_path)


def test_page_shows_the_table_of_the_check_and_a_changed_page_is_found(tmp_path):
    data = made_up()
    text = page(data, tmp_path)
    assert check_rounds.compare(text, data) == (6, [])
    assert "have tried 24 times. They earned zero." in text
    assert len(check_rounds.compare(text.replace("0.380 19/19", "0.990 19/19", 1), data)[1]) == 1
    assert "headline" in check_rounds.compare(text.replace("tried 24 times", "tried 99 times"), data)[1][0]
    assert check_rounds.compare("<h1>x</h1>" + text[text.index("<script type"):], data) == (0, ["the page has no table of rounds"])
    older = {**data, "rounds": data["rounds"][:-1], "head_time": data["rounds"][-1]["closed_time"]}
    assert check_rounds.compare(page(older, tmp_path), data) == (5, [])  # a round that closed after the page was built
    for missing in (2, 5):
        fewer = {**data, "rounds": [r for i, r in enumerate(data["rounds"]) if i != missing]}
        assert check_rounds.compare(page(fewer, tmp_path), data)[1] == [f"round {missing + 1}: missing on the page"]


def test_an_outsider_gets_a_column_and_does_not_break_the_comparison(tmp_path):
    data = made_up()
    stranger = "5Stranger" + "x" * 39
    data["rounds"][1]["entries"][stranger] = {**data["rounds"][1]["entries"][HOTKEY["miner1"]], "reason": "<b>odd</b>"}
    data["rounds"][1]["pay"] = {HOTKEY["miner1"]: 0.6, stranger: 0.4}
    text = page(data, tmp_path)
    assert "They earned zero." in text and "<b>odd" not in text and "40%" in text
    data["rounds"][-1] |= {"rejected": "owner files do not match", "entries": {}}
    data["rounds"][-2]["entries"][HOTKEY["pinned"]]["timed_out"] = True
    text = page(data, tmp_path)
    newest = {**data, "rounds": data["rounds"][-2:]}
    assert check_rounds.compare(text, newest) == (1, []) and check_rounds.compare(text, data) == (5, [])  # one timed out


def test_page_does_not_hide_a_paid_cheater_a_pause_or_a_stop(tmp_path):
    data = made_up()
    assert [(n, b - a) for n, a, b in build_page.pauses(data)] == [(3, 10_800)]
    assert "3 h 0 min" in page(data, tmp_path) and "nothing is running" not in page(data, tmp_path)
    for change in ({"entries": {HOTKEY["sybil"]: {"score": 0.2}}}, {"pay": {HOTKEY["sybil"]: 0.004}}):
        paid = copy.deepcopy(data)
        for part, values in change.items():
            for hotkey, value in values.items():
                old = paid["rounds"][4][part].get(hotkey)
                paid["rounds"][4][part][hotkey] = {**old, **value} if old else value
        assert "They earned zero" not in page(paid, tmp_path) and "In 1 rounds they earned something" in page(paid, tmp_path)
    stopped = {**data, "head_time": data["head_time"] + 7200}
    assert "nothing is running" in page(stopped, tmp_path) and len(build_page.pauses(stopped)) == 2
    silent = copy.deepcopy(data)
    silent["rounds"][0]["entries"][HOTKEY["copier"]] |= {"reason": "not revealed"}
    assert "have tried 23 times" in page(silent, tmp_path)  # nothing handed in is not a try


def test_page_and_table_name_the_kind_of_every_round_and_count_only_what_ran(tmp_path):
    data = made_up()
    assert "There is one kind of program so far: a token" in page(data, tmp_path) and "kind of program changes" not in page(data, tmp_path)
    data["rounds"][1]["kind"] = data["rounds"][4]["kind"] = "lending"
    data["rounds"][2] |= {"kind": None, "rejected": "owner files do not match", "entries": {}}
    data["rounds"][4]["entries"][HOTKEY["miner1"]]["score"] = 0.9  # more points than the token rounds ever gave
    text = page(data, tmp_path)
    assert "Two kinds of programs so far: a token (3 rounds) and a lending pool (2 rounds)." in text and "kind of program changes" in text
    head, rows = check_rounds.table(data)
    assert [r[head.index("kind")] for r in rows] == ["token", "lending pool", "", "token", "lending pool", "token"]
    assert check_rounds.compare(text, data) == (6, [])
    heights = [float(y) for path in re.findall(r'<path d="([^"]+)"', text) for y in re.findall(r",(-?[\d.]+)", path)]
    assert min(heights) == 6 and max(heights) == 94  # no line leaves its row


def test_recorded_reports_are_compared_and_not_assumed(tmp_path):
    data = made_up(2)
    for r in data["rounds"]:
        (tmp_path / f"round{r['round']}.json").write_text(json.dumps(r["entries"]))
    assert build_page.recorded_agreement(data, tmp_path) == (10, [])
    other = copy.deepcopy(data["rounds"][0]["entries"])
    other[HOTKEY["miner1"]]["score"] = 0.1
    (tmp_path / "round1.json").write_text(json.dumps(other))
    assert build_page.recorded_agreement(data, tmp_path) == (10, [1])


def test_readme_numbers_are_the_ones_of_the_recorded_reports():
    assert readme_numbers.block() in (ROOT / "README.md").read_text(), "run scripts/readme_numbers.py"
