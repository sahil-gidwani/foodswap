import numpy as np
import pandas as pd
import pytest

from foodswap.constraints import (check, counts, describe, ingredient_names, ingredient_vocabulary, margin, sentence,
                                  verdict)
from foodswap.schema import Requirement, Verdict

FAIL, PASS, UNKNOWN = int(Verdict.FAIL), int(Verdict.PASS), int(Verdict.UNKNOWN)
REFERENCE = pd.Series({"sugars": 5.0, "proteins": 10.0, "sodium": 0.4, "fiber": np.nan, "energy_kcal": 380.0})


def products(*rows):
    defaults = {"ingredients_text": "oats, sugar", "ingredient_tags": ["en:oat", "en:cereal", "en:sugar"],
                "ingredients_check": "ok", "analysis_tags": [], "allergen_peanuts": PASS,
                "allergen_peanuts_sources": "", "sugars": 5.0, "sodium": 0.2}
    return pd.DataFrame([{**defaults, **row} for row in rows])


def allergen(name="peanuts", must=True):
    return Requirement("allergen", name, "absent", must=must)


def ingredient(tag, how="absent", label=""):
    return Requirement("ingredient", tag, how, label=label)


def nutrient(target, how, amount=None, by=0.0, must=True):
    return Requirement("nutrient", target, how, amount=amount, by=by, must=must)


# ---------------------------------------------------------------- allergens

def test_allergen_verdicts_come_from_the_build():
    df = products({"allergen_peanuts": PASS},
                  {"allergen_peanuts": FAIL, "allergen_peanuts_sources": "allergen list+ingredient text"},
                  {"allergen_peanuts": UNKNOWN, "ingredients_check": "no_ingredients"},
                  {"allergen_peanuts": UNKNOWN, "allergen_peanuts_sources": "name"})
    result = check(df, [allergen()])
    assert result.eligible.tolist() == [True, False, False, False]
    assert result.reason[0] is None
    assert result.reason[1] == "contains peanuts (allergen list, ingredient text)"
    assert result.reason[2] == "can't verify peanuts (no English ingredient list)"
    assert "name mentions it" in result.reason[3]


# ---------------------------------------------------------------- ingredients

def test_an_ingredient_is_found_by_tag_or_by_text():
    df = products({"ingredient_tags": ["en:e428"]},
                  {"ingredients_text": "sugar, GELATINE, citric acid", "ingredient_tags": []},
                  {"ingredients_text": "sugar, pectin", "ingredient_tags": ["en:sugar"]})
    row = ingredient("en:e428", label="gelatine (E428)")
    assert check(df, [row]).eligible.tolist() == [False, False, True]
    assert check(df, [row]).reason[0] == "contains gelatine (E428) (ingredient list)"


def test_a_group_tag_finds_every_member_filed_under_it():
    # Open Food Facts lists every parent group with each ingredient: palm kernel oil carries palm oil and fat.
    df = products({"ingredient_tags": ["en:palm-kernel-oil", "en:palm-oil-and-fat", "en:vegetable-oil-and-fat"]})
    assert not check(df, [ingredient("en:palm-oil-and-fat", label="palm oil and fat")]).eligible[0]


def test_not_in_it_needs_a_usable_list_and_in_it_fails_only_with_one():
    df = products({"ingredients_text": None, "ingredient_tags": [], "ingredients_check": "no_ingredients"},
                  {"ingredient_tags": ["en:oat"]}, {"ingredient_tags": ["en:rice"], "ingredients_text": "rice"})
    absent = check(df, [ingredient("en:oat")])
    assert absent["no oat"].tolist() == [UNKNOWN, FAIL, PASS]
    present = check(df, [ingredient("en:oat", "present")])
    assert present["contains oat"].tolist() == [UNKNOWN, PASS, FAIL]
    assert present.reason[0] == "can't tell whether it contains oat (no English ingredient list)"
    assert present.reason[2] == "doesn't contain oat (ingredient list checked)"


def test_an_unnamed_flour_cant_be_shown_gluten_free():
    df = products({"ingredients_text": "unbleached-unbromated flour, water, salt", "allergen_gluten": PASS},
                  {"ingredients_text": "rice flour, water", "allergen_gluten": PASS})
    result = check(df, [allergen("gluten")])
    assert result.eligible.tolist() == [False, True]
    assert result.reason[0] == "can't verify gluten (a flour whose grain isn't named)"


