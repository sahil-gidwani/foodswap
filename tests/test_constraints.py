"""Safety tests for the hard constraints: missing data must never make a product eligible."""

import math

import pytest
from conftest import frame, row

from foodswap.constraints import check
from foodswap.parse import parse


def reason(text, unknown_ok=False, **product):
    return check(frame(row(**product)), parse(text), unknown_ok=unknown_ok).reason.iloc[0]


def eligible(text, **product):
    return check(frame(row(**product)), parse(text)).eligible.iloc[0]


# ---------- allergens: FAIL, UNKNOWN, PASS ----------

def test_declared_allergen_fails():
    assert reason("no peanuts", allergen_tags=["en:peanuts"]).startswith("fails peanuts")


def test_may_contain_fails():
    assert reason("no peanuts", trace_tags=["en:peanuts"]).startswith("fails peanuts")


def test_allergen_in_ingredient_text_fails():
    assert reason("no milk", ingredients_text="oats, sugar, whey").startswith("fails milk")


def test_clean_record_passes():
    assert reason("no peanuts") is None


@pytest.mark.parametrize("product", [
    {"ingredients_text": None},
    {"ingredients_text": ""},
    {"ingredients_n": 0},
    {"unknown_ingredients_n": math.nan},
    {"ingredients_n": 10, "unknown_ingredients_n": 5},  # half the list unrecognized
])
def test_missing_ingredient_information_is_unknown_and_left_out(product):
    assert reason("no peanuts", **product).startswith("unknown peanuts")
    assert not eligible("no peanuts", **product)


def test_unknown_is_only_allowed_for_the_u1_check():
    assert reason("no peanuts", unknown_ok=True, ingredients_text=None) is None
    # A declared allergen still fails even when UNKNOWN is allowed.
    assert reason("no peanuts", unknown_ok=True, allergen_tags=["en:peanuts"]).startswith("fails")


def test_nuts_rejects_a_peanut_only_product():
    assert reason("no nuts", ingredients_text="roasted peanuts, salt").startswith("fails peanuts")


def test_nuts_rejects_a_tree_nut_trace():
    assert reason("no nuts", trace_tags=["en:nuts"]).startswith("fails tree nuts")


def test_dairy_means_milk():
    assert reason("dairy free", allergen_tags=["en:milk"]).startswith("fails milk")


# ---------- ingredient exclusions ----------

def test_palm_oil_with_no_ingredient_text_is_unknown():
    assert reason("without palm oil", ingredients_text=None, ingredient_tags=[]).startswith("unknown palm oil")


def test_palm_oil_in_text_or_tags_is_rejected():
    assert reason("without palm oil", ingredients_text="rice, palm kernel oil") == "contains palm oil"
    assert reason("without palm oil", ingredient_tags=["en:palm-oil"]) == "contains palm oil"


def test_palm_oil_absent_passes():
    assert reason("without palm oil") is None


# ---------- numeric limits ----------

@pytest.mark.parametrize("text, nutrient", [
    ("under 5 g sugar", "sugars"),
    ("at least 10 g protein", "proteins"),
    ("less than 140 mg sodium", "sodium"),
    ("no sugar", "sugars"),
])
def test_a_missing_value_under_a_limit_is_left_out(text, nutrient):
    assert reason(text, **{nutrient: math.nan}).startswith("unknown")
    assert not eligible(text, **{nutrient: math.nan})


def test_limits_compare_against_the_value():
    assert reason("under 5 g sugar", sugars=5.0) is None  # at the limit passes
    assert reason("under 5 g sugar", sugars=5.1) is not None
    assert reason("at least 10 g protein", proteins=8.0) is not None
    assert reason("at least 10 g protein", proteins=12.0) is None


def test_no_sugar_uses_the_free_threshold():
    assert reason("no sugar", sugars=0.4) is None
    assert reason("no sugar", sugars=0.6) is not None


def test_every_requirement_must_pass():
    products = frame(
        row(code="a"),
        row(code="b", allergen_tags=["en:peanuts"]),
        row(code="c", sugars=9.0),
        row(code="d", ingredients_text=None),
    )
    verdicts = check(products, parse("no peanuts, under 5 g sugar"))
    assert list(verdicts.eligible) == [False, False, False, False]  # "a" has 10 g sugar
    verdicts = check(products.assign(sugars=[4.0, 4.0, 9.0, 4.0]), parse("no peanuts, under 5 g sugar"))
    assert list(verdicts.eligible) == [True, False, False, False]
