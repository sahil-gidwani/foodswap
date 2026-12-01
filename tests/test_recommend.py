"""The whole pipeline on a tiny hand-made corpus, with a stand-in for search.Search."""

import numpy as np
import pandas as pd
import pytest

from foodswap.allergens import ALLERGENS
from foodswap.recommend import Recommender
from foodswap.schema import Verdict

CEREALS = ["en:breakfast-cereals"]
SODAS = ["en:beverages", "en:sodas"]


def product(code, name, sugars, family, categories=CEREALS, peanuts=Verdict.PASS, proteins=5.0, check="ok"):
    row = {
        "code": code, "name": name, "brand": "Brand", "generic_name": None, "ingredients_text": "oats, sugar",
        "category": categories[-1], "comparison_category": categories[-1], "categories": categories,
        "family_id": family, "scans": 10, "basis": "g", "ingredient_tags": [], "ingredients_check": check,
        "sugars": sugars, "proteins": proteins, "sodium": 0.3,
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
    product("ref", "Honey Oat Cereal", 30.0, family=0),
    product("ref2", "Honey Oat Cereal 2 lb", 30.0, family=0),  # the reference in another pack size
    product("pb", "Peanut Butter Oat Cereal", 8.0, family=1, peanuts=Verdict.FAIL),
    product("unk", "Mystery Oat Cereal", 4.0, family=2, peanuts=Verdict.UNKNOWN, check="no_ingredients"),
    product("low", "Plain Oat Cereal", 5.0, family=3),
    product("low2", "Plain Oat Cereal family size", 5.0, family=3),
    product("mid", "Corn Flakes Cereal", 15.0, family=4),
    product("high", "Frosted Oat Cereal", 40.0, family=5),
    product("soda", "Cola", 10.0, family=6, categories=SODAS),
]
VECTORS = [[1, 0.1, 0], [1, 0.1, 0], [1, 0.3, 0], [1, 0.2, 0], [1, 0.15, 0], [1, 0.15, 0], [0.6, 1, 0],
           [1, 0.5, 0.3], [0, 0, 1]]
PLAIN = {"low", "low2"}  # one product in two pack sizes; either may represent it


@pytest.fixture
def recommender():
    return Recommender(FakeSearch(ROWS, VECTORS))


def test_end_to_end(recommender):
    results = recommender.recommend("ref", "a similar cereal with less sugar and no peanuts", k=5)
    codes = results.code.tolist()
    assert codes[0] in PLAIN  # relevant, similar and much less sugar
    assert results.set_index("code").N.idxmin() == "high"  # more sugar than the reference: lowest N
    assert "ref" not in codes and "ref2" not in codes  # never the reference or its other sizes
    assert "pb" not in codes  # contains peanuts
    assert "unk" not in codes  # can't be verified
    assert "soda" not in codes  # another category
    assert not PLAIN <= set(codes) and results.other_sizes.iloc[0] == 1  # one pack size per product
    assert results.attrs["eligible"] == 4
    assert results.attrs["left_out"]["no peanuts"] == {"fail": 1, "unknown": 1, "pass": 4}
    assert "peanut" not in results.attrs["query"]


def test_every_result_passes_every_constraint(recommender):
    for request in ["no peanuts", "under 20 g sugar, no peanuts", "at least 1 g protein, less sugar"]:
        results = recommender.recommend("ref", request, k=10)
        hard = results.attrs["request"].hard
        rows = recommender.products.set_index("code").loc[results.code]
        for c in hard:
            if c.kind == "allergen":
                assert (rows[f"allergen_{c.target}"] == Verdict.PASS).all()
            elif c.kind == "max":
                assert (rows[c.target] <= c.value).all()
            elif c.kind == "min":
                assert (rows[c.target] >= c.value).all()


def test_limits_are_hard(recommender):
    results = recommender.recommend("ref", "under 10 g sugar", k=10)
    # No peanut exclusion was asked for, so pb and unk count; only the sugar value matters.
    codes = set(results.code)
    assert len(codes & PLAIN) == 1 and codes - PLAIN == {"pb", "unk"}


def test_the_requested_type_overrides_the_reference_category(recommender):
    results = recommender.recommend("ref", "a soda", k=5)
    assert results.code.tolist() == ["soda"]


def test_an_unknown_type_falls_back_to_the_reference_category_and_says_so(recommender):
    results = recommender.recommend("ref", "crackers with less sugar", k=5)
    assert results.attrs["category"] == "en:breakfast-cereals"
    assert any("crackers" in note for note in results.attrs["notes"])


