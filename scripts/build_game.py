"""The game "Can you catch what two audits missed?": its results and its page.

  python scripts/build_game.py compute          # runs every combination of sentences through the evaluator, about an hour
  python scripts/build_game.py check [N]        # runs N random combinations again (default 40; 0 = all) and compares
  python scripts/build_game.py page DIR         # writes DIR/index.html

The 22 tokens are the real set of round 105 of subnet 698 (16 December 2026): 19 broken ones and 3 correct ones. 21 were
hidden, one broken one was the example shown to everybody.
Each sentence stands for one or two Foundry tests. The eight fair sentences are together exactly the 12 tests that miner1
handed in; the three tempting ones claim something that is true for that example and that the
rules leave open. The page looks results up, it does not calculate any.
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import json
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import one_line  # noqa: E402

from specwright import protocol  # noqa: E402
from specwright.evaluator import Workspace  # noqa: E402
from specwright.families import FAMILIES  # noqa: E402
from specwright.miners import HEADER  # noqa: E402
from specwright.mutate import mutants  # noqa: E402
from specwright.packs import Pack  # noqa: E402

ROUND = 105
# SHA-256 of the sealed hidden set, in the owner's commitment on the test chain (block 8,676,058), and where it lies
SEALED_SHA256 = "c76cf1d0f4d42057842744c7519f4b7f242846e64312b90657c7ff91878b1145"
SEALED_URL = f"https://gist.githubusercontent.com/VladimirRadev/c74471beb0a86d8bce81c42ccda5d9e7/raw/round{ROUND}-hidden.tle"
# The set was opened after the deadline and is kept here. Without the file the script downloads, checks and opens it again.
PACK, RESULTS = ROOT / "play/round105.json", ROOT / "play/results.json"

STRICT_TESTS = {
    "test_refusal_words": """
    function test_refusal_words() public {
        vm.prank(ALICE);
        vm.expectRevert(bytes("ERC20: balance"));
        t.transfer(BOB, 1);
    }""",
    "test_unlimited_stays_unlimited": """
    function test_unlimited_stays_unlimited() public {
        t.approve(BOB, type(uint256).max);
        vm.prank(BOB);
        t.transferFrom(address(this), ALICE, 7);
        assert(t.allowance(address(this), BOB) == type(uint256).max);
    }""",
    "test_address_zero_is_refused": """
    function test_address_zero_is_refused() public {
        vm.expectRevert();
        t.transfer(address(0), 1);
    }""",
}
# sentence -> (its tests, None or why a correct token breaks it), in the order of the page
SENTENCES = {
    "Send 30: you have 30 less, the other has 30 more.":
        (["test_supply_is_fixed", "test_transfer_moves_exact_amount"], None),
    "A refused payment says \u201cERC20: balance\u201d.":
        (["test_refusal_words"], "It refuses the payment too, but without these words. The rules leave the words open."),
    "You can send all you have, but not one more.":
        (["test_overdraw_reverts_but_whole_balance_moves", "test_transferFrom_whole_balance_then_overdraw"], None),
    "Sending to yourself changes nothing.":
        (["test_self_transfer_keeps_balance", "test_self_transferFrom_keeps_balance"], None),
    "An unlimited permission stays unlimited.":
        (["test_unlimited_stays_unlimited"], "Here even an unlimited permission goes down when it is used. The rules allow both."),
    "Every payment goes into the public record.":
        (["test_transfer_emits_event"], None),
    "Sending zero works like any other payment.":
        (["test_zero_transfer_is_normal", "test_zero_transferFrom_is_normal"], None),
    "Friends can pay from your tokens only if you permit it.":
        (["test_transferFrom_moves_and_checks"], None),
    "Nobody can send tokens to address 0.":
        (["test_address_zero_is_refused"], "Here you can send tokens to address 0. The rules allow both."),
    "A new permission replaces the old one.":
        (["test_approve_overwrites_and_emits"], None),
    "A friend pays 30: a limited permission falls by 30.":
        (["test_allowance_decreases"], None),
}
TESTS = [names for names, _ in SENTENCES.values()]
# bug -> (a few words under the token, one sentence)
PLAIN = {
    "self_transfer_mints": ("Doubles when sent to yourself", "Whoever sends tokens to themselves gets them twice. The same kind of mistake hit bZx."),
    "from_self_mints": ("Doubles when a friend sends it", "If a friend pays you from your own tokens, you have them twice."),
    "overdraw_boundary": ("Your last token is stuck", "You can never send everything you have."),
    "from_balance_boundary": ("Last token stuck for friends", "A friend with your permission can never send your last token."),
    "allowance_boundary": ("Permission never fully usable", "Permit 100, and only 99 can be spent."),
    "allowance_not_spent": ("Permission never runs out", "Permit 100 once, and your friend can take 100 again and again."),
    "wrong_allowance_slot": ("Changes the wrong permission", "The rest is written into the friend's permission to you. Yours stays, so your friend can take 100 again and again."),
    "no_allowance_check": ("Anyone can take your tokens", "Nobody asks whether you gave permission."),
    "spends_caller": ("Takes from the wrong person", "The friend pays with their own tokens instead of yours."),
    "approve_adds": ("New permission is added on top", "Lower a permission from 100 to 30, and it becomes 130."),
    "approve_no_event": ("Permissions leave no record", "No record says that a permission was given."),
    "no_transfer_event": ("Payments leave no record", "Programs that follow the record miss the payment."),
    "event_swapped": ("Record says the opposite", "The record names the receiver as the sender."),
    "returns_false": ("Pays, but says \u201cfailed\u201d", "The payment worked, but the token answers that it did not. A shop would ask you to pay again."),
    "zero_amount_reverts": ("Refuses zero", "Sending zero stops the whole program that asked for it."),
    "from_zero_reverts": ("Refuses zero from friends", "A friend's payment of zero stops the whole program that asked for it."),
    "fee_on_transfer": ("A bit vanishes every time", "The smallest unit disappears with every payment."),
    "approve:return false": ("Permits, but says \u201cfailed\u201d", "The permission is given, but the token answers that it is not."),
    "transferFrom:return false": ("Friend pays, hears \u201cfailed\u201d", "The friend's payment worked, but the token answers that it did not."),
}


def tests() -> dict[str, str]:
    """Every test the sentences use: miner1's own, cut out of the answer committed on the chain, and the strict ones."""
    found = re.findall(r"\n(    function (test_\w+)\(.*?\n    \})", one_line.miner_suite(), flags=re.S)
    return {name: "\n" + code for code, name in found} | STRICT_TESTS


