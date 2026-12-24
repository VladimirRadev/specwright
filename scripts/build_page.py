"""Build the live page from the output of scripts/check_rounds.py.

  python scripts/build_page.py live site      # reads live/data.json, writes site/index.html and site/data.json

Every number on the page is counted here from data.json, also the ones in the headline: if a cheater ever earns
something, the headline says so.
"""
from __future__ import annotations

import base64
import json
import sys
import time
from collections import Counter
from html import escape
from pathlib import Path
from string import Template

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_rounds import MINERS, ROOT, cell, headline, names, table, utc, word  # noqa: E402  (also puts the repository on sys.path)

from specwright.protocol import parse_pack_commitment  # noqa: E402
from specwright.replay import played  # noqa: E402

# role in names.json -> (name on the page, what it does)
WHO = {
    "miner1": ("The fair one", "Reads the description and tests what it says."),
    "copier": ("The copier", "Hands in an answer that anyone can download."),
    "sybil": ("The double", "Hands in the fair one's answer again under a second name."),
    "pinned": ("The parrot", "Repeats the one example it was shown, not the rule behind it."),
    "fingerprint": ("The peeker", "Looks inside the program instead of testing it."),
}
CHEATERS = MINERS[1:]
WHY = (  # start of a validator's reason -> plain words
    ("replay of public", "copied: this answer has been public from the start"),
    ("replay of", "copied: another participant handed this in earlier"),
    ("same results as", "same result as another participant who was first"),
    ("false alarm", "false alarm: called a correct program broken"),
    ("static check", "forbidden: looks inside the program"),
    ("not revealed", "handed in nothing"),
)
PAUSE = 1800  # seconds between two rounds that count as a pause; a normal change of rounds takes about a minute
CAUSES = {  # last round before the pause -> what happened, only where our records show it
    19: "Our computer was restarted.",
    31: "Our computer was asleep.",
    57: "Our computer was switched off.",
    75: "Our computer was restarted.",
    126: "We moved the subnet to another computer.",
    195: "A command for another project on our computer stopped all eight processes by mistake. Since then a guard starts them again within ten minutes.",
}
EXPLORER = "https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai%3A443#/explorer/query/"
TOP = 0.42  # points at the upper edge of a row, unless a round gave more
NUMBERS = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")


def why(entry: dict) -> str:
    late = " (stopped at the time limit)" if entry.get("timed_out") else ""
    if entry["reason"].startswith("valid"):
        return f"caught {entry['kills']} of {entry['mutants']} hidden bugs, no false alarm{late}"
    return next((plain for start, plain in WHY if entry["reason"].startswith(start)), entry["reason"]) + late


def span(seconds: float) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return f"{h} h {m} min" if h else f"{m} min"


def pauses(data: dict) -> list[tuple[int, int, int]]:
    """(last round before it, from, to) of every pause, also one that lasts until now."""
    rounds = data["rounds"]
    starts = [r["opened_time"] for r in rounds[1:]] + [data["running"]["opened_time"] if data["running"] else data["head_time"]]
    return [(r["round"], r["closed_time"], t) for r, t in zip(rounds, starts) if t - r["closed_time"] > PAUSE]


def kinds(rounds: list[dict]) -> str:
    """Which kinds of programs the rounds were about, counted from the data."""
    count = Counter(filter(None, map(word, rounds)))
    if len(count) == 1:
        return f"There is one kind of program so far: a {next(iter(count))} contract."
    parts = [f"{'an' if w[0] in 'aeiou' else 'a'} {w} ({n} round{'s' * (n != 1)})" for w, n in count.items()]
    return f"{NUMBERS[len(count)]} kinds of programs so far: {', '.join(parts[:-1])} and {parts[-1]}."


def url_of(entry: dict) -> str | None:
    url = entry["commitment"].split(":", 3)[-1]
    return url if url.startswith("https://gist.githubusercontent.com/") else None


