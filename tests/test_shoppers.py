import random

import pandas as pd

from foodswap import shoppers
from foodswap.recommend import Recommender
from foodswap.schema import Verdict
from tests.test_recommend import ROWS, VECTORS, FakeSearch, product

POPULATION = pd.DataFrame({"sugars": [1.0, 5.0, 10.0, 20.0], "saturated_fat": [0.5, 1, 2, 3],
                           "sodium": [0.1, 0.2, 0.3, 0.4], "fiber": [1.0, 2.0, 3.0, 4.0], "proteins": [2.0, 4, 8, 12]})


def reference(**values):
    row = product("ref", "Honey Oat Cereal", 30.0, family=0)
    row.update({"saturated_fat": 3.0, "fiber": 1.0, "proteins": 2.0, "sodium": 0.4,
                "ingredient_tags": ["en:oat", "en:palm-oil-and-fat", "en:e955"], **values})
    return pd.Series(row)


def test_the_health_fan_asks_about_nutrients_where_the_product_is_worse_than_its_category():
    for seed in range(20):
        rows = shoppers.health(reference(), POPULATION, {}, random.Random(seed))
        assert 1 <= len(rows) <= 2 and not any(r.must for r in rows)
        for row in rows:
            assert (row.how, row.target) in {("less", "sugars"), ("less", "saturated_fat"), ("less", "sodium"),
                                             ("more", "fiber"), ("more", "proteins")}
            assert row.by in (0.0, 0.25)
    nothing_to_improve = reference(sugars=0.0, saturated_fat=0.0, sodium=0.0, fiber=9.0, proteins=20.0)
    assert shoppers.health(nothing_to_improve, POPULATION, {}, random.Random(0)) is None


def test_the_allergy_parent_excludes_allergens_and_keeps_the_sugar():
    contains_peanuts = reference(allergen_peanuts=int(Verdict.FAIL))
    seen = set()
    for seed in range(40):
        rows = shoppers.allergy(contains_peanuts, POPULATION, {}, random.Random(seed))
        assert all(r.must for r in rows if r.kind == "allergen") and rows[-1].how == "same"
        seen.update(r.target for r in rows if r.kind == "allergen")
    assert "peanuts" in seen and len(seen) > 2  # sometimes what the product contains, sometimes something else


def test_the_clean_label_shopper_avoids_only_what_the_product_contains():
    names = {"en:palm-oil-and-fat": "palm oil and fat", "en:e955": "sucralose (E955)"}
    for seed in range(10):
        rows = shoppers.clean(reference(), POPULATION, names, random.Random(seed))
        assert {r.target for r in rows} <= {"en:palm-oil-and-fat", "en:e955"}
        assert all(r.must and r.how == "absent" and r.label == names[r.target] for r in rows)
    assert shoppers.clean(reference(ingredient_tags=["en:oat"]), POPULATION, names, random.Random(0)) is None


def test_the_label_reader_takes_targets_from_the_category():
    rows = shoppers.numbers(reference(), POPULATION, {}, random.Random(0))
    assert rows[0].how == "at_most" and rows[0].amount == 4.5  # the 30th percentile, 4.6 g, to the half gram
    assert all(r.must for r in rows)


def test_questions_are_reproducible_and_spread_out(monkeypatch):
    monkeypatch.setattr(shoppers, "PRACTICE", 1)
    monkeypatch.setattr(shoppers, "FINAL", 1)
    complete = [dict(row, fat=1.0, saturated_fat=0.5, energy_kcal=380.0) for row in ROWS]
    rec = Recommender(FakeSearch(complete, VECTORS))
    first, second = shoppers.make_questions(rec), shoppers.make_questions(rec)
    assert first
    assert first == second  # the same seed always writes the same questions
    assert len({q["code"] for q in first}) == len(first)  # every question is about a different product
    for q in first:
        assert q["shopper"] in shoppers.SHOPPERS and q["split"] in ("practice", "final")