@pytest.mark.parametrize("tag, text", [
    ("en:high-fructose-corn-syrup", "sugars (glucose-fructose, sugar), water"),  # the Canadian name
    ("en:high-fructose-corn-syrup", "High fructose corn, syrup, vinegar"),  # a typo splits off "syrup"
    ("en:palm-oil-and-fat", "flour, palm oil shortening, sugar"),
    ("en:palm-oil-and-fat", "water, palm fruit oil, palm kernel oil"),  # palm kernel oil has its own taxonomy branch
    ("en:artificial-flavouring", "sugar, artificial and natural flavors, pectin"),
    ("en:artificial-flavouring", "sugar, artificial flavors"),  # US spelling
])
def test_other_names_labels_use_are_found(tag, text):
    assert check(products({"ingredients_text": text, "ingredient_tags": []}), [ingredient(tag)]).eligible.tolist() == [False]


@pytest.mark.parametrize("tag, text", [("en:high-fructose-corn-syrup", "sugar, glucose, fructose"),
                                       ("en:palm-oil-and-fat", "coconut palm sugar, hearts of palm"),
                                       ("en:artificial-flavouring", "natural flavors, sugar")])
def test_lookalikes_of_those_names_are_not(tag, text):
    assert check(products({"ingredients_text": text, "ingredient_tags": []}), [ingredient(tag)]).eligible.tolist() == [True]


def test_free_from_claims_are_not_ingredients():
    df = products({"ingredients_text": "oats, sugar (gelatin-free)", "ingredient_tags": ["en:oat"]})
    assert check(df, [ingredient("en:gelatin")]).eligible[0]


# ---------------------------------------------------------------- diets

def test_diets_use_open_food_facts_analysis_and_unclear_is_unknown():
    df = products({"analysis_tags": ["en:vegan", "en:vegetarian"]}, {"analysis_tags": ["en:non-vegan"]},
                  {"analysis_tags": ["en:maybe-vegan"]}, {"analysis_tags": []})
    result = check(df, [Requirement("diet", "vegan", "yes")])
    assert result["vegan"].tolist() == [PASS, FAIL, UNKNOWN, UNKNOWN]
    assert result.reason[1] == "not vegan (Open Food Facts' ingredient analysis)"


def test_a_record_declaring_an_animal_allergen_cant_be_shown_vegan():
    df = products({"analysis_tags": ["en:vegan", "en:vegetarian"], "allergen_tags": ["en:milk"]},
                  {"analysis_tags": ["en:vegan", "en:vegetarian"], "allergen_tags": ["en:peanuts"], "trace_tags": ["en:milk"]})
    vegan = check(df, [Requirement("diet", "vegan", "yes")])
    assert vegan["vegan"].tolist() == [UNKNOWN, PASS]  # "may contain milk" doesn't count
    assert vegan.reason[0] == "can't verify vegan (the record declares milk)"
    assert check(df, [Requirement("diet", "vegetarian", "yes")]).eligible.tolist() == [True, True]


# ---------------------------------------------------------------- nutrients

def test_less_and_more_mean_clearly_less_or_more():
    # Your product has 5.0 g sugar: within 10% or half a gram is "about the same", not "less".
    df = products({"sugars": 4.6}, {"sugars": 4.4}, {"sugars": 5.0}, {"sugars": 6.0}, {"sugars": np.nan})
    less = check(df, [nutrient("sugars", "less")], REFERENCE)["less sugar than yours"]
    assert less.tolist() == [FAIL, PASS, FAIL, FAIL, UNKNOWN]
    same = check(df, [nutrient("sugars", "same")], REFERENCE)["about the same sugar as yours"]
    assert same.tolist() == [PASS, FAIL, PASS, FAIL, UNKNOWN]
    more = check(df, [nutrient("sugars", "more")], REFERENCE)["more sugar than yours"]
    assert more.tolist() == [FAIL, FAIL, FAIL, PASS, UNKNOWN]


def test_at_least_25_percent():
    df = products({"sugars": 4.0}, {"sugars": 3.75}, {"sugars": 3.0})
    result = check(df, [nutrient("sugars", "less", by=0.25)], REFERENCE)
    assert result["at least 25% less sugar than yours"].tolist() == [FAIL, PASS, PASS]


def test_the_band_follows_label_rounding_for_small_amounts():
    assert margin("sugars", 0.0) == 0.5 and margin("sugars", 20.0) == pytest.approx(2.0)
    assert margin("sodium", 0.0) == 0.005 and margin("energy_kcal", 10.0) == 5.0
    # Nothing can be clearly less than 0 g: 0.3 g is about the same.
    df = products({"sugars": 0.0}, {"sugars": 0.3})
    zero = pd.Series({"sugars": 0.0})
    assert check(df, [nutrient("sugars", "less")], zero).eligible.tolist() == [False, False]
    assert check(df, [nutrient("sugars", "same")], zero).eligible.tolist() == [True, True]