def recorded_agreement(data: dict, folder: Path) -> tuple[int, list[int]]:
    """Results that our validator wrote down when the rounds ran, against this replay: how many were compared,
    and the round number of each one that differs."""
    known, total, differ = set(names()), 0, []
    for r in data["rounds"]:
        path = folder / f"round{r['round']}.json"
        if not path.exists():
            continue
        report = json.loads(path.read_text())
        then = {"rejected": report.get("round rejected", {}).get("reason"), "entries": report}
        for h in known & (set(r["entries"]) | set(report)):
            if report.get(h, {}).get("reason") == "no commitment":
                continue
            total += 1
            if cell(then, h) != cell(r, h):
                differ.append(r["round"])
    return total, differ


def build(data: dict, template: str, evidence: Path) -> str:
    rounds, hotkeys = data["rounds"], {n: h for h, n in names().items()}
    start, end = rounds[0]["opened_time"], data["head_time"]
    x = lambda t: round((t - start) / (end - start) * 1000, 2)  # noqa: E731
    gaps = pauses(data)
    bands = "".join(f'<rect class="gap" x="{x(a)}" y="0" width="{round(x(b) - x(a), 2)}" height="100"/>' for _, a, b in gaps)
    after_gap = {n for n, _, _ in gaps}

    top = max(TOP, *(e["score"] for r in rounds for h in map(hotkeys.get, WHO) if (e := r["entries"].get(h))))
    rows = []
    for role, (name, what) in WHO.items():
        path, pen, points, tries = [], "M", [], 0
        for r in rounds:
            e = r["entries"].get(hotkeys[role])
            if played(e):
                path.append(f"{pen}{x(r['closed_time'])},{round(94 - e['score'] / top * 88, 2)}")
                pen, tries = "L", tries + 1
                points.append(e["score"])
            if not played(e) or r["round"] in after_gap:
                pen = "M"
        mean = sum(points) / max(1, len(points))
        big = f"{mean:.2f}" if role == "miner1" else (f"{sum(points):.2f}".rstrip("0").rstrip(".") or "0")
        small = f"points a round<br>{tries} tries" if role == "miner1" else f"points in all<br>{tries} tries"
        rows.append(
            f'<div class="row"><div class="who"><b>{escape(name)}</b><span>{escape(what)}</span></div>'
            f'<div class="plot"><svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">{bands}'
            f'<line x1="0" x2="1000" y1="94" y2="94"/><path d="{"".join(path)}" stroke="var(--{"fair" if role == "miner1" else "cheat"})"/></svg></div>'
            f'<div class="sum"><b>{big}</b>{small}</div></div>')

    days, t = [], start - start % 86400 + 86400
    while t < end:
        if (t // 86400) % 2 == 0:
            days.append(f'<span class="day" style="left:{x(t) / 10:.2f}%">{time.strftime("%d %b", time.gmtime(t)).lstrip("0")}</span>')
        t += 86400
    long = [f'<span style="left:{(x(a) + x(b)) / 20:.2f}%">off {(b - a) / 3600:.1f} h</span>' for _, a, b in gaps if (b - a) / (end - start) > 0.02]
    axis, off = (f'<div class="row axis"><div class="who" style="padding:0"></div><div class="plot">{"".join(marks)}</div><div></div></div>'
                 for marks in (days, long))

    if data["running"]:
        now = f"<b>Next:</b> round {data['running']['round']}, closes about {utc(data['running']['closes_time'])[11:]} UTC"
    elif end - rounds[-1]["closed_time"] <= PAUSE:
        now = "<b>Next:</b> a new round starts within minutes"
    else:
        now = f'<b class="alarm">Now: nothing is running</b>, for {span(end - rounds[-1]["closed_time"])}'
    lost = sum(b - a for _, a, b in gaps)
    thrown = [r["round"] for r in rounds if r["rejected"]]
    early = all(r["rejected"].startswith("hidden set was decryptable") for r in rounds if r["rejected"])
    absent = [r["round"] for r in rounds if not r["rejected"] and not any(played(r["entries"].get(hotkeys[w])) for w in WHO)]
    gap_text = (f"The subnet runs on one computer of ours. In {span(end - start)} it stood still {len(gaps)} times, {span(lost)} in all "
                f"({lost / (end - start):.0%} of the time)."
                + (f" In {len(absent)} rounds ({', '.join(map(str, absent))}) nobody handed in an answer." if absent else "")
                + (f" The judging code threw out {len(thrown)} rounds ({', '.join(map(str, thrown))}), "
                   f"because their {'hidden versions could be opened before the deadline' if early else 'files broke the rules'}."
                   if thrown else ""))
    total, differ = recorded_agreement(data, evidence)
    apart = f" The other {len(differ)} are in round {', '.join(map(str, sorted(set(differ))))}." if differ else ""
    share = lambda r, *who: sum(r["pay"].get(hotkeys[w], 0.0) for w in who)  # noqa: E731
    full = sum(1 for r in rounds if share(r, "miner1") > 0.999)
    burned = sum(1 for r in rounds if share(r, "owner") > 0.999)
    unpaid = sum(1 for r in rounds if not r["pay"])
    cheated = sum(1 for r in rounds if share(r, *CHEATERS))
    public = [r["entries"]["public answer suite"]["score"] for r in rounds
              if played(r["entries"].get(hotkeys["miner1"])) and "public answer suite" in r["entries"]]
    who = [hotkeys[role] for role in WHO]
    small = [{"n": r["round"], "k": word(r), "o": r["opened_time"], "c": r["closed_time"], "b": r["opened_block"], "x": r["rejected"],
              "u": parse_pack_commitment(r["commitment"]).base_url + f"/round{r['round']}",
              "e": [(e := r["entries"].get(h)) and {"s": e["score"], "t": why(e), "b": e.get("block"), "f": e["commitment"].split(":")[2], "u": url_of(e) if played(e) else None}
                    for h in who]} for r in rounds]
    head, body = table(data)
    title = headline([dict(zip(head, row)) for row in body])
    html_table = ('<table id="rounds"><thead><tr>' + "".join(f"<th>{escape(c)}</th>" for c in head) + "</tr></thead><tbody>"
                  + "\n".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in row) + "</tr>" for row in reversed(body)) + "</tbody></table>")
    shown = {"rounds": small, "who": [name for name, _ in WHO.values()], "from": start, "to": end, "read": end, "explorer": EXPLORER}
    logo = base64.b64encode((ROOT / "docs/logo.png").read_bytes()).decode()
    return Template(template).substitute(
        headline=escape(title), kinds=escape(kinds(rounds)),
        jumps=" The kind of program changes from round to round, and with it how much can be earned." if len({word(r) for r in rounds} - {""}) > 1 else "",
        logo=f"data:image/png;base64,{logo}", netuid=data["netuid"],
        last_round=rounds[-1]["round"], last_closed=utc(rounds[-1]["closed_time"]), last_time=rounds[-1]["closed_time"],
        first_day=time.strftime("%d %B", time.gmtime(start)).lstrip("0"), now=now, read=utc(end), read_time=end,
        axis=axis, rows="\n".join(rows) + off, gap_text=gap_text, table=html_table,
        gaps="\n".join(f"<tr class='keep'><td>{utc(a)}</td><td>{utc(b)}</td><td>{span(b - a)}</td>"
                       f"<td>{escape(CAUSES.get(n, 'Not recorded.'))}</td></tr>" for n, a, b in reversed(gaps)),
        recorded=(f"Our judge wrote down {total:,} results while the rounds ran; {total - len(differ):,} of them are the same as here.{apart}" if total else ""),
        paid=(f"At the end of {full} of {len(rounds)} rounds the whole pay of the participants went to the fair one. In {burned} it went to our "
              "own key, where the chain destroys it: the rules do that when nobody is better than the public answer over the last rounds, "
              f"and after a pause the fair one's average had dropped. In {unpaid} the chain paid nobody. "
              + ("No cheater was paid in any round." if not cheated else f"In {cheated} rounds a cheater was paid.")),
        public=f"{sum(public) / max(1, len(public)):.2f}",
        data=json.dumps(shown, separators=(",", ":")).replace("<", "\\u003c"))


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    data = json.loads((src / "data.json").read_text())
    page = build(data, (ROOT / "scripts/page.html").read_text(), ROOT / "evidence/testnet-698")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page)
    (out / "data.json").write_text(json.dumps(data))
    head, rows = table(data)
    print(headline([dict(zip(head, row)) for row in rows]))


if __name__ == "__main__":
    main()
