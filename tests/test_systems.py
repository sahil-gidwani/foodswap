import numpy as np
import pytest

from foodswap import systems
from foodswap.recommend import Recommender
from foodswap.schema import Requirement, Verdict
from tests.test_recommend import NO_PEANUTS, ROWS, VECTORS, FakeSearch

LESS_SUGAR = Requirement("nutrient", "sugars", "less", must=False)


@pytest.fixture
def setup():
    rec = Recommender(FakeSearch(ROWS, VECTORS))
    return rec, rec.prepare("ref", [NO_PEANUTS, LESS_SUGAR])


def test_every_method_returns_barcodes_and_never_your_product(setup):
    rec, request = setup
    for name, method in systems.METHODS.items():
        codes = method(rec, request, 5)
        assert codes and len(codes) <= 5 and len(set(codes)) == len(codes)
        assert not {"ref", "ref2", "dup"} & set(codes), name


def test_the_filtered_methods_meet_every_must_and_stay_in_the_category(setup):
    rec, request = setup
    products = rec.products.set_index("code")
    for name in ["ours", "most_similar", "best_numbers"]:
        found = products.loc[systems.METHODS[name](rec, request, 5)]
        assert (found.allergen_peanuts == Verdict.PASS).all(), name
        assert all("en:breakfast-cereals" in tags for tags in found.categories), name


def test_most_similar_is_ordered_by_cosine_only(setup):
    rec, request = setup
    codes = systems.most_similar(rec, request, 5)
    similarity = [request.similarity[rec.reference(c)] for c in codes]
    assert similarity == sorted(similarity, reverse=True)
    assert codes[0] == "store"  # the closest embedding to the reference, whatever its sugar


def test_best_numbers_is_ordered_by_the_nutrient_only(setup):
    rec, request = setup
    sugars = [rec.products.sugars.iat[rec.reference(c)] for c in systems.best_numbers(rec, request, 5)]
    assert sugars == sorted(sugars)  # "less sugar": lowest first, however unlike your product


def test_best_numbers_without_a_nutrient_falls_back_to_popularity():
    rows = [dict(row, scans=s) for row, s in zip(ROWS, [50, 1, 1, 1, 1, 1, 9, 1, 30, 20, 1])]
    rec = Recommender(FakeSearch(rows, VECTORS))
    codes = systems.best_numbers(rec, rec.prepare("ref", [NO_PEANUTS]), 3)
    assert codes == ["mid", "high", "low"]


def test_store_search_has_no_filters(setup):
    rec, request = setup
    codes = systems.store_search(rec, rec.prepare("ref", [NO_PEANUTS]), 10)
    assert "pb" in codes  # the peanut cereal matches the words, and nothing checks it


def test_ours_is_the_full_recommender(setup):
    rec, request = setup
    assert systems.ours(rec, request, 5) == list(rec.recommend("ref", [NO_PEANUTS, LESS_SUGAR], k=5).code)
    assert np.isfinite(request.similarity).all()