def test_a_reference_that_breaks_a_constraint_is_noted():
    rows = [product("ref", "Peanut Cereal", 20.0, 0, peanuts=Verdict.FAIL)] + ROWS[2:]
    results = Recommender(FakeSearch(rows, VECTORS[1:])).recommend("ref", "no peanuts", k=5)
    assert any("doesn't meet: no peanuts" in note for note in results.attrs["notes"])


def test_clarifications_are_passed_on(recommender):
    results = recommender.recommend("ref", "something healthier", k=3)
    assert results.attrs["clarifications"]
    assert len(results) == 3


def test_unknown_reference_barcode(recommender):
    with pytest.raises(KeyError):
        recommender.recommend("nope", "less sugar")


def test_corpus_columns_keeps_only_what_the_file_has(tmp_path):
    from foodswap.recommend import corpus_columns

    path = tmp_path / "products.parquet"
    pd.DataFrame(ROWS).drop(columns=["proteins"]).to_parquet(path)
    columns = corpus_columns(path)
    assert {"code", "sugars", "basis", "allergen_peanuts", "allergen_peanuts_sources"} <= set(columns)
    assert "proteins" not in columns and "added_sugars" not in columns


def test_command_line(monkeypatch, capsys):
    import sys

    from foodswap import recommend

    monkeypatch.setattr(recommend.Recommender, "load",
                        classmethod(lambda cls, corpus: cls(FakeSearch(ROWS, VECTORS))))
    monkeypatch.setattr(sys, "argv", ["recommend", "ref", "cereal with less sugar, nut-free", "-k", "2"])
    recommend.main()
    out = capsys.readouterr().out
    assert "Reference: Honey Oat Cereal" in out
    assert "no peanuts: 1 fail, 1 can't be verified" in out
    assert "Treating \"nuts\"" in out
    assert "Oat Cereal" in out


def test_ranking_is_deterministic(recommender):
    first = recommender.recommend("ref", "cereal, less sugar, no peanuts", k=10)
    second = recommender.recommend("ref", "cereal, less sugar, no peanuts", k=10)
    assert first.code.tolist() == second.code.tolist()


def test_every_result_has_explanation_lines_and_a_link(recommender):
    results = recommender.recommend("ref", "cereal with less sugar, no peanuts", k=5)
    for _, row in results.iterrows():
        statuses = [status for status, _ in row.lines]
        assert statuses[0] == "pass"  # the peanut line comes first
        assert "No peanut declared" in row.lines[0][1]
        assert row.url.endswith(row.code)


def test_why_not_groups_rejected_products_by_reason(recommender):
    why = recommender.recommend("ref", "oat cereal, no peanuts", k=5).attrs["why_not"]
    assert set(why) == {"contains peanuts", "can't verify peanuts"}
    assert why["contains peanuts"][0]["code"] == "pb"
    assert why["contains peanuts"][0]["line"] == ("fail", "Contains peanuts (allergen list)")
    assert why["can't verify peanuts"][0]["line"][0] == "unknown"


def test_find_by_name_and_by_barcode(recommender):
    found = recommender.find("plain oat")
    assert set(found.code[:2]) == {"low", "low2"}
    assert recommender.find("pb").code.tolist() == ["pb"]
    assert recommender.find("zzz").empty


def test_keyword_baseline_searches_excluded_words_and_shows_what_breaks(recommender):
    rows = recommender.keyword_baseline("ref", "peanut cereal, no peanuts", k=5)
    assert rows.code.iloc[0] == "pb"  # "no peanuts" pulls the peanut cereal to the top
    assert rows.reason.iloc[0].startswith("contains peanuts")
    assert rows.attrs["violations"] >= 1
    assert "ref" not in rows.code.tolist() and "ref2" not in rows.code.tolist()


def test_mmr_can_be_switched_off(recommender):
    plain = recommender.recommend("ref", "cereal, less sugar", k=5, mmr_lambda=1.0)
    assert plain.S.is_monotonic_decreasing


def test_mmr_changes_the_pipeline_order(recommender):
    by_score = recommender.recommend("ref", "cereal, no peanuts", k=4, mmr_lambda=1.0).code.tolist()
    diverse = recommender.recommend("ref", "cereal, no peanuts", k=4, mmr_lambda=0.0).code.tolist()
    assert sorted(by_score) == sorted(diverse) and by_score != diverse


def test_why_not_skips_products_with_no_relevance(recommender):
    import numpy as np

    from foodswap import constraints
    from foodswap.schema import Constraint

    verdicts = constraints.check(recommender.products, [Constraint("allergen", "peanuts")])
    relevance = np.zeros(len(recommender.products))
    relevance[2] = 0.5  # only the peanut cereal matched the request
    groups = recommender.why_not(relevance, verdicts)
    assert list(groups) == ["contains peanuts"]  # the unverifiable product had no relevance