def suite(picked: int) -> str:
    code = tests()
    chosen = [code[t] for i, (names, _) in enumerate(SENTENCES.values()) if picked >> i & 1 for t in names]
    return HEADER + "\n".join(chosen) + "\n}\n"


def pack() -> Pack:
    if not PACK.exists():
        sealed = protocol.fetch(SEALED_URL)
        if hashlib.sha256(sealed).hexdigest() != SEALED_SHA256:
            raise RuntimeError("this is not the hidden set that was committed on the chain")
        PACK.write_bytes(protocol.open_sealed(sealed.decode()))
    return Pack.from_hidden(PACK.read_bytes())


def judge(ws: Workspace, ids: list[str], picked: int) -> int:
    """>= 0: bit i is set if token i was caught. < 0: a correct token fell, token -(value + 1), and the run stopped there."""
    for _ in range(4):
        run = ws.run_suite(suite(picked))
        if run.error:
            raise RuntimeError(f"combination {picked}: {run.error}")
        if not run.timed_out:  # a run that was cut off is the fault of this computer
            break
    else:
        raise RuntimeError(f"combination {picked}: timed out")
    fell = [ids.index(v) for v, passed in run.passed.items() if not passed]
    return -(fell[-1] + 1) if run.false_alarm else sum(1 << i for i in fell)


def workspace() -> tuple[Workspace, list[str]]:
    p = pack()
    return Workspace(FAMILIES[p.family].base, p.variants, refs=p.refs()), sorted(p.variants)


