"""Write the results block of README.md from the recorded validator reports in evidence/testnet-698.

  scripts/testnet.sh snapshot && python scripts/readme_numbers.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence/testnet-698"
START, END = "<!-- results: scripts/readme_numbers.py writes this block -->", "<!-- end of results -->"
ROWS = (("miner1", "honest"), ("public answer suite", "baseline, public"), ("public template", "baseline, public"),
        ("pinned", "attacker"), ("copier", "attacker"), ("sybil", "attacker"), ("fingerprint", "attacker"))


def reports(folder: Path) -> dict[int, dict]:
    return {int(p.stem[5:]): json.loads(p.read_text()) for p in folder.glob("round*.json")}


def ranges(numbers) -> str:
    """1, 2, 3, 7 -> "1-3, 7"."""
    out = []
    for n in sorted(numbers):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{a}" if a == b else f"{a}-{b}" for a, b in out)


def block() -> str:
    names = json.loads((EVIDENCE / "names.json").read_text())
    ours, owners = reports(EVIDENCE), reports(EVIDENCE / "ownerval")
    both = owners | ours  # the validator's own report wins; the owner hotkey's validator fills the rounds it missed
    rejected = {n for n, r in both.items() if "round rejected" in r}
    scored = {n: {names.get(h, h): e for h, e in r.items()} for n, r in both.items() if n not in rejected}
    silent = {n for n, r in scored.items() if r["miner1"]["reason"] == "not revealed"}
    missing = set(range(1, max(both) + 1)) - set(both)
    lines = [START, "", f"**Rounds 1-{max(both)}: {len(scored)} scored**, {len(rejected)} rejected by the timelock rule ({ranges(rejected)}), "
             f"{len(missing)} without a report ({ranges(missing)}).", "",
             "| Participant | Role | Rounds judged | Rounds with a score above 0 | Average score | All hidden mutants caught |", "|---|---|---|---|---|---|"]
    for who, role in ROWS:
        judged = [r[who] for r in scored.values() if who in r and r[who]["reason"] not in ("not revealed", "no commitment")]
        full = sum(1 for e in judged if e.get("mutants") and e["kills"] == e["mutants"])
        lines.append(f"| {who} | {role} | {len(judged)} | {sum(1 for e in judged if e['score'] > 0)} | "
                     f"{sum(e['score'] for e in judged) / len(judged):.3f} | {f'{full} of {len(judged)}' if role != 'attacker' else '-'} |")
    lines += ["", f"In {len(silent)} scored rounds ({ranges(silent)}) no miner revealed a suite; the neurons stopped before the reveal, and a "
              "pause follows each of these rounds. They are left out of the table for the miners.", "", END]
    return "\n".join(lines)


def main() -> None:
    readme = ROOT / "README.md"
    text, found = re.subn(re.escape(START) + ".*?" + re.escape(END), lambda _: block(), readme.read_text(), flags=re.S)
    if not found:
        raise SystemExit("README.md has no results block")
    readme.write_text(text)
    print(block())


if __name__ == "__main__":
    main()