def test_amounts_are_hard_numbers_and_about_has_the_band():
    df = products({"sugars": 8.0}, {"sugars": 8.1}, {"sugars": np.nan})
    result = check(df, [nutrient("sugars", "at_most", 8.0)])
    assert result["sugar ≤ 8 g"].tolist() == [PASS, FAIL, UNKNOWN]
    assert result.reason[1] == "over your sugar limit (8.1 g, limit 8 g)"
    assert result.reason[2] == "can't verify sugar (not reported)"
    assert check(products({"proteins": 12.0}, {"proteins": 3.0}),
                 [nutrient("proteins", "at_least", 10.0)]).eligible.tolist() == [True, False]
    assert check(df, [nutrient("sugars", "about", 7.5)]).eligible.tolist() == [True, True, False]


def test_milligram_and_calorie_amounts_read_naturally():
    assert check(products({"sodium": 0.3}), [nutrient("sodium", "at_most", 0.14)]).reason[0] == (
        "over your sodium limit (300 mg, limit 140 mg)")
    assert describe(nutrient("energy_kcal", "less")) == "fewer calories than yours"
    assert describe(nutrient("energy_kcal", "at_most", 200.0)) == "calories ≤ 200 kcal"


def test_comparing_with_a_value_your_product_lacks_is_refused():
    with pytest.raises(ValueError):
        check(products({}), [nutrient("fiber", "more")], REFERENCE)


def test_a_nutrient_the_corpus_lacks_is_unknown():
    assert not check(products({}), [nutrient("added_sugars", "at_most", 5.0)]).eligible[0]


# ---------------------------------------------------------------- musts and shoulds

def test_musts_decide_eligibility_and_shoulds_only_count_misses():
    df = products({"sugars": 3.0}, {"sugars": 9.0}, {"sugars": 3.0, "allergen_peanuts": FAIL})
    rows = [allergen(), nutrient("sugars", "less", must=False)]
    result = check(df, rows, REFERENCE)
    assert result.eligible.tolist() == [True, True, False]
    assert result.missed.tolist() == [0, 1, 0]
    assert result.reason.tolist()[:2] == [None, None]  # a missed should is not a reason to leave a product out


def test_fail_reasons_come_before_unknown_ones():
    df = products({"sugars": np.nan, "allergen_peanuts": FAIL, "allergen_peanuts_sources": "allergen list"})
    result = check(df, [nutrient("sugars", "at_most", 8.0), allergen()])
    assert result.reason[0].startswith("contains peanuts")


def test_no_rows_means_everything_is_eligible():
    result = check(products({}, {}), [])
    assert result.eligible.all() and (result.missed == 0).all()


def test_counts_cover_every_row():
    df = products({"sugars": 1.0}, {"sugars": 20.0}, {"sugars": np.nan})
    rows = [nutrient("sugars", "at_most", 8.0), nutrient("sugars", "less", must=False)]
    assert counts(check(df, rows, REFERENCE), rows) == {
        "sugar ≤ 8 g": {"pass": 1, "fail": 1, "unknown": 1},
        "less sugar than yours": {"pass": 1, "fail": 1, "unknown": 1},
    }


def test_unknown_kinds_and_ways_are_rejected():
    with pytest.raises(ValueError):
        check(products({}), [Requirement("label", "organic", "yes")])
    with pytest.raises(ValueError):
        check(products({}), [nutrient("sugars", "between", 5.0)])


def test_one_product_at_a_time():
    product = products({"allergen_peanuts": FAIL, "allergen_peanuts_sources": "may contain"}).iloc[0]
    assert verdict(product, allergen()) == (FAIL, "contains peanuts (may contain)")


# ---------------------------------------------------------------- words and choices

def test_descriptions_and_the_keyword_sentence():
    rows = [allergen("soybeans"), nutrient("sugars", "less"), nutrient("proteins", "more", by=0.25),
            ingredient("en:palm-oil", label="palm oil"), ingredient("en:oat", "present"),
            Requirement("diet", "vegan", "yes"), nutrient("fiber", "same")]
    assert [describe(r) for r in rows] == ["no soy", "less sugar than yours", "at least 25% more protein than yours",
                                           "no palm oil", "contains oat", "vegan", "about the same fiber as yours"]
    assert sentence(rows[:3]) == "no soy, less sugar, at least 25% more protein"


def test_ingredient_choices_come_from_the_data_with_taxonomy_names():
    df = products(*[{"ingredient_tags": ["en:oat", "en:e428"]}] * 6, {"ingredient_tags": ["en:rare"]})
    names = ingredient_names({"en:oat": {"name": {"en": "oat"}}},
                             {"en:e428": {"name": {"en": "E428 - Gelatine"}}})
    assert names == {"en:oat": "oat", "en:e428": "gelatine (E428)"}
    vocabulary = ingredient_vocabulary(df, names, min_products=5)
    assert vocabulary == {"en:oat": ("oat", 6), "en:e428": ("gelatine (E428)", 6)}  # rare tags are left out
