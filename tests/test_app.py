"""Drive app.py headlessly with Streamlit's test runner, on the hand-made corpus from test_recommend."""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from foodswap import recommend
from tests.test_recommend import ROWS, VECTORS, FakeSearch

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(autouse=True)
def fresh_cache():
    """app.py caches the loaded recommender across runs; each test starts without it."""
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(recommend.Recommender, "load",
                        classmethod(lambda cls, corpus: cls(FakeSearch(ROWS, VECTORS))))
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    return at


def markdown(at):
    return "\n".join(m.value for m in at.markdown)


def search(at, product, request, compare=False):
    at.text_input(key="lookup").input(product).run()
    at.text_input(key="request").input(request)
    if compare:
        at.toggle(key="compare").set_value(True)
    at.button[0].click().run()
    assert not at.exception, at.exception
    return at


def test_starts_by_asking_for_a_product(app):
    assert not app.exception
    assert app.text_input(key="lookup").value == ""
    assert "Open Database License" in app.caption[-1].value


def test_lookup_shows_the_reference_card(app):
    app.text_input(key="lookup").input("honey oat").run()
    assert not app.exception
    assert app.selectbox(key="match").options[0].startswith("Honey Oat Cereal")
    assert "**Honey Oat Cereal**" in markdown(app)
    assert any(metric.value == "30 g" for metric in app.metric)  # the reference's sugars


def test_no_match(app):
    app.text_input(key="lookup").input("zzzz").run()
    assert "No product matches" in app.info[0].value


def test_a_full_search(app):
    search(app, "honey oat", "a similar cereal with less sugar and no peanuts")
    text = markdown(app)
    assert ":red-badge[no peanuts]" in text and ":blue-badge[sugars ↓]" in text  # the parsed chips
    assert "of 6 products in" in text
    assert "1. Plain Oat Cereal" in text
    assert "No peanut declared" in text and "83% less than Honey Oat Cereal" in text
    cards = [m.value for m in app.markdown if m.value.startswith("**") and m.value[2].isdigit()]
    assert cards and not any("Peanut" in card or "Mystery" in card for card in cards)
    assert "Contains peanuts (allergen list)" in text  # in the why-not section
    assert "Can't verify peanuts" in text


def test_clarifications_and_notes_are_shown(app):
    search(app, "honey oat", "something healthier, nut-free")
    assert any("healthier" in w.value for w in app.warning)
    assert any('Treating "nuts"' in i.value for i in app.info)


def test_an_example_fills_the_request_box(app):
    app.text_input(key="lookup").input("honey oat").run()
    example = "no milk or eggs, under 10 g sugar"
    app.pills(key="example").set_value(example).run()
    assert not app.exception
    assert app.text_input(key="request").value == example


def test_comparison_with_keyword_search(app):
    search(app, "honey oat", "peanut cereal, no peanuts", compare=True)
    text = markdown(app)
    assert "**Plain keyword search**" in text
    assert "Contains peanuts" in text.split("**Plain keyword search**")[1]


def test_few_results_get_a_banner(app):
    search(app, "honey oat", "under 6 g sugar, no peanuts")
    assert any("Only" in w.value and "satisfy all your requirements" in w.value for w in app.warning)


def test_missing_corpus_explains_how_to_build_it(monkeypatch):
    def missing(cls, corpus):
        raise FileNotFoundError(corpus)

    monkeypatch.setattr(recommend.Recommender, "load", classmethod(missing))
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert "isn't built yet" in at.error[0].value
    assert "python -m foodswap.data build" in at.code[0].value
