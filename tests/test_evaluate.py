"""Scoring, the head-to-head rule, the statistics and the lock, on a hand-made question with made-up answers."""

import json
from dataclasses import asdict

import numpy as np
import pytest

from foodswap import evaluate, recommend
from tests.test_recommend import NO_PEANUTS, ROWS, VECTORS, FakeSearch
from foodswap.schema import Requirement

LESS_SUGAR = Requirement("nutrient", "sugars", "less", must=False)


def test_head_to_head_needs_the_same_pick_both_ways():
    assert evaluate.head_to_head("A", "B") == "win"  # ours was A, then B: picked both times
    assert evaluate.head_to_head("B", "A") == "loss"
    assert evaluate.head_to_head("A", "A") == "tie"  # picked whichever list came first
    assert evaluate.head_to_head("tie", "B") == "tie"


def test_statistics():
    assert evaluate.holm([0.01, 0.04, 0.03]).tolist() == pytest.approx([0.03, 0.06, 0.06])
    assert evaluate.sign_flip_p([0, 0, 0]) == 1.0
    assert evaluate.sign_flip_p([1.0] * 12) < 0.001 and evaluate.sign_flip_p([1, -1] * 6) > 0.9
    low, high = evaluate.bootstrap([2.0] * 10)
    assert low == high == 2.0


@pytest.fixture
def evaluation(tmp_path, monkeypatch):
    """One question, each method's list, and Claude's (made-up) answers, in a temporary eval/ folder."""
    monkeypatch.setattr(evaluate, "EVAL", tmp_path)
    monkeypatch.setattr(evaluate, "QUESTIONS", tmp_path / "questions.jsonl")
    monkeypatch.setattr(recommend.Recommender, "load", classmethod(lambda cls, *a: cls(FakeSearch(ROWS, VECTORS))))
    question = {"id": "allergy-01", "shopper": "allergy", "split": "practice", "code": "ref",
                "product": "Honey Oat Cereal (Brand)", "category": "en:breakfast-cereals",
                "rows": [asdict(NO_PEANUTS), asdict(LESS_SUGAR)]}
    (tmp_path / "questions.jsonl").write_text(json.dumps(question) + "\n")
    lists = {"ours": ["low", "store", "mid"], "most_similar": ["store", "high"], "best_numbers": ["low", "mid"],
             "store_search": ["pb", "store"]}
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "practice.json").write_text(json.dumps({"data": "v1", "questions": "x", "runs": {
        "allergy-01": {"lists": lists, "seconds": {n: 0.1 for n in lists}, "notes": [], "eligible": 5,
                       "category_size": 7}}}))
    marks = {"low": (2, "no"), "store": (2, "no"), "mid": (1, "no"), "high": (2, "no"), "pb": (2, "yes")}
    lines = [{"key": f"m{c}", "kind": "mark", "qid": "allergy-01", "code": c, "role": "result",
              "answer": {"swap": s, "must": m, "quote": "", "reason": ""}, "cost": 0.01} for c, (s, m) in marks.items()]
    lines += [{"key": "t1", "kind": "mark", "qid": "allergy-01", "code": "soda", "role": "trick-far",
               "answer": {"swap": 0, "must": "no", "quote": "", "reason": ""}, "cost": 0.01},
              {"key": "t2", "kind": "mark", "qid": "allergy-01", "code": "dup", "role": "trick-same",
               "answer": {"swap": 1, "must": "no", "quote": "", "reason": ""}, "cost": 0.01}]
    picks = {("ours", "most_similar"): "A", ("most_similar", "ours"): "B",  # ours both times: a win
             ("ours", "best_numbers"): "A", ("best_numbers", "ours"): "A",  # whichever came first: a tie
             ("ours", "store_search"): "B", ("store_search", "ours"): "A"}  # theirs both times: a loss
    lines += [{"key": f"d{a}{b}", "kind": "duel", "qid": "allergy-01", "a": a, "b": b,
               "answer": {"choice": c, "reason": ""}, "cost": 0.01} for (a, b), c in picks.items()]
    (tmp_path / "answers").mkdir()
    (tmp_path / "answers" / "practice.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    return tmp_path


def test_a_good_swap_needs_a_real_swap_no_broken_must_and_every_should(evaluation):
    rec = recommend.Recommender.load()
    question = evaluate.load_questions("practice")[0]
    marks = {("allergy-01", "low"): {"swap": 2, "must": "no"}, ("allergy-01", "high"): {"swap": 2, "must": "no"},
             ("allergy-01", "pb"): {"swap": 2, "must": "yes"}}
    assert evaluate.product_marks(rec, question, "low", marks)["good"]  # 5 g sugar against 30 g
    assert not evaluate.product_marks(rec, question, "high", marks)["good"]  # 40 g: the should isn't met
    peanut = evaluate.product_marks(rec, question, "pb", marks)
    assert not peanut["good"] and not peanut["musts_ok"] and peanut["claude_says_broken"]
    assert not evaluate.product_marks(rec, question, "store", marks)["marked"]


def test_score_writes_the_tables(evaluation):
    evaluate.score("practice")
    text = (evaluation / "results_practice.md").read_text()
    assert "| Ours | 2.00 |" in text  # low and store are good swaps
    assert "| Most similar | 1.00 |" in text and "| Best numbers | 1.00 |" in text and "| Store search | 1.00 |" in text
    assert "| Store search | 1.00 | 1.00 to 1.00 | 2.00 | 2.00 | 1 / 1 |" in text  # pb breaks the must, both ways
    assert "| Most similar | 1 | 0 | 0 |" in text  # a win
    assert "| Best numbers | 0 | 1 | 0 | 1 of 1 |" in text  # a tie, from picking the first list both times
    assert "| Store search | 0 | 0 | 1 |" in text  # a loss
    assert "| a product from an unrelated part of the shop | not a swap | 1 of 1 |" in text
    assert "| your own product under another record | a real swap | 0 of 1 |" in text


def test_the_final_run_refuses_to_start_when_something_changed_since_the_lock(tmp_path, monkeypatch):
    for name, path in {"EVAL": tmp_path, "QUESTIONS": tmp_path / "questions.jsonl", "LOCK": tmp_path / "lock.json",
                       "SNAPSHOT": tmp_path / "data-snapshot.json"}.items():
        monkeypatch.setattr(evaluate, name, path)
    (tmp_path / "questions.jsonl").write_text("{}\n")
    (tmp_path / "data-snapshot.json").write_text("{}\n")
    with pytest.raises(SystemExit, match="lock"):
        evaluate.check_lock()
    evaluate.lock()
    evaluate.check_lock()  # nothing changed
    (tmp_path / "questions.jsonl").write_text('{"changed": true}\n')
    with pytest.raises(SystemExit, match="questions"):
        evaluate.check_lock()
    assert np.isfinite(len(json.loads((tmp_path / "lock.json").read_text())["code"]))
