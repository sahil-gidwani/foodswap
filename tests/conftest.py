"""Hand built Open Food Facts records and a fake search service, so pipeline tests run offline."""

import math

import pandas as pd
import pytest

CATEGORIES = ["en:breakfasts", "en:cereals-and-their-products", "en:breakfast-cereals"]


def hit(code, name, brand="Acme", ingredients="whole grain oats, sugar, salt", tags=("en:oat", "en:sugar", "en:salt"),
        allergens=(), traces=(), sugars=10.0, sat_fat=1.0, salt=0.5, fiber=5.0, protein=8.0, kcal=380.0,
        n=None, unknown=0, categories=CATEGORIES, scans=10):
    """One raw search hit, in the shape search.openfoodfacts.org returns. None leaves a nutrient out."""
    def comp(id_, value):
        return [] if value is None else [{"id": id_, "value": value}]
    return {
        "code": code, "product_name": name, "brands": [brand], "categories": list(categories),
        "countries": ["en:united-states"], "allergens": list(allergens), "traces": list(traces),
        "ingredients_tags": list(tags), "ingredients_text_en": ingredients,
        "ingredients_n": len(tags) if n is None else n, "unknown_ingredients_n": unknown,
        "unique_scans_n": scans, "lang": "en",
        "nutriscore_data": {"components": {
            "negative": comp("energy", None if kcal is None else kcal * 4.184) + comp("sugars", sugars)
                        + comp("saturated_fat", sat_fat) + comp("salt", salt),
            "positive": comp("fiber", fiber) + comp("proteins", protein),
        }},
    }


REFERENCE = hit("100", "Honey Oat Rings", brand="Big Cereal", sugars=30.0, protein=6.0,
                ingredients="whole grain oats, sugar, honey, salt", tags=("en:oat", "en:sugar", "en:honey", "en:salt"),
                scans=500)
POOL = [
    REFERENCE,
    hit("101", "Plain Oat Rings", sugars=4.0, protein=10.0),
    hit("102", "Peanut Crunch", ingredients="oats, peanuts, sugar", tags=("en:oat", "en:peanut", "en:sugar"),
        allergens=("en:peanuts",), sugars=12.0),
    hit("103", "Mystery Flakes", ingredients=None, tags=(), n=0, sugars=2.0),
    hit("104", "Nutty Clusters", ingredients="oats, sugar", traces=("en:nuts",), sugars=8.0),
    hit("105", "Bran Sticks", ingredients="wheat bran, sugar, salt", tags=("en:wheat-bran", "en:sugar", "en:salt"),
        sugars=15.0, fiber=25.0, protein=None),
    hit("106", "Corn Puffs", brand="Puff Co", ingredients="corn, sugar, salt", tags=("en:corn", "en:sugar", "en:salt"),
        sugars=20.0, protein=5.0),
    hit("107", "Honey Oat Rings 12 oz", brand="Big Cereal", sugars=30.0, protein=6.0),  # the reference's family
    hit("108", "Palm Crisp", ingredients="rice, palm oil, sugar", tags=("en:rice", "en:palm-oil", "en:sugar"),
        sugars=9.0),
    hit("109", "Rice Crisp", brand="Crisp Co", ingredients="rice, sugar, salt", tags=("en:rice", "en:sugar", "en:salt"),
        sugars=9.0, protein=7.0),
] + [hit(str(200 + i), f"Oat Bites {i}", brand=f"Brand {i}", sugars=5.0 + i, protein=7.0 + i % 3) for i in range(15)]


class FakeService:
    """Answers code: queries with that record and every other query with the whole pool, in order."""

    def __init__(self, hits=POOL):
        self.hits = tuple(hits)
        self.queries = []

    def fetch(self, query, page_size, sort_by):
        self.queries.append(query)
        if query.startswith("code:"):
            code = query.split('"')[1]
            return tuple(h for h in self.hits if h["code"] == code)[:page_size]
        return self.hits[:page_size]


@pytest.fixture
def fake():
    return FakeService()


def row(**overrides):
    """A product row with the columns constraints.check and explain use (one hand built product)."""
    base = {
        "code": "1", "name": "Test cereal", "brand": "Acme", "basis": "g",
        "ingredients_text": "oats, sugar, salt", "ingredients_n": 3, "unknown_ingredients_n": 0,
        "allergen_tags": [], "trace_tags": [], "ingredient_tags": ["en:oat", "en:sugar", "en:salt"],
        "energy_kcal": 380.0, "sugars": 10.0, "saturated_fat": 1.0, "sodium": 0.2, "fiber": 5.0, "proteins": 8.0,
    }
    base.update(overrides)
    return base


def frame(*rows):
    return pd.DataFrame(list(rows))


def isnan(x):
    return isinstance(x, float) and math.isnan(x)
