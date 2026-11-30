"""Metrics checked against hand computed cases, and the run/sheets/score flow on a fake service."""

import csv
import json
import math

import numpy as np
import pytest
from conftest import POOL, FakeService

from foodswap import evaluate, off


# ---------- hand computed metrics ----------

def test_ndcg_hand_computed():
    # DCG  = (2^2-1)/log2(2) + 0 + (2^1-1)/log2(4) = 3 + 0.5 = 3.5
    # IDCG from the pool [2, 1, 1, 0] = 3 + 1/log2(3) + 1/log2(4) = 4.1309...
    expected = 3.5 / (3 + 1 / math.log2(3) + 0.5)
    assert evaluate.ndcg_at_k([2, 0, 1], [2, 1, 1, 0]) == pytest.approx(expected)
    assert evaluate.ndcg_at_k([2, 1, 1], [2, 1, 1, 0]) == pytest.approx(1.0)


def test_ndcg_is_zero_when_nothing_in_the_pool_is_relevant():
    assert evaluate.ndcg_at_k([0, 0], [0, 0, 0]) == 0.0


def test_precision_counts_empty_slots_as_misses():
    assert evaluate.precision_at_k([2, 1, 0]) == pytest.approx(2 / 5)
    assert evaluate.precision_at_k([1, 1, 1, 1, 1, 2]) == 1.0


def test_strict_gain_needs_the_exclusion_satisfied():
    assert evaluate.strict_gain(2, "satisfied") == 2
    assert evaluate.strict_gain(2, "n/a") == 2
    assert evaluate.strict_gain(2, "violated") == 0
    assert evaluate.strict_gain(2, "cannot tell") == 0


def test_weighted_kappa_hand_computed():
    a, b = [0, 1, 2, 2], [0, 1, 1, 2]
    # Linear weights: observed disagreement 0.125, expected 0.4375, so kappa = 1 - 0.125/0.4375 = 5/7.
    assert evaluate.weighted_kappa(a, b) == pytest.approx(5 / 7)
    # Unweighted: observed 0.25, expected 1 - 0.3125 = 0.6875, so kappa = 7/11.
    assert evaluate.weighted_kappa(a, b, weights=None) == pytest.approx(7 / 11)


def test_kappa_perfect_agreement_is_one():
    assert evaluate.weighted_kappa([0, 1, 2, 1], [0, 1, 2, 1]) == pytest.approx(1.0)


def test_bootstrap_of_a_constant_has_no_width():
    assert evaluate.bootstrap_ci([0.4] * 6) == pytest.approx((0.4, 0.4, 0.4))


def test_bootstrap_interval_contains_the_mean_and_is_reproducible():
    values = [0.0, 0.2, 0.5, 0.9, 1.0, 0.3]
    mean, lo, hi = evaluate.bootstrap_ci(values)
    assert mean == pytest.approx(np.mean(values))
    assert 0.0 <= lo < mean < hi <= 1.0
    assert evaluate.bootstrap_ci(values) == (mean, lo, hi)


def test_paired_interval_is_on_the_difference():
    a = np.array([0.5, 0.7, 0.6, 0.9])
    assert evaluate.paired_ci(a, a - 0.2) == pytest.approx((0.2, 0.2, 0.2))


# ---------- run, sheets, score end to end (offline) ----------

def test_run_sheets_score_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "EVAL_DIR", tmp_path)
    monkeypatch.setattr(off, "LIVE", FakeService(POOL))
    scenarios = [
        {"id": "t1", "category": "cereal", "reference_code": "100", "request": "less sugar, no peanuts",
         "types": ["allergen", "goal"], "expect": ""},
        {"id": "t2", "category": "cereal", "reference_code": "100", "request": "more fiber",
         "types": ["goal"], "expect": ""},
    ]
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "scenarios" / "heldout.jsonl").write_text("\n".join(json.dumps(s) for s in scenarios))

    first = evaluate.run("heldout")
    assert all(r["live"] for r in first)
    again = evaluate.run("heldout")  # second run replays the snapshots
    assert not any(r["live"] for r in again)
    for a, b in zip(first, again):
        for system in a["systems"]:
            assert a["systems"][system]["codes"] == b["systems"][system]["codes"]
    for r in again:
        for system in ("B2", "P2", "NEG"):
            assert "violated" not in r["systems"][system]["status"]
            assert "unknown" not in r["systems"][system]["status"]

    evaluate.sheets("heldout")
    sheet = evaluate.read_csv(tmp_path / "sheets" / "heldout" / "sheet.csv")
    assert "systems" not in sheet[0]  # blind
    assert {r["exclusion"] for r in sheet if r["scenario"] == "t2"} == {"n/a"}

    # Two graders: A gives everything 2, B gives 1 to every other item.
    grades = tmp_path / "grades" / "heldout"
    grades.mkdir(parents=True)
    for name, sub in (("A", lambda i: 2), ("B", lambda i: 2 if i % 2 else 1)):
        with open(grades / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=evaluate.SHEET_FIELDS)
            writer.writeheader()
            for i, r in enumerate(sheet):
                writer.writerow({**r, "substitutability": sub(i), "exclusion": r["exclusion"] or "satisfied"})
    report = evaluate.score("heldout")
    assert "weighted kappa" in report
    assert "P2 − B2 nDCG@5 (paired)" in report
    assert "| allergen | 1 |" in report and "| goal | 2 |" in report
    assert (tmp_path / "results" / "heldout.md").exists()
