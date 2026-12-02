"""The whole pipeline on a tiny hand-made corpus, with a stand-in for search.Search."""

import numpy as np
import pandas as pd
import pytest

from foodswap.allergens import ALLERGENS
from foodswap.recommend import Recommender, key
from foodswap.schema import Requirement, Verdict

CEREALS = ["en:foods", "en:breakfast-cereals"]
SODAS = ["en:foods", "en:beverages", "en:sodas"]


def product(code, name, sugars, family, categories=CEREALS, peanuts=Verdict.PASS, proteins=5.0, check="ok",
            brand="Brand", scans=10, fiber=2.0):
    row = {
        "code": code, "name": name, "brand": brand, "generic_name": None, "ingredients_text": "oats, sugar",
        "category": categories[-1], "comparison_category": categories[-1], "categories": categories,
        "family_id": family, "scans": scans, "basis": "g", "ingredient_tags": [], "ingredients_check": check,
        "analysis_tags": [], "sugars": sugars, "proteins": proteins, "sodium": 0.3, "fiber": fiber,
    }
    for allergen in ALLERGENS:
        row[f"allergen_{allergen}"] = int(Verdict.PASS)
        row[f"allergen_{allergen}_sources"] = ""
    row["allergen_peanuts"] = int(peanuts)
    if peanuts == Verdict.FAIL:
        row["allergen_peanuts_sources"] = "allergen list"
    return row


class FakeSearch:
    """Keyword search matches words in the name; every product has a one-hot-ish embedding."""

    def __init__(self, rows, vectors):
        self.products = pd.DataFrame(rows)
        self.vectors = np.array(vectors, dtype=float)
        self.vectors /= np.linalg.norm(self.vectors, axis=1, keepdims=True)

    def keyword_scores(self, text):
        words = set(text.lower().split())
        return np.array([len(words & set(n.lower().split())) for n in self.products.name], dtype=float)

    name_scores = keyword_scores

    def dense_scores(self, text):
        return self.vectors @ self.vectors[0]


ROWS = [
    product("ref", "Honey Oat Cereal", 30.0, family=0, scans=50),
    product("ref2", "Honey Oat Cereal 2 lb", 30.0, family=0),  # the reference in another pack size
    product("dup", "Honey Oat Cereal", 28.0, family=7),  # the reference entered again, with other numbers
    product("store", "Honey Oat Cereal", 12.0, family=8, brand="Store"),  # another brand's copy: a substitute
    product("pb", "Peanut Butter Oat Cereal", 8.0, family=1, peanuts=Verdict.FAIL),
    product("unk", "Mystery Oat Cereal", 4.0, family=2, peanuts=Verdict.UNKNOWN, check="no_ingredients"),
    product("low", "Plain Oat Cereal", 5.0, family=3, proteins=9.0),
    product("low2", "Plain Oat Cereal family size", 5.0, family=3, proteins=9.0),
    product("mid", "Corn Flakes Cereal", 15.0, family=4),
    product("high", "Frosted Oat Cereal", 40.0, family=5),
    product("soda", "Cola", 10.0, family=6, categories=SODAS),
]
VECTORS = [[1, 0.1, 0], [1, 0.1, 0], [1, 0.1, 0], [1, 0.12, 0], [1, 0.3, 0], [1, 0.2, 0], [1, 0.15, 0],
           [1, 0.15, 0], [0.6, 1, 0], [1, 0.5, 0.3], [0, 0, 1]]
PLAIN = {"low", "low2"}  # one product in two pack sizes; either may represent it
NO_PEANUTS = Requirement("allergen", "peanuts", "absent")
LESS_SUGAR = Requirement("nutrient", "sugars", "less", must=False)


@pytest.fixture
def recommender():
    return Recommender(FakeSearch(ROWS, VECTORS))


def test_end_to_end(recommender):
    results = recommender.recommend("ref", [NO_PEANUTS, LESS_SUGAR], k=5)
    codes = results.code.tolist()
    assert "ref" not in codes and "ref2" not in codes and "dup" not in codes  # never your product, in any record
    assert "store" in codes  # another brand's copy is a real substitute
    assert "pb" not in codes and "unk" not in codes  # contains peanuts / can't be verified
    assert "soda" not in codes  # another category
    assert not PLAIN <= set(codes)  # one pack size per product
    assert codes[-1] == "high" and results.missed.tolist() == [0, 0, 0, 1]  # more sugar: after all that have less
    assert results.misses.iloc[-1] == ["less sugar than yours"]
    info = results.attrs
    assert info["eligible"] == 5 and info["everything"] == 4
    assert info["left_out"]["no peanuts"] == {"pass": 5, "fail": 1, "unknown": 1}
    assert info["counts"]["less sugar than yours"] == {"pass": 6, "fail": 1, "unknown": 0}
    assert info["stands"]["less sugar than yours"] == (
        "6 of the 7 products in breakfast cereals that report sugar have clearly less sugar than "
        "Honey Oat Cereal (30 g)")
    assert "peanut" not in info["query"]


