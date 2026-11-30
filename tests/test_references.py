"""Broad category references: flagging, ordering, and how the app's product picker uses them (offline)."""

from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from foodswap import off
from foodswap.pipeline import Engine
from foodswap.references import BROAD, is_broad, order_references
from tests.conftest import POOL, FakeService, hit

APP = str(Path(__file__).resolve().parent.parent / "app.py")
SPECIFIC = ["en:snacks", "en:sweet-snacks", "en:cocoa-and-its-products", "en:confectioneries", "en:chocolate-candies"]
BEVERAGE_ONLY = ["en:beverages-and-beverages-preparations", "en:beverages"]

# A "chocolate" search: the mis-tagged, much scanned record comes back first, as on the live service.
CHOCOLATE = [
    hit("900", "Chocolate Chocolate", brand="Bread & Chocolate", categories=BEVERAGE_ONLY, scans=900),
    hit("901", "Milk Chocolate Bar", brand="Choco Co", categories=SPECIFIC, scans=50),
    hit("902", "Chocolate Mousse", brand="Dessert Co", categories=["en:desserts"], scans=40),
    hit("903", "Dark Chocolate Bar", brand="Choco Co", categories=SPECIFIC + ["en:dark-chocolates"], scans=30),
]


# ---------- is_broad ----------

def test_top_level_category_is_broad():
    assert is_broad("en:beverages", BEVERAGE_ONLY)


@pytest.mark.parametrize("tag", sorted(BROAD - {""}))
def test_every_top_level_tag_is_broad_even_with_many_tags(tag):
    assert is_broad(tag, ["en:a", "en:b", "en:c", tag])


def test_single_tag_or_none_is_broad():
    assert is_broad("en:chocolate-mousses", ["en:chocolate-mousses"])
    assert is_broad("", [])
    assert is_broad(None, None)


def test_specific_category_is_not_broad():
    assert not is_broad("en:chocolate-candies", SPECIFIC)
    assert not is_broad("en:breakfast-cereals", ["en:cereals-and-potatoes", "en:breakfast-cereals"])


def test_records_from_the_service_are_judged_on_english_tags_only():
    # "fr:" tags are dropped when the hit becomes a row, so this is a beverages-only record.
    rows = off.to_frame([hit("1", "Boisson", categories=["fr:boissons-chocolatees", "en:beverages"])])
    assert rows.categories[0] == ["en:beverages"]
    assert is_broad(rows.category[0], rows.categories[0])


def test_the_test_pool_cereals_are_not_broad():
    rows = off.to_frame(POOL)
    assert not any(is_broad(c, cs) for c, cs in zip(rows.category, rows.categories))


# ---------- order_references ----------

def frame(*pairs):
    return pd.DataFrame({"code": [str(i) for i in range(len(pairs))],
                         "category": [c for c, _ in pairs], "categories": [cs for _, cs in pairs]})


def test_order_moves_broad_last_and_keeps_order_within_groups():
    matches = pd.DataFrame({
        "code": ["1", "2", "3", "4"],
        "category": ["en:beverages", "en:chocolate-candies", "", "en:biscuits"],
        "categories": [["en:beverages"], ["en:snacks", "en:chocolate-candies"], [], ["en:snacks", "en:biscuits"]],
    })
    assert list(order_references(matches).code) == ["2", "4", "1", "3"]


def test_order_keeps_columns_resets_index_and_leaves_input_alone():
    matches = off.to_frame(CHOCOLATE).set_index(pd.Index([10, 11, 12, 13]))
    before = matches.copy()
    ordered = order_references(matches)
    assert list(ordered.columns) == list(matches.columns)
    assert list(ordered.index) == [0, 1, 2, 3]
    pd.testing.assert_frame_equal(matches, before)


def test_order_is_unchanged_when_all_specific_or_all_broad():
    specific = frame(("en:biscuits", ["en:snacks", "en:biscuits"]), ("en:cakes", ["en:snacks", "en:cakes"]))
    broad = frame(("en:beverages", BEVERAGE_ONLY), ("en:snacks", ["en:snacks"]))
    assert list(order_references(specific).code) == ["0", "1"]
    assert list(order_references(broad).code) == ["0", "1"]


def test_order_of_empty_frame():
    empty = pd.DataFrame(columns=["code", "category", "categories"])
    assert order_references(empty).empty


def test_reference_search_then_order_puts_the_mistagged_record_last():
    matches = Engine(source=FakeService(CHOCOLATE)).find_reference("chocolate")
    assert matches.code[0] == "900"  # find_reference alone: most scanned first, broad or not
    ordered = order_references(matches)
    assert list(ordered.code) == ["901", "903", "900", "902"]


# ---------- the app's product picker ----------

def run_app(monkeypatch, hits, query):
    monkeypatch.setattr(off, "LIVE", FakeService(hits))
    st.cache_resource.clear()  # the app caches one Engine, which holds the source it was built with
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.text_input[0].input(query).run()
    return at


def picker(at):
    return next(s for s in at.selectbox if s.label == "Product to replace")


def test_app_lists_broad_products_last_and_labels_them(monkeypatch):
    at = run_app(monkeypatch, CHOCOLATE, "chocolate")
    options = picker(at).options
    assert options[0].startswith("Milk Chocolate Bar") and "broad" not in options[0]
    assert options[-2].startswith("Chocolate Chocolate") and options[-2].endswith("(broad category)")
    assert sum("(broad category)" in o for o in options) == 2
    assert not at.warning  # the default pick is specific: no warning
    assert not at.exception


def test_app_warns_when_a_broad_product_is_picked(monkeypatch):
    at = run_app(monkeypatch, CHOCOLATE, "chocolate")
    picker(at).set_value("900").run()
    assert len(at.warning) == 1
    assert '"beverages"' in at.warning[0].value
    picker(at).set_value("901").run()
    assert not at.warning
    assert not at.exception


def test_app_unchanged_for_well_tagged_products(monkeypatch):
    at = run_app(monkeypatch, POOL, "honey oat rings")
    assert not any("broad" in o for o in picker(at).options)
    assert not at.warning
    assert not at.exception
