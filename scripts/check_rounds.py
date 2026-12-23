"""Check every round of Specwright yourself. No key, no wallet, no account.

  python scripts/check_rounds.py                        # every round since 9 Dec 2026, about 11 s per round
  python scripts/check_rounds.py --last 5               # only round 1 and the newest five finished rounds
  python scripts/check_rounds.py --last 5 --compare https://.../index.html   # and compare with the live page

Reads the rounds from the public testnet chain (subnet 698), downloads the published files, checks them against
the hashes on chain, opens the hidden set, runs the validator's code again (forge in the sandbox) and prints the
table of the live page. `--out DIR` keeps the result there and a later run continues from it.

A validator remembers every suite it has judged, so that a later copy counts as a copy. `--last` therefore plays
round 1 first: the honest miner has handed in the same suite since then.
"""
from __future__ import annotations

import argparse
import html.parser
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from specwright.families import FAMILIES  # noqa: E402

NAMES = ROOT / "evidence/testnet-698/names.json"
ROUND_1_DEADLINE = 8625726  # block; the owner's commitment of round 1 stands in the chain's state there
MINERS = ("miner1", "copier", "sybil", "pinned", "fingerprint")
PAY = ("pay: miner1", "pay: owner (burned)", "pay: attackers", "pay: others")
ABSENT, THROWN_OUT = "did not take part", "round thrown out"


def names() -> dict[str, str]:
    return json.loads(NAMES.read_text())


def utc(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))


def word(rec: dict) -> str:
    """The kind of contract of a round, in plain words; empty if the round was thrown out. Data that an older version of
    this command kept has no kind: only tokens were used then."""
    kind = rec.get("kind", "erc20")
    return FAMILIES[kind].word if kind else ""


def cell(rec: dict, who: str) -> str:
    """One participant in one round: its score and what it was judged for."""
    e = rec["entries"].get(who)
    if rec["rejected"]:
        return THROWN_OUT
    if e is None:
        return ABSENT
    if e["reason"] == "not revealed":
        return "handed in nothing"
    late = " (timed out)" if e.get("timed_out") else ""
    if e["reason"].startswith("valid"):
        return f"{e['score']:.3f} {e['kills']}/{e['mutants']}{late}"
    kind = next((short for start, short in (("replay", "copy"), ("same results", "copy"), ("false alarm", "false alarm"),
                                            ("static check", "forbidden")) if e["reason"].startswith(start)), e["reason"])
    return f"{e['score']:.3f} {kind}{late}"


def table(data: dict) -> tuple[list[str], list[list[str]]]:
    """The table of the page and of this command: one row per round, one column per participant."""
    known = names()
    by_name = {n: h for h, n in known.items()}
    strangers = sorted({h for r in data["rounds"] for h, e in r["entries"].items() if "block" in e} - set(known))
    who = [by_name[m] for m in MINERS] + strangers
    head = ["round", "closed (UTC)", "kind", *MINERS, *PAY, *(h[:8] for h in strangers)]
    rows = []
    for r in data["rounds"]:
        groups = [("miner1",), ("owner",), MINERS[1:]]
        pay = [sum(r["pay"].get(by_name[n], 0.0) for n in group) for group in groups]
        pay.append(sum(share for h, share in r["pay"].items() if known.get(h) not in (*MINERS, "owner")))
        cells = [cell(r, h) for h in who]
        rows.append([str(r["round"]), utc(r["closed_time"]), word(r), *cells[:len(MINERS)], *(f"{p * 100:.4g}%" for p in pay),
                     *cells[len(MINERS):]])
    return head, rows


class _Page(html.parser.HTMLParser):
    """What a visitor sees: the headline, the rows of <table id="rounds">, and the time the chain was read."""

    def __init__(self, text: str):
        super().__init__()
        self.rows, self.headline, self.inside, self.text = [], "", False, None
        self.feed(text)
        self.read = json.loads(text.split('<script type="application/json" id="data">')[1].split("</script>")[0])["read"]

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.inside = dict(attrs).get("id") == "rounds"
        elif self.inside and tag == "tr":
            self.rows.append([])
        elif tag == "h1" or self.inside and tag in ("td", "th"):
            self.text = ""

    def handle_data(self, data):
        if self.text is not None:
            self.text += data

    def handle_endtag(self, tag):
        if tag == "h1":
            self.headline, self.text = " ".join(self.text.split()), None
        elif self.inside and tag in ("td", "th"):
            self.rows[-1].append(" ".join(self.text.split()))
            self.text = None
        elif tag == "table":
            self.inside = False


def headline(rows: list[dict[str, str]]) -> str:
    """Counted from the table: a try is a cell of a cheater with a score, that is, an answer that was judged."""
    tries = [[r[c] for c in MINERS[1:] if r[c][0].isdigit()] for r in rows]
    paid = sum(1 for r, t in zip(rows, tries) if r["pay: attackers"] != "0%" or not all(x.startswith("0.000") for x in t))
    return (f"Four kinds of cheaters have tried {sum(map(len, tries)):,} times. "
            + ("They earned zero." if not paid else f"In {paid:,} rounds they earned something."))