def compute() -> None:
    ws, ids = workspace()
    stored = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    known = stored["results"] if (stored.get("tests"), stored.get("tokens")) == (TESTS, ids) else [None]
    with ws:
        for picked in range(len(known), 1 << len(SENTENCES)):
            known.append(judge(ws, ids, picked))
            if picked % 64 == 63:
                RESULTS.write_text(json.dumps({"round": ROUND, "tests": TESTS, "tokens": ids, "results": known}) + "\n")
                print(time.strftime("%H:%M:%S"), picked, flush=True)


def check(n: int) -> list[int]:
    """The combinations whose stored result differs from a fresh run."""
    stored = json.loads(RESULTS.read_text())
    everything = range(1, 1 << len(SENTENCES))
    ws, ids = workspace()
    if stored["tests"] != TESTS or stored["tokens"] != ids or len(stored["results"]) != len(everything) + 1:
        raise RuntimeError("play/results.json does not belong to these sentences and tokens: run compute")
    with ws:
        return [p for p in (random.sample(everything, n) if n else everything) if judge(ws, ids, p) != stored["results"][p]]


def explain(vid: str, source: str) -> dict:
    """What the page says about a broken token: words, and the lines that differ from the correct token of the same style."""
    erc20 = FAMILIES["erc20"].render
    for o in erc20.all_options():
        good = erc20.render(vid, o)
        for bug in erc20.BUGS:
            if erc20.render(vid, o, bug) == source:
                key = bug
                break
        else:
            hit = next((desc for desc, src in mutants(good) if src == source), None)
            if hit is None:
                continue
            place = max((name for name in ("transfer", "approve", "transferFrom")), key=lambda n: _function(source, n).count("return false;"))
            key = f"{place}:{hit.split(' at ')[0]}"
        diff = list(difflib.ndiff(good.splitlines(), source.splitlines()))
        short, long = PLAIN[key]
        return {"s": short, "x": long, "bzx": key == "self_transfer_mints", "good": [d[2:].strip() for d in diff if d[0] == "-" and d[2:].strip()],
                "bad": [d[2:].strip() for d in diff if d[0] == "+" and d[2:].strip()]}
    raise RuntimeError(f"{vid}: unknown origin")


def _function(source: str, name: str) -> str:
    return re.search(rf"function {name}\(.*?\n    \}}", source, flags=re.S)[0]


def page() -> str:
    p, stored = pack(), json.loads(RESULTS.read_text())
    if stored["tests"] != TESTS or stored["tokens"] != sorted(p.variants) or len(stored["results"]) != 1 << len(SENTENCES):
        raise RuntimeError("play/results.json is not complete or belongs to other sentences: run compute")
    tokens = [{"ok": True} if p.classes[v] == "ref" else explain(v, p.variants[v]) for v in stored["tokens"]]
    data = {"tokens": tokens, "sentences": [{"t": t, "w": w} for t, (_, w) in SENTENCES.items()], "results": stored["results"]}
    b64 = lambda f: base64.b64encode((ROOT / f).read_bytes()).decode()  # noqa: E731
    out = (ROOT / "play/page.html").read_text()
    for mark, value in {
        "LOGO": "data:image/png;base64," + b64("docs/logo.png"),
        "BODONI": "data:font/woff2;base64," + b64("play/fonts/bodoni-moda-latin.woff2"),
        "FRANKLIN": "data:font/woff2;base64," + b64("play/fonts/libre-franklin-latin.woff2"),
        "ROUND": str(ROUND), "COMBOS": f"{len(stored['results']) - 1:,}",
        "ANSWER": f"https://gist.githubusercontent.com/VladimirRadev/f0a1b590500aa21fdbcd6675310ecdf2/raw/round{ROUND}-{one_line.HOTKEY}.json",
        "DATA": json.dumps(data, separators=(",", ":")).replace("<", "\\u003c"),
    }.items():
        out = out.replace(f"@{mark}@", value)
    return out


def main() -> None:
    what, *rest = sys.argv[1:] or ["help"]
    if what == "compute":
        compute()
    elif what == "check":
        n = int(rest[0]) if rest else 40
        wrong = check(n)
        print(f"{n or (1 << len(SENTENCES)) - 1} combinations run again, {len(wrong)} differ {wrong or ''}")
        sys.exit(bool(wrong))
    elif what == "page" and rest:
        out = Path(rest[0])
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(page())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
