import pandas as pd
import pytest

from foodswap.allergens import ALLERGENS, check, ingredient_allergens, unnamed_flour, verdicts
from foodswap.schema import Verdict

# A tiny ingredient taxonomy with the same shape as Open Food Facts': properties sit on a few
# parent nodes and are inherited by everything below them.
TAXONOMY = {
    "en:dairy": {"allergens": {"en": "en:milk"}},
    "en:whey": {"parents": ["en:dairy"]},
    "en:cereal": {},
    "en:wheat": {"parents": ["en:cereal"], "allergens": {"en": "en:gluten"}},
    "en:wheat-flour": {"parents": ["en:wheat"]},
    "en:barley": {"parents": ["en:cereal"], "allergens": {"en": "en:gluten"}},
    "en:oat": {"parents": ["en:cereal"]},
    "en:sugar": {},
}
CARRIED = ingredient_allergens(TAXONOMY)


def product(text="sugar, oats", tags=(), traces=(), ingredients=("en:sugar",), n=2, unknown=0, name="Oat cereal"):
    return {
        "name": name,
        "ingredients_text": text,
        "allergen_tags": list(tags),
        "trace_tags": list(traces),
        "ingredient_tags": list(ingredients),
        "ingredients_n": n,
        "unknown_ingredients_n": unknown,
    }


def verdict(p, allergen):
    return check(p, allergen, CARRIED)[0]


def test_allergens_are_inherited_through_the_taxonomy():
    assert CARRIED["en:whey"] == {"milk"}
    assert CARRIED["en:wheat-flour"] == {"wheat", "gluten"}
    assert CARRIED["en:barley"] == {"gluten"}  # barley is gluten but not wheat
    assert "en:oat" not in CARRIED


@pytest.mark.parametrize(
    "p, source",
    [
        (product(tags=["en:milk"]), "allergen list"),
        (product(traces=["en:milk"]), "may contain"),
        (product(text="sugar, whey powder", ingredients=["en:whey"]), "ingredient"),
        (product(text="sugar, milk powder"), "ingredient text"),
    ],
)
def test_any_source_is_enough_to_fail(p, source):
    v, evidence = check(p, "milk", CARRIED)
    assert v == Verdict.FAIL
    assert source in [s for s, _ in evidence]


def test_clean_record_passes():
    assert verdict(product(), "milk") == Verdict.PASS


@pytest.mark.parametrize(
    "p, reason",
    [
        (product(text=None), "no_ingredients"),
        (product(n=0), "not_parsed"),
        (product(n=10, unknown=5), "low_recognition"),
    ],
)
def test_missing_information_is_unknown_not_pass(p, reason):
    assert check(p, "peanuts", CARRIED) == (Verdict.UNKNOWN, [("missing", reason)])


def test_evidence_beats_missing_information():
    assert verdict(product(text=None, tags=["en:peanuts"]), "peanuts") == Verdict.FAIL


def test_name_mentioning_the_allergen_makes_a_clean_record_unknown():
    # A list cut off before the peanut part, like Reese's cups recorded as "milk chocolate [sugar".
    cut_off = product(text="milk chocolate [sugar", name="Reese's Peanut Butter Cups")
    assert check(cut_off, "peanuts", CARRIED) == (Verdict.UNKNOWN, [("name", "peanut")])


def test_name_free_from_claim_does_not_count():
    assert verdict(product(name="Peanut-Free Granola"), "peanuts") == Verdict.PASS


def test_gluten_tag_counts_as_possible_wheat():
    assert verdict(product(tags=["en:gluten"]), "wheat") == Verdict.FAIL


@pytest.mark.parametrize(
    "allergen, text",
    [
        ("milk", "coconut milk, almondmilk, oat milk"),
        ("milk", "cocoa butter, almond butter, peanut butter, sunflower butter"),
        ("milk", "cream of tartar, coconut cream"),
        ("eggs", "eggplant"),
        ("tree_nuts", "coconut, nutmeg, doughnut, butternut squash, water chestnut"),
        ("tree_nuts", "soy nuts, corn nuts, peanuts"),
        ("wheat", "buckwheat flour, rice flour, mustard flour"),
        ("wheat", "gluten free flour blend (rice flour, tapioca starch)"),
        ("gluten", "maltodextrin, maltose, gluten-free oats"),
        ("peanuts", "made in a peanut free facility"),
        ("soybeans", "soy-free, sunflower lecithin"),
        ("fish", "crustacean shellfish"),
    ],
)
def test_lookalikes_do_not_match(allergen, text):
    assert verdict(product(text=text), allergen) == Verdict.PASS


@pytest.mark.parametrize(
    "allergen, text",
    [
        ("milk", "milkpowder, butterfat"),
        ("milk", "nonfat dry milk"),
        ("milk", "lactalbumin"),
        ("eggs", "preservative: lysozyme"),
        ("fish", "whitefish roe"),
        ("tree_nuts", "pistachionut"),
        ("peanuts", "peanutbutter"),
        ("soybeans", "organic soymilk, soybeanoil"),
        ("sesame", "toasted sesameoil"),
        ("wheat", "flour, sugar, water"),
        ("wheat", "enriched bleached flour (niacin, iron)"),
        ("gluten", "malt vinegar"),
    ],
)
def test_real_mentions_match(allergen, text):
    assert verdict(product(text=text), allergen) == Verdict.FAIL


def test_every_allergen_has_a_tag_or_root():
    for name, spec in ALLERGENS.items():
        assert spec["tags"] or spec.get("root"), name


@pytest.mark.parametrize("text", ["unbleached-unbromated flour, water, salt, yeast", "Wholegrain flour, biga starter",
                                  "water, salt, flour", '<span class="allergen">flour</span>, sugar'])
def test_a_flour_without_its_grain_named_is_unnamed(text):
    assert unnamed_flour(text)


@pytest.mark.parametrize("text", ["brown rice flour, sugar", "whole grain oat flour", "almond flour, coconut flour",
                                  "gluten-free all purpose flour (rice flour, potato starch)", "mustard flour, vinegar",
                                  "flourless chocolate cake", "cauliflower, salt", None])
def test_a_flour_named_after_its_grain_is_not(text):
    assert not unnamed_flour(text)


def test_an_unnamed_flour_turns_a_wheat_or_gluten_pass_into_unknown():
    df = pd.DataFrame({"ingredients_text": ["unbleached flour, water", "rice flour, water", "unbleached flour, water"],
                       "allergen_gluten": [1, 1, 0], "allergen_wheat": [1, 1, 0], "allergen_milk": [1, 1, 1]})
    assert verdicts(df, "gluten").tolist() == [2, 1, 0]
    assert verdicts(df, "wheat").tolist() == [2, 1, 0]
    assert verdicts(df, "milk").tolist() == [1, 1, 1]


def test_a_record_without_ingredient_text_keeps_its_stored_verdict():
    df = pd.DataFrame({"ingredients_text": [float("nan")], "allergen_gluten": [2]})  # one product, as verdict() makes
    assert verdicts(df, "gluten").tolist() == [2]
