"""The game page looks its results up in play/results.json. These tests hold that file against the real evaluator."""
import hashlib
import json
import random
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_game as game  # noqa: E402

FAIR = [i for i, (_, why) in enumerate(game.SENTENCES.values()) if why is None]
STRICT = [i for i, (_, why) in enumerate(game.SENTENCES.values()) if why]


@pytest.fixture(scope="module")
def stored():
    return json.loads(game.RESULTS.read_text())


@pytest.fixture(scope="module")
def bench():
    ws, ids = game.workspace()
    with ws:
        yield ws, ids


def test_the_fair_sentences_are_exactly_the_miners_answer():
    names = [t for i in FAIR for t in game.TESTS[i]]
    assert sorted(names) == sorted(re.findall(r"function (test_\w+)", game.one_line.miner_suite())) and len(names) == 12
    whole = "".join(game.tests()[n] for n in names) + game.HEADER + "}"
    assert sorted(re.sub(r"\s", "", whole)) == sorted(re.sub(r"\s", "", game.one_line.miner_suite()))  # nothing was cut off


def test_the_kept_set_is_the_one_that_was_opened():
    """SHA-256 of what `pack()` gets when it downloads the sealed set, checks it against the chain's hash and opens it."""
    assert hashlib.sha256(game.PACK.read_bytes()).hexdigest() == "15a0b14d0a39ca1adf9e2eee6657481d689a0bf38d25c4f30e7a0c1a382d2d71"


def test_results_belong_to_this_game(stored):
    p = game.pack()
    assert stored["tests"] == game.TESTS and stored["tokens"] == sorted(p.variants) and stored["round"] == p.round == game.ROUND
    assert len(stored["results"]) == 1 << len(game.SENTENCES) and stored["results"][0] is None
    broken = sum(1 << i for i, v in enumerate(stored["tokens"]) if p.classes[v] == "mutant")
    assert broken.bit_count() == 19 and len(p.refs()) == 3
    for r in stored["results"][1:]:
        assert (r & ~broken) == 0 if r >= 0 else stored["tokens"][-r - 1] in p.refs()


def test_every_combination_is_the_sum_of_its_sentences(stored):
    """Tests in one suite do not influence each other: all 2,047 stored results follow from the 11 single ones."""
    results, order = stored["results"], sorted(game.pack().refs())
    for picked in range(1, len(results)):
        parts = [results[1 << i] for i in range(len(game.SENTENCES)) if picked >> i & 1]
        fell = [stored["tokens"][-r - 1] for r in parts if r < 0]
        caught = 0
        for r in parts:
            caught |= r
        assert results[picked] == (-stored["tokens"].index(min(fell, key=order.index)) - 1 if fell else caught), picked


def test_single_sentences_and_a_sample_match_the_real_evaluator(stored, bench):
    """`python scripts/build_game.py check 0` does this for every combination."""
    ws, ids = bench
    fair = sum(1 << i for i in FAIR)
    sample = random.Random(105).sample(range(1, len(stored["results"])), 12)
    for picked in [*(1 << i for i in range(len(game.SENTENCES))), fair, fair | 1 << STRICT[0], *sample]:
        assert game.judge(ws, ids, picked) == stored["results"][picked], picked
    assert stored["results"][fair].bit_count() == 19 and all(stored["results"][1 << i] < 0 for i in STRICT)


def test_page_shows_the_stored_results(stored):
    html = game.page()
    assert not re.search(r"@[A-Z]+@", html)
    data = json.loads(html.split('id="data">')[1].split("</script>")[0])
    assert data["results"] == stored["results"] and [s["t"] for s in data["sentences"]] == list(game.SENTENCES)
    bugs = [t for t in data["tokens"] if not t.get("ok")]
    assert len(bugs) == 19 == len({t["s"] for t in bugs}) and sum(t["bzx"] for t in bugs) == 1
