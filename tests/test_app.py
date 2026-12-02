"""Drive the app headlessly with Streamlit's test runner, on the hand-made products from test_recommend."""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from foodswap import recommend
from tests.test_recommend import ROWS, VECTORS, FakeSearch

APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


@pytest.fixture(autouse=True)
def fresh_cache():
    """The app caches the loaded recommender and its answers across runs; each test starts without them."""
    st.cache_resource.clear()
    st.cache_data.clear()
    yield
    st.cache_resource.clear()
    st.cache_data.clear()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(recommend.Recommender, "load", classmethod(lambda cls: cls(FakeSearch(ROWS, VECTORS))))
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def swaps(at):
    """The barcodes of the swaps shown, best first, read from each card's Open Food Facts link."""
    return [button.url.rsplit("/", 1)[-1] for button in at.link_button]


def page(at):
    return "\n".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [s.value for s in at.subheader])


def search(at, text="honey oat"):
    at.text_input(key="lookup").input(text).run()
    assert not at.exception, at.exception
    return at


def test_the_first_screen_offers_examples(app):
    assert "Try one" in [h.value for h in app.header]
    assert len([b for b in app.button if b.label == "Find swaps"]) == 4
    assert not app.link_button


def test_a_search_shows_your_product_and_similar_ones_but_never_yours(app):
    search(app)
    assert "Honey Oat Cereal" in [s.value for s in app.subheader]  # your product, the best-known match
    shown = swaps(app)
    assert shown and not {"ref", "ref2", "dup"} & set(shown)  # never your product, in any of its records
    assert "store" in shown and "soda" not in shown  # another brand's copy is a swap; another shelf isn't


def test_an_allergy_removes_what_contains_it_or_cant_be_checked(app):
    search(app)
    app.pills(key="allergies").set_value(["peanuts"]).run()
    shown = swaps(app)
    assert "pb" not in shown and "unk" not in shown
    assert "Peanut Butter Oat Cereal" in page(app)  # listed under what was left out, with the reason
    assert "meet your must-haves" in page(app)


def test_a_preference_reorders_and_the_strict_switch_filters(app):
    search(app)
    app.segmented_control(key="goal_sugars").set_value("Less").run()
    shown = swaps(app)
    assert "high" in shown and shown[-1] == "high"  # 40 g against 30 g: it misses the preference, so it comes last
    app.toggle(key="strict").set_value(True).run()
    assert "high" not in swaps(app)


def test_an_exact_limit_is_a_must_have(app):
    search(app)
    app.number_input(key="limit_sugars").set_value(10.0).run()
    assert set(swaps(app)) <= {"pb", "unk", "low", "low2"}
    app.number_input(key="limit_proteins").set_value(100.0).run()
    assert not swaps(app)
    assert [w.value for w in app.warning] == ["Loosen a must-have, or look in a broader category."]


def test_clear_all_and_show_more(app):
    search(app)
    app.pills(key="allergies").set_value(["peanuts"]).run()
    app.button(key="clear").click().run()
    assert app.pills(key="allergies").value == []
    assert len(swaps(app)) == 6
    app.button(key="more").click().run()
    assert app.session_state["show"] == 12 and not app.exception


def test_an_example_fills_in_the_search_and_the_needs(app):
    app.button(key="try_0016000170032").click().run()
    assert app.session_state["lookup"] == "0016000170032" and app.session_state["allergies"] == ["peanuts"]
    assert app.info and not app.exception  # Cheerios isn't among the hand-made products


def test_missing_data_says_how_to_get_it(monkeypatch):
    def missing(cls):
        raise RuntimeError("No data copy installed.")

    monkeypatch.setattr(recommend.Recommender, "load", classmethod(missing))
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert at.error and "python -m foodswap.data fetch" in [c.value for c in at.code]
