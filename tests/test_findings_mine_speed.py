"""findings_mine.recurrences got faster and must give the same answers.

recurrences() compares each flagged span with every earlier span in its document. _same() keeps each
string's tokens and checks difflib's two upper bounds first (the length bound, then quick_ratio).
Both bounds are exact upper bounds on ratio(), so no verdict may change. These tests hold the new
_same() to the original formula on generated pairs that sit on both sides of RECUR_RATIO, and hold
recurrences() to the result it gives under the original _same(). Synthetic text only."""
import importlib.util
import random
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

WORDS = ("the fund paid its adviser a fee in march and filed the form with the agency after the "
         "board met; \"records\" show (two) payments, one wire and one check, to an account abroad").split()


def _fm():
    spec = importlib.util.spec_from_file_location("findings_mine", ROOT / "tools" / "loops" / "findings_mine.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _same_original(fm, x, y):
    """The formula before an earlier job, kept here as the oracle."""
    tx, ty = fm._tok(x), fm._tok(y)
    if min(len(tx), len(ty)) < fm.MIN_RECUR_TOKENS:
        return False
    return SequenceMatcher(None, tx, ty, autojunk=False).ratio() >= fm.RECUR_RATIO


def _variant(rng, words):
    """A copy of words with a few substitutions, insertions, deletions or a swap."""
    out = list(words)
    for _ in range(rng.choice((0, 1, 1, 2, 3, 5))):
        op = rng.choice(("sub", "ins", "del", "swap"))
        if op == "sub" and out:
            out[rng.randrange(len(out))] = rng.choice(WORDS)
        elif op == "ins":
            out.insert(rng.randrange(len(out) + 1), rng.choice(WORDS))
        elif op == "del" and len(out) > 1:
            del out[rng.randrange(len(out))]
        elif op == "swap" and len(out) > 1:
            i = rng.randrange(len(out) - 1)
            out[i], out[i + 1] = out[i + 1], out[i]
    return out


def _pairs(n=4000, seed=20261119):
    rng = random.Random(seed)
    for _ in range(n):
        base = [rng.choice(WORDS) for _ in range(rng.randint(1, 40))]
        a, b = _variant(rng, base), _variant(rng, base)
        if rng.random() < 1 / 10:   # pad one side so the length bound decides some pairs
            b = b + [rng.choice(WORDS) for _ in range(rng.randint(1, 12))]
        yield " ".join(a), " ".join(b).upper() if rng.random() < 1 / 20 else " ".join(b)


def test_same_gives_the_original_verdict_on_pairs_either_side_of_the_threshold():
    fm = _fm()
    near, verdicts = 0, set()
    for x, y in _pairs():
        want = _same_original(fm, x, y)
        assert fm._same(x, y) == want, (x, y)
        verdicts.add(want)
        tx, ty = fm._tok(x), fm._tok(y)
        if min(len(tx), len(ty)) >= fm.MIN_RECUR_TOKENS:
            r = SequenceMatcher(None, tx, ty, autojunk=False).ratio()
            near += abs(r - fm.RECUR_RATIO) <= 1 / 20
    assert verdicts == {True, False}
    assert near >= 200, "too few pairs near RECUR_RATIO to test the bounds; widen the generator"


def test_recurrences_returns_what_the_original_same_returns():
    fm = _fm()
    rng = random.Random(7)
    rows = []
    for doc in ("A", "B", "C"):
        spans = [" ".join(rng.choice(WORDS) for _ in range(rng.randint(2, 30))) for _ in range(12)]
        for rnd in range(1, 6):
            for i in range(10):
                base = rng.choice(spans).split()
                rows.append({"doc": doc, "round": rnd, "finding": "R%d.%d" % (rnd, i),
                             "offending": " ".join(_variant(rng, base)),
                             "edit": " ".join(_variant(rng, base)) if rng.random() < 4 / 5 else ""})
    got = fm.recurrences(rows)
    fm._same = lambda x, y: _same_original(fm, x, y)
    want = fm.recurrences(rows)
    assert got == want
    assert {r["kind"] for r in want} == {"fix-flagged", "returned"}


def test_a_pair_the_length_bound_rules_out_never_reaches_the_full_match():
    fm = _fm()
    calls = []

    class Counting(SequenceMatcher):
        def ratio(self):
            calls.append(1)
            return super().ratio()

    fm.SequenceMatcher = Counting
    assert fm._same("the fund paid", " ".join(["the fund paid"] * 10)) is False
    assert calls == []
    assert fm._same("the fund paid its adviser", "the fund paid its adviser") is True
    assert calls == [1]


def test_cached_tokens_equal_fresh_tokens():
    fm = _fm()
    for s in ("The fund paid “its” adviser.", "", "  (two)  payments,  one wire  ", "A B a b"):
        assert fm._tok_cached(s) == tuple(fm._tok(s))
