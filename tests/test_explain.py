"""Explanations: no health claims, and every number shown comes from the two records (T10)."""

import json
import math
import re
from pathlib import Path

import pandas as pd
import pytest
from conftest import row

from foodswap import off
from foodswap.explain import LABELS, amount, explain
from foodswap.parse import parse
from foodswap.pipeline import Engine

BANNED = re.compile(r"\b(safe|safer|healthy|healthier|recommended|recommend)\b", re.IGNORECASE)
QUANTITY = re.compile(r"(\d+(?:\.\d+)?) (g|mg|kcal)\b")
BY_LABEL = {label.lower(): n for n, label in LABELS.items()}
REQUESTS = [
    "a similar cereal with less sugar, more protein, and no peanuts",
    "no nuts, under 10 g sugar",
    "high fiber, without palm oil",
    "no sugar",
    "at least 10 g protein, less calories, less sodium",
    "",
]
SNAPSHOTS = sorted((Path(__file__).parent.parent / "eval" / "snapshots").glob("*/*.json"))


def nutrient_of(line):
    """Which nutrient a line is about: "Sugar: ..." or "Note: sugar is higher, ..."."""
    head = line.split(":", 1)[0].strip().lower()
    if head == "note":
        head = line.split(":", 1)[1].split(" is ", 1)[0].strip().lower()
    return BY_LABEL.get(head)


def allowed(nutrient, cand, ref, request):
    c, r = cand[nutrient], ref[nutrient]
    values = {amount(nutrient, c), amount(nutrient, r)}
    if pd.notna(c) and pd.notna(r):
        values.add(amount(nutrient, abs(c - r)))
    values |= {amount(nutrient, k.value) for k in request.hard if k.target == nutrient and k.value is not None}
    return values


def assert_faithful(lines, cand, ref, request):
    for line in lines:
        assert not BANNED.search(line), line
        text = re.sub(r"per 100 (g|ml)", "", line)
        quantities = [f"{n} {u}" for n, u in QUANTITY.findall(text)]
        if not quantities:
            continue
        nutrient = nutrient_of(line)
        assert nutrient, f"a number in a line about no nutrient: {line!r}"
        ok = allowed(nutrient, cand, ref, request)
        for q in quantities:
            assert q in ok, f"{q!r} in {line!r} is not {sorted(ok)}"


# ---------- hand built ----------

REF = pd.Series(row(name="Reference", sugars=30.0, proteins=6.0, sodium=0.3, fiber=2.0))


@pytest.mark.parametrize("text", REQUESTS)
@pytest.mark.parametrize("cand", [
    row(sugars=4.0, proteins=10.0),
    row(sugars=0.0, proteins=math.nan),
    row(sugars=50.0, saturated_fat=9.0, sodium=0.9),  # triggers the "Note:" lines
])
def test_hand_built_explanations_are_faithful(text, cand):
    request = parse(text)
    cand = pd.Series(cand)
    assert_faithful(explain(cand, REF, request), cand, REF, request)


def test_differences_are_absolute_never_percentages():
    lines = explain(pd.Series(row(sugars=4.0)), REF, parse("less sugar"))
    assert lines[0] == "Sugar: 4.0 g vs 30 g per 100 g (26 g less)"
    assert not any("%" in line for line in lines)


def test_a_reported_zero_gets_the_rounding_note():
    lines = explain(pd.Series(row(sugars=0.0)), REF, parse("less sugar"))
    assert "rounded down" in lines[0]


def test_allergen_lines_never_promise_safety():
    lines = explain(pd.Series(row()), REF, parse("no peanuts"))
    assert lines == ["No peanuts declared in this record (not a safety guarantee)"]


# ---------- the pipeline, offline and on saved snapshots ----------

@pytest.mark.parametrize("text", REQUESTS)
@pytest.mark.parametrize("system", ["B1", "B2", "B3", "P2"])
def test_pipeline_explanations_are_faithful(fake, text, system):
    rec = Engine(fake).recommend("100", text, system)
    for _, cand in rec.results.iterrows():
        assert_faithful(cand.explanation, cand, rec.reference, rec.request)


@pytest.mark.skipif(not SNAPSHOTS, reason="no evaluation snapshots saved yet")
@pytest.mark.parametrize("path", SNAPSHOTS, ids=[f"{p.parent.name}/{p.stem}" for p in SNAPSHOTS])
def test_snapshot_explanations_are_faithful(path):
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    if "request" not in snapshot:
        pytest.skip("pilot snapshot without a scenario request")
    engine = Engine(off.Replay(snapshot))
    for system in ["B1", "B2", "B3", "P2"]:
        rec = engine.recommend(snapshot["reference_code"], snapshot["request"], system)
        for _, cand in rec.results.iterrows():
            assert_faithful(cand.explanation, cand, rec.reference, rec.request)