def test_every_result_meets_every_must(recommender):
    for rows in ([NO_PEANUTS], [Requirement("nutrient", "sugars", "at_most", 20.0), NO_PEANUTS],
                 [Requirement("nutrient", "proteins", "at_least", 6.0), LESS_SUGAR]):
        results = recommender.recommend("ref", rows, k=10)
        found = recommender.products.set_index("code").loc[results.code]
        for row in rows:
            if row.kind == "allergen":
                assert (found[f"allergen_{row.target}"] == Verdict.PASS).all()
            elif row.how == "at_most":
                assert (found[row.target] <= row.amount).all()
            elif row.how == "at_least":
                assert (found[row.target] >= row.amount).all()


def test_amounts_are_hard_when_they_are_musts(recommender):
    results = recommender.recommend("ref", [Requirement("nutrient", "sugars", "at_most", 10.0)], k=10)
    codes = set(results.code)
    # No peanut exclusion was asked for, so pb and unk count; only the sugar value matters.
    assert len(codes & PLAIN) == 1 and codes - PLAIN == {"pb", "unk"}


def test_nothing_clearly_less_asks_for_the_same_and_says_so():
    rows = [product("ref", "Zero Cola", 0.0, 0, categories=SODAS), product("a", "Lemon Cola", 0.0, 1, categories=SODAS),
            product("b", "Diet Cola", 0.2, 2, categories=SODAS), product("c", "Cola", 10.0, 3, categories=SODAS)]
    rec = Recommender(FakeSearch(rows, [[1, 0, 0], [1, 0.1, 0], [1, 0.2, 0], [1, 0.3, 0]]))
    results = rec.recommend("ref", [LESS_SUGAR], k=3)
    assert results.attrs["notes"] == ["Nothing in sodas has clearly less sugar than Zero Cola (0.0 g), so "
                                      "“less sugar than yours” now asks for about the same instead."]
    applied = results.attrs["applied"][key(LESS_SUGAR)]
    assert applied.how == "same" and not applied.must
    assert set(results.code[:2]) == {"a", "b"} and results.missed.tolist() == [0, 0, 1]
    assert any("about the same as Zero Cola" in text for _, text in results.lines.iloc[0])


def test_25_percent_falls_back_to_clearly_less_first():
    # 8.5 g is clearly less than 10 g, but not 25% less.
    row = Requirement("nutrient", "sugars", "less", by=0.25, must=False)
    rows = [product("ref", "Honey Oat Cereal", 10.0, 0)] + [product(c, n, 8.5, f) for c, n, f in
                                                             [("a", "Oat Rings", 1), ("b", "Oat Puffs", 2)]]
    rec = Recommender(FakeSearch(rows, [[1, 0, 0], [1, 0.1, 0], [1, 0.2, 0]]))
    notes = rec.recommend("ref", [row], k=2).attrs["notes"]
    assert notes and notes[0].endswith("now asks for clearly less instead.")


def test_a_value_your_product_lacks_is_set_aside_and_said(recommender):
    rows = [product("ref", "Honey Oat Cereal", 30.0, 0, fiber=np.nan)] + ROWS[1:]
    rec = Recommender(FakeSearch(rows, VECTORS))
    more_fiber = Requirement("nutrient", "fiber", "more", must=False)
    results = rec.recommend("ref", [more_fiber, NO_PEANUTS], k=3)
    assert results.attrs["applied"][key(more_fiber)] is None
    assert results.attrs["rows"] == [NO_PEANUTS]
    assert "Honey Oat Cereal doesn't report fiber" in results.attrs["notes"][0]


def test_when_nothing_meets_every_must_the_worst_must_is_named(recommender):
    rows = [Requirement("nutrient", "sugars", "at_most", 1.0), NO_PEANUTS]
    results = recommender.recommend("ref", rows, k=5)
    assert results.empty and results.attrs["eligible"] == 0
    assert results.attrs["notes"] == ["No product in breakfast cereals meets every must. “sugar ≤ 1 g” rules out "
                                      "the most: 7 don't meet it and 0 can't be checked. Make it a should to see "
                                      "the closest products."]


