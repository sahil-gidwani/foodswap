import numpy as np
import pandas as pd
import pytest

from foodswap.constraints import check, counts
from foodswap.schema import Constraint, Verdict

FAIL, PASS, UNKNOWN = int(Verdict.FAIL), int(Verdict.PASS), int(Verdict.UNKNOWN)


def products(*rows):
    defaults = {"ingredients_text": "oats, sugar", "ingredient_tags": [], "ingredients_check": "ok",
                "allergen_peanuts": PASS, "allergen_peanuts_sources": "", "sugars": 5.0, "sodium": 0.2}
    return pd.DataFrame([{**defaults, **row} for row in rows])


def test_allergen_verdicts_come_from_the_build():
    df = products({"allergen_peanuts": PASS},
                  {"allergen_peanuts": FAIL, "allergen_peanuts_sources": "allergen list+ingredient text"},
                  {"allergen_peanuts": UNKNOWN, "ingredients_check": "no_ingredients"},
                  {"allergen_peanuts": UNKNOWN, "allergen_peanuts_sources": "name"})
    result = check(df, [Constraint("allergen", "peanuts")])
    assert result.eligible.tolist() == [True, False, False, False]
    assert result.reason[0] is None
    assert "allergen list" in result.reason[1]
    assert "no English ingredient list" in result.reason[2]
    assert "name" in result.reason[3]


def test_ingredient_found_by_tag_or_text_fails():
    df = products({"ingredient_tags": ["en:gelatin"]},
                  {"ingredients_text": "sugar, GELATINE, citric acid"},
                  {"ingredients_text": "sugar, pectin"})
    assert check(df, [Constraint("ingredient", "gelatin")]).eligible.tolist() == [False, False, True]


def test_ingredient_without_a_usable_list_is_unknown_not_pass():
    df = products({"ingredients_text": None, "ingredients_check": "no_ingredients"})
    result = check(df, [Constraint("ingredient", "palm oil")])
    assert not result.eligible[0]
    assert result["no palm oil"][0] == UNKNOWN


def test_free_from_claims_are_not_ingredients():
    df = products({"ingredients_text": "oats, sugar (gelatin-free)"})
    assert check(df, [Constraint("ingredient", "gelatin")]).eligible[0]


def test_numeric_limits_and_missing_values():
    df = products({"sugars": 8.0}, {"sugars": 8.1}, {"sugars": np.nan})
    result = check(df, [Constraint("max", "sugars", 8.0)])
    assert result.eligible.tolist() == [True, False, False]
    assert result["sugar ≤ 8 g"].tolist() == [PASS, FAIL, UNKNOWN]
    assert "over the limit" in result.reason[1]
    assert "not reported" in result.reason[2]


def test_minimum_limit():
    df = products({"proteins": 12.0}, {"proteins": 3.0})
    assert check(df, [Constraint("min", "proteins", 10.0)]).eligible.tolist() == [True, False]


def test_a_nutrient_the_corpus_lacks_is_unknown():
    result = check(products({}), [Constraint("max", "added_sugars", 5.0)])
    assert not result.eligible[0]


def test_sodium_limits_are_shown_in_milligrams():
    result = check(products({"sodium": 0.3}), [Constraint("max", "sodium", 0.14)])
    assert result.reason[0] == "sodium 300 mg is over the limit of 140 mg"


def test_every_constraint_must_pass_and_fail_reasons_come_first():
    df = products({"sugars": np.nan, "allergen_peanuts": FAIL, "allergen_peanuts_sources": "allergen list"})
    result = check(df, [Constraint("max", "sugars", 8.0), Constraint("allergen", "peanuts")])
    assert not result.eligible[0]
    assert result.reason[0].startswith("contains peanuts")


def test_unknown_can_be_allowed_only_explicitly():
    df = products({"sugars": np.nan}, {"sugars": 20.0})
    hard = [Constraint("max", "sugars", 8.0)]
    assert check(df, hard).eligible.tolist() == [False, False]
    assert check(df, hard, unknown_ok=True).eligible.tolist() == [True, False]  # FAIL still fails


def test_no_constraints_means_everything_is_eligible():
    assert check(products({}, {}), []).eligible.all()


def test_counts():
    df = products({"sugars": 1.0}, {"sugars": 20.0}, {"sugars": np.nan})
    hard = [Constraint("max", "sugars", 8.0)]
    assert counts(check(df, hard), hard) == {"sugar ≤ 8 g": {"fail": 1, "unknown": 1, "pass": 1}}


def test_unknown_constraint_kinds_are_rejected():
    with pytest.raises(ValueError):
        check(products({}), [Constraint("ingredient", "msg")])


def test_calorie_limits_are_shown_in_kcal():
    result = check(products({"energy_kcal": 250.0}), [Constraint("max", "energy_kcal", 200.0)])
    assert result.reason[0] == "calories 250 kcal is over the limit of 200 kcal"


def test_unknown_constraint_kind_is_rejected():
    with pytest.raises(ValueError):
        check(products({}), [Constraint("between", "sugars", 5.0)])


def test_ingredient_matches_run_together_words_and_e_numbers():
    df = products({"ingredients_text": "water, acesulfamepotassium"},
                  {"ingredient_tags": ["en:e407"]},
                  {"ingredients_text": "palm kernel oil, sugar"})
    assert not check(df.iloc[[0]], [Constraint("ingredient", "artificial sweeteners")]).eligible[0]
    assert not check(df.iloc[[1]], [Constraint("ingredient", "carrageenan")]).eligible.iloc[0]
    assert not check(df.iloc[[2]], [Constraint("ingredient", "palm oil")]).eligible.iloc[0]
