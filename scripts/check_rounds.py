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

NAMES = ROOT / "evidence/testnet-698/names.json"
ROUND_1_DEADLINE = 8625726  # block; the owner's commitment of round 1 stands in the chain's state there
MINERS = ("miner1", "copier", "sybil", "pinned", "fingerprint")


def names() -> dict[str, str]:
    return json.loads(NAMES.read_text())


def utc(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))


def cell(rec: dict, who: str) -> str:
    """One participant in one round: its score and what it was judged for."""
    e = rec["entries"].get(who)
    if rec["rejected"]:
        return "round thrown out"
    if e is None:
        return "did not take part"
    if e["reason"] == "not revealed":
        return "handed in nothing"
    if e["reason"].startswith("valid"):
        return f"{e['score']:.3f} {e['kills']}/{e['mutants']}"
    kind = next((short for start, short in (("replay", "copy"), ("same results", "copy"), ("false alarm", "false alarm"),
                                            ("static check", "forbidden")) if e["reason"].startswith(start)), e["reason"])
    return f"{e['score']:.3f} {kind}"


def table(data: dict) -> tuple[list[str], list[list[str]]]:
    """The table of the page and of this command: one row per round, one column per participant."""
    known = names()
    by_name = {n: h for h, n in known.items()}
    strangers = sorted({h for r in data["rounds"] for h, e in r["entries"].items() if "block" in e} - set(known))
    who = [by_name[m] for m in MINERS] + strangers
    head = ["round", "closed (UTC)", *MINERS, *(h[:8] for h in strangers), "pay on chain: miner1", "pay: all others"]
    rows = []
    for r in data["rounds"]:
        pay = {h: e.get("pay", 0.0) for h, e in r["entries"].items()}
        paid = ["-", "-"] if not pay else [f"{pay.get(who[0], 0.0):.0%}", f"{sum(pay.values()) - pay.get(who[0], 0.0):.0%}"]
        rows.append([str(r["round"]), utc(r["closed_time"]), *(cell(r, h) for h in who), *paid])
    return head, rows


class _Page(html.parser.HTMLParser):
    """Reads the rows of <table id="rounds"> back out of the page a visitor sees."""

    def __init__(self, text: str):
        super().__init__()
        self.rows, self.inside, self.cell = [], False, None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.inside = dict(attrs).get("id") == "rounds"
        elif self.inside and tag == "tr":
            self.rows.append([])
        elif self.inside and tag in ("td", "th"):
            self.cell = ""

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if self.inside and tag in ("td", "th"):
            self.rows[-1].append(" ".join(self.cell.split()))
            self.cell = None
        elif tag == "table":
            self.inside = False


def compare(page: str, head: list[str], rows: list[list[str]]) -> list[str]:
    """Differences between the page's table and ours. Not differences: rounds that only the page has (not checked
    here) and rounds that closed after the page was built."""
    shown = _Page(page).rows
    if not shown or shown[0] != head:
        return [f"the page has other columns: {shown[:1]}"]
    by_round = {r[0]: r for r in shown[1:]}
    newest = max(map(int, by_round), default=0)
    return [f"round {r[0]}: page {by_round.get(r[0], 'has no such round')}, chain {r}"
            for r in rows if int(r[0]) <= newest and by_round.get(r[0]) != r]


def replay(out: Path | None, last: int | None, network: str = "test", netuid: int = 698) -> dict:
    from specwright.chain import Chain
    from specwright.protocol import parse_pack_commitment
    from specwright.replay import Replay, rounds_on_chain
    from specwright.validator import ValidatorState
    data, state = {"rounds": []}, ValidatorState.new()
    if out and (out / "data.json").exists():
        data, state = json.loads((out / "data.json").read_text()), ValidatorState.load(out / "state.json")
    chain = Chain(network, netuid)
    replayer = Replay(chain, state)
    found = rounds_on_chain(chain, after=state.last_round, limit=last and last + 1)  # + 1: the running round
    head = chain.block
    done = [(opened, i) for opened, i in found if i.reveal_end < head]
    if last:
        # shortcut: remembers round 1 and the checked rounds, not those between; only a full run is exact when a
        # miner changes its suite in a later round and someone copies that one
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
            save(out, data, state)
    running = [(opened, i) for opened, i in found if i.reveal_end >= head]
    data |= {"netuid": netuid, "head_block": head, "head_time": int(chain.timestamp(head)), "running": None}
    if running:
        opened, info = running[-1]
        data["running"] = {"round": info.round, "opened_time": int(chain.timestamp(opened)), "opened_block": opened,
                           "closes_time": int(chain.timestamp(head) + 12 * (info.reveal_end - head))}
    if out:
        save(out, data, state)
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
    head, rows = table(data)
    if not a.compare:
        return 0
    page = (urllib.request.urlopen(a.compare, timeout=30).read().decode() if a.compare.startswith("https://")
            else Path(a.compare).read_text())
    wrong = compare(page, head, rows)
    print("\n".join(wrong) if wrong else f"The page and the chain agree on all {len(rows)} rounds checked.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