def test_repeated_rows_merge_and_a_must_wins(recommender):
    results = recommender.recommend("ref", [Requirement("allergen", "peanuts", "absent", must=False), NO_PEANUTS], k=5)
    assert results.attrs["rows"] == [NO_PEANUTS]


def test_categories_to_look_within_and_widening(recommender):
    assert recommender.category_choices("ref") == [("en:breakfast-cereals", 10), ("en:foods", 11)]
    results = recommender.recommend("ref", [], k=10, category="en:foods")
    assert results.attrs["category"] == "en:foods" and "soda" in results.code.tolist()


def test_unknown_reference_barcode(recommender):
    with pytest.raises(KeyError):
        recommender.recommend("nope", [LESS_SUGAR])


def test_ranking_is_deterministic(recommender):
    first = recommender.recommend("ref", [NO_PEANUTS, LESS_SUGAR], k=10)
    second = recommender.recommend("ref", [NO_PEANUTS, LESS_SUGAR], k=10)
    assert first.code.tolist() == second.code.tolist()


def test_every_result_has_explanation_lines_and_a_link(recommender):
    results = recommender.recommend("ref", [LESS_SUGAR, NO_PEANUTS], k=5)
    for _, row in results.iterrows():
        status, text = row.lines[0]  # musts come first
        assert status == "pass" and "No peanut declared" in text
        assert row.url.endswith(row.code)
        assert row.closeness is not None


def test_why_not_groups_left_out_products_by_reason(recommender):
    why = recommender.recommend("ref", [NO_PEANUTS], k=5).attrs["why_not"]
    assert set(why) == {"contains peanuts", "can't verify peanuts"}
    assert why["contains peanuts"][0]["code"] == "pb"
    assert why["contains peanuts"][0]["line"] == ("fail", "Contains peanuts (allergen list)")
    assert why["can't verify peanuts"][0]["line"][0] == "unknown"


def test_find_by_name_and_by_barcode(recommender):
    assert recommender.find("honey oat").code[0] == "ref"  # the best-known of equal matches
    assert recommender.find("plain oat").code[:2].tolist() == ["low", "low2"]  # then by barcode, on every machine
    assert recommender.find("pb").code.tolist() == ["pb"]
    assert recommender.find("zzz").empty


def test_keyword_baseline_searches_excluded_words_and_shows_what_breaks(recommender):
    rows = recommender.keyword_baseline("ref", [NO_PEANUTS], k=5, text="peanut butter cereal")
    assert rows.code.iloc[0] == "pb"
    assert rows.reason.iloc[0].startswith("contains peanuts")
    assert rows.attrs["violations"] >= 1
    assert not {"ref", "ref2", "dup"} & set(rows.code)
    written = recommender.keyword_baseline("ref", [NO_PEANUTS, LESS_SUGAR], k=5)
    assert len(written) == 5  # the rows written out as words ("no peanuts, less sugar")


def test_mmr_can_be_switched_off(recommender):
    plain = recommender.recommend("ref", [NO_PEANUTS], k=5, mmr_lambda=1.0)
    assert plain.S.is_monotonic_decreasing


def test_mmr_changes_the_pipeline_order(recommender):
    by_score = recommender.recommend("ref", [NO_PEANUTS], k=4, mmr_lambda=1.0).code.tolist()
    diverse = recommender.recommend("ref", [NO_PEANUTS], k=4, mmr_lambda=0.0).code.tolist()
    assert sorted(by_score) == sorted(diverse) and by_score != diverse


def test_command_line(monkeypatch, capsys):
    import sys

    from foodswap import recommend

    monkeypatch.setattr(recommend.Recommender, "load",
                        classmethod(lambda cls, *args: cls(FakeSearch(ROWS, VECTORS))))
    monkeypatch.setattr(sys, "argv", ["recommend", "ref", "--must", "allergen:peanuts:absent",
                                      "--should", "nutrient:sugars:less", "--must", "nutrient:sugars:at_most:20",
                                      "-k", "2"])
    recommend.main()
    out = capsys.readouterr().out
    assert "Your product: Honey Oat Cereal" in out
    assert "no peanuts: 5 meet it, 1 don't, 1 can't be checked" in out
    assert "sugar ≤ 20 g" in out and "Oat Cereal" in out