def compare(page: str, data: dict) -> tuple[int, list[str]]:
    """(rounds compared, differences) between a page and our own replay. A round that closed after the page read the
    chain is not a difference. The headline must follow from the page's own table."""
    shown = _Page(page)
    if len(shown.rows) < 2:
        return 0, ["the page has no table of rounds"]
    theirs = [dict(zip(shown.rows[0], row)) for row in shown.rows[1:]]
    wrong = [] if shown.headline == headline(theirs) else [f"headline: page {shown.headline!r}, its table {headline(theirs)!r}"]
    by_round, compared = {r["round"]: r for r in theirs}, 0
    head, rows = table(data)
    for rec, row in zip(data["rounds"], rows):
        if rec["closed_time"] >= shown.read:
            continue
        ours, page_row = dict(zip(head, row)), by_round.get(row[0])
        if any("(timed out)" in text for text in (*ours.values(), *(page_row or {}).values())):
            print(f"round {row[0]}: not compared, a run hit its time limit", file=sys.stderr)  # differs from run to run
            continue
        compared += 1
        if page_row is None:
            wrong.append(f"round {row[0]}: missing on the page")
            continue
        empty = THROWN_OUT if rec["rejected"] else ABSENT
        for column in ours | page_row:  # an outsider's column exists only where that outsider took part
            a, b = page_row.get(column, empty), ours.get(column, empty)
            if a != b:
                wrong.append(f"round {row[0]}, {column}: page {a!r}, chain {b!r}")
    return compared, wrong


def replay(out: Path | None, last: int | None, network: str = "test", netuid: int = 698) -> dict:
    from specwright.chain import Chain
    from specwright.protocol import parse_pack_commitment
    from specwright.replay import Replay, rounds_on_chain
    from specwright.validator import ValidatorState
    data, state = {"rounds": []}, ValidatorState.new()
    if out and (out / "data.json").exists():
        kept, memory = json.loads((out / "data.json").read_text()), ValidatorState.load(out / "state.json")
        if kept["rounds"] and kept["rounds"][-1]["round"] == memory.last_round:
            data, state = kept, memory
        else:  # stopped between writing the two files
            print("the kept files do not belong together: starting from round 1", file=sys.stderr)
    chain = Chain(network, netuid)
    replayer = Replay(chain, state)  # its state is replaced after every round: always use replayer.state below
    found = rounds_on_chain(chain, after=state.last_round, limit=last and last + 1)  # + 1: the running round
    head = chain.block
    done = [(opened, i) for opened, i in found if i.reveal_end < head]
    if last:
        # shortcut: remembers round 1 (a token) and the checked rounds, not those between; only a full run is exact when a
        # miner changes its suite in a later round and someone copies that one, or commits a copy in a round of another
        # kind before the miner itself
        first = chain.commitment(chain.owner_hotkey(), block=ROUND_1_DEADLINE)
        done = [(first[0], parse_pack_commitment(first[1]))] + [d for d in done[-last:] if d[1].round > 1]
    for opened, info in done:
        for attempt in range(3):
            try:
                data["rounds"].append(replayer.round(opened, info))
                break
            except Exception as e:  # a dropped connection: the state changes only when the round is complete
                if attempt == 2:
                    raise
                print(f"round {info.round}: {type(e).__name__}: {str(e)[:200]}; again", file=sys.stderr)
                time.sleep(20)
                replayer.live = Chain(network, netuid)
        print("  ".join(table({"rounds": data["rounds"][-1:]})[1][0]), flush=True)
        if out:
            save(out, data, replayer.state)
    running = [(opened, i) for opened, i in found if i.reveal_end >= head]
    data |= {"netuid": netuid, "head_block": head, "head_time": int(chain.timestamp(head)), "running": None}
    if running:
        opened, info = running[-1]
        data["running"] = {"round": info.round, "opened_time": int(chain.timestamp(opened)), "opened_block": opened,
                           "closes_time": int(chain.timestamp(head) + 12 * (info.reveal_end - head))}
    if out:
        save(out, data, replayer.state)
    return data


def save(out: Path, data: dict, state) -> None:
    out.mkdir(parents=True, exist_ok=True)
    state.save(out / "state.json")
    tmp = out / "data.json.tmp"
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(out / "data.json")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--last", type=int, help="only round 1 and the newest N finished rounds")
    ap.add_argument("--out", type=Path, help="keep data.json and state.json here, and continue from them")
    ap.add_argument("--compare", metavar="PAGE", help="file or URL of the live page; exit code 1 if a round differs")
    a = ap.parse_args()
    if a.last and a.out:
        ap.error("--out needs every round: leave --last out")
    head, _ = table({"rounds": []})
    print("  ".join(head))
    data = replay(a.out, a.last)
    if not a.compare:
        return 0
    page = (urllib.request.urlopen(a.compare, timeout=30).read().decode() if a.compare.startswith("https://")
            else Path(a.compare).read_text())
    compared, wrong = compare(page, data)
    print("\n".join(wrong) if wrong else f"The page and the chain agree on all {compared} rounds compared.")
    return 1 if wrong or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
