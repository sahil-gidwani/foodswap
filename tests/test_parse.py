import pytest

from foodswap.parse import parse


def allergens(text):
    return {c.target for c in parse(text).hard if c.kind == "allergen"}


def limits(text):
    return {(c.kind, c.target, c.value) for c in parse(text).hard if c.kind in ("max", "min")}


def goals(text):
    return {(g.nutrient, g.direction) for g in parse(text).goals}


@pytest.mark.parametrize("text, expected", [
    ("a similar cereal with less sugar, more protein, and no peanuts", {"peanuts"}),
    ("no nuts or dairy", {"peanuts", "tree_nuts", "milk"}),
    ("no salt and no peanuts", {"peanuts"}),  # a repeated "no" must not hide the second item
    ("no milk and no eggs", {"milk", "eggs"}),
    ("no milk, no eggs, without soy", {"milk", "eggs", "soybeans"}),
    ("without nuts or any dairy", {"peanuts", "tree_nuts", "milk"}),
    ("peanut-free and gluten free granola", {"peanuts", "gluten"}),
    ("shellfish free", {"crustaceans", "molluscs"}),
    ("non-dairy yogurt", {"milk"}),
])
def test_every_excluded_allergen_is_caught(text, expected):
    assert allergens(text) == expected


@pytest.mark.parametrize("text", [
    "a similar cereal with less sugar, more protein, and no peanuts",
    "peanut-free granola",
    "no nuts or dairy",
])
def test_excluded_words_never_reach_the_search_terms(text):
    request = parse(text)
    searched = " ".join(request.residual_terms + request.type_terms)
    for word in request.negated_terms:
        assert word not in searched


@pytest.mark.parametrize("text", ["i want a similar cereal but no sugar", "sugar-free cereal", "zero sugar"])
def test_no_sugar_is_a_strict_limit_and_a_preference(text):
    assert limits(text) == {("max", "sugars", 0.5)}
    assert goals(text) == {("sugars", -1)}


def test_numeric_limits():
    assert limits("under 5 g sugar") == {("max", "sugars", 5.0)}
    assert limits("no more than 5g sugar") == {("max", "sugars", 5.0)}
    assert limits("less than 140 mg sodium") == {("max", "sodium", 0.14)}
    assert limits("at least 10 g protein") == {("min", "proteins", 10.0)}


def test_goals():
    assert goals("high fiber, less sugar") == {("fiber", 1), ("sugars", -1)}


@pytest.mark.parametrize("text", ["no seed oils", "healthier yogurt", "no added sugar", "fat free", "low fat"])
def test_unsupported_requests_ask_instead_of_guessing(text):
    request = parse(text)
    assert request.clarifications
    assert not request.hard and not request.goals
