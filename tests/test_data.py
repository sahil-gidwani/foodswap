import pandas as pd

from foodswap.data import LABEL_NUTRIENTS, family_ids, identity, name_words, same_product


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


def record(name, brand="General Mills", tags=("en:oat", "en:sugar"), sugars=5.1, **values):
    return identity({"name": name, "brand": brand, "ingredient_tags": list(tags), "sugars": sugars, **values})


def test_one_product_entered_twice_is_the_same_product():
    cheerios = record("Cheerios")
    assert same_product(cheerios, record("Cheerios", sugars=3.6))  # other numbers, same product
    assert same_product(cheerios, record("Cheerios", brand="Cheerios"))  # the brand is a word of the name
    assert same_product(cheerios, record("Cheerios Cereal"))  # an extra word, identical ingredients
    assert same_product(cheerios, record("Cherrios"))  # a typo, identical numbers


def test_different_products_stay_apart():
    cheerios = record("Cheerios")
    assert not same_product(cheerios, record("Honey Nut Cheerios", tags=("en:oat", "en:honey")))  # a flavour
    assert not same_product(cheerios, record("Cheerios", brand="Store"))  # another brand's copy
    assert not same_product(cheerios, record("Cherrios", sugars=9.0))  # a lookalike name with other numbers
    assert not same_product(record("Frappuccino Chilled Coffee Drink", brand="Starbucks", tags=()),
                            record("Vanilla Frappuccino Chilled Coffee Drink", brand="Starbucks", tags=()))
    assert not same_product(record("Olive Oil", brand=None), record("Olive Oil", brand=None))  # unbranded
