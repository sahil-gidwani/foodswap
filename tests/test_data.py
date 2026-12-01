import pandas as pd

from foodswap.data import LABEL_NUTRIENTS, family_ids, name_words


def products(*rows):
    base = {n: 1.0 for n in LABEL_NUTRIENTS}
    return pd.DataFrame([{**base, "code": str(i), **r} for i, r in enumerate(rows)])


def test_reordered_name_with_same_nutrition_is_one_family():
    df = products({"brand": "Quaker", "name": "Chewy Granola Bars, Chocolate Chip"},
                  {"brand": "Quaker", "name": "Chewy Chocolate Chip Granola Bar"})
    ids = family_ids(df)
    assert ids[0] == ids[1]


def test_pack_sizes_are_one_family():
    df = products({"brand": "Cheerios", "name": "Cheerios 12 oz"}, {"brand": "Cheerios", "name": "Cheerios 18 oz"})
    ids = family_ids(df)
    assert ids[0] == ids[1]


def test_different_flavours_stay_apart():
    df = products({"brand": "Chobani", "name": "Strawberry Greek Yogurt"},
                  {"brand": "Chobani", "name": "Blueberry Greek Yogurt"})
    ids = family_ids(df)
    assert ids[0] != ids[1]


def test_different_nutrition_stays_apart():
    df = products({"brand": "Quaker", "name": "Chewy Bar"}, {"brand": "Quaker", "name": "Chewy Bar", "sugars": 9.0})
    ids = family_ids(df)
    assert ids[0] != ids[1]


def test_unbranded_products_stay_apart():
    df = products({"brand": None, "name": "Olive Oil"}, {"brand": None, "name": "Olive Oil"})
    ids = family_ids(df)
    assert ids[0] != ids[1]


def test_name_words_ignores_order_plurals_and_sizes():
    assert name_words("Chewy Granola Bars, Chocolate Chip") == name_words("chewy chocolate chip granola bar 6 ct")
    assert name_words("Berries") == name_words("berry")
    assert name_words("glass") == "glass"  # "ss" is not a plural
