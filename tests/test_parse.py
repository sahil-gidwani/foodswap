import pytest

from foodswap.parse import parse, query_text
from foodswap.schema import Constraint, NutrientGoal


def allergens(request):
    return {c.target for c in request.hard if c.kind == "allergen"}


def test_the_proposal_example():
    r = parse("a similar cereal with less sugar, more protein, and no peanuts")
    assert r.type_terms == ("cereal",)
    assert r.type_category == "en:breakfast-cereals"
    assert r.hard == (Constraint("allergen", "peanuts"),)
    assert set(r.goals) == {NutrientGoal("sugars", -1), NutrientGoal("proteins", 1)}
    assert r.residual_terms == ()
    assert r.clarifications == ()


@pytest.mark.parametrize("text, expected", [
    ("no peanuts or tree nuts, more fiber", {"peanuts", "tree_nuts"}),
    ("without milk, eggs and soy", {"milk", "eggs", "soybeans"}),
    ("free of sesame", {"sesame"}),
    ("allergic to fish", {"fish"}),
    ("gluten-free", {"gluten"}),
    ("dairy free", {"milk"}),
    ("non-dairy", {"milk"}),
    ("can't have wheat", {"wheat"}),
])
def test_exclusions(text, expected):
    assert allergens(parse(text)) == expected


def test_negation_scope_stops_at_a_goal():
    r = parse("no peanuts or tree nuts, more fiber")
    assert r.goals == (NutrientGoal("fiber", 1),)


def test_but_fine_clause_adds_nothing():
    r = parse("no peanuts but almonds are fine")
    assert allergens(r) == {"peanuts"}
    assert "almonds" not in r.residual_terms


def test_scope_ends_at_and_followed_by_an_unknown_word():
    r = parse("no peanuts and crunchy")
    assert allergens(r) == {"peanuts"}
    assert r.residual_terms == ("crunchy",)
    assert r.clarifications == ()


def test_scope_ends_at_a_type_word():
    r = parse("no peanuts cereal")
    assert allergens(r) == {"peanuts"}
    assert r.type_category == "en:breakfast-cereals"


def test_positive_words_after_with_stay_in_the_query():
    r = parse("dairy-free yogurt with almonds")
    assert allergens(r) == {"milk"}
    assert r.type_terms == ("yogurt",) and r.residual_terms == ("almonds",)


@pytest.mark.parametrize("text, expanded", [
    ("nut-free", {"peanuts", "tree_nuts"}),
    ("no shellfish", {"crustaceans", "molluscs"}),
    ("no lactose", {"milk"}),
])
def test_ambiguous_words_take_the_stricter_reading_and_say_so(text, expanded):
    r = parse(text)
    assert allergens(r) == expanded
    assert r.notes


def test_ingredient_exclusions():
    r = parse("no palm oil or gelatin")
    assert set(r.hard) == {Constraint("ingredient", "palm oil"), Constraint("ingredient", "gelatin")}


@pytest.mark.parametrize("text, constraint", [
    ("under 8 g sugar", Constraint("max", "sugars", 8.0)),
    ("less than 140 mg sodium", Constraint("max", "sodium", 0.14)),
    ("sugar under 8g", Constraint("max", "sugars", 8.0)),
    ("at least 10 g protein", Constraint("min", "proteins", 10.0)),
    ("less than 5% sugar", Constraint("max", "sugars", 5.0)),
    ("under 1 g salt", Constraint("max", "sodium", 0.4)),
    ("under 150 calories", Constraint("max", "energy_kcal", 150.0)),
    ("no more than 2 g of saturated fat", Constraint("max", "saturated_fat", 2.0)),
])
def test_numeric_limits(text, constraint):
    assert parse(text).hard == (constraint,)


def test_low_and_high_are_directions_not_limits():
    r = parse("low sodium, high in fiber")
    assert r.hard == ()
    assert set(r.goals) == {NutrientGoal("sodium", -1), NutrientGoal("fiber", 1)}


@pytest.mark.parametrize("text", ["sugar-free", "no sugar", "without sugar", "zero sugar"])
def test_claims_propose_a_limit_instead_of_guessing(text):
    r = parse(text)
    assert r.hard == () and r.goals == ()
    assert "0.5 g" in r.clarifications[0]


def test_conflicting_goals_are_not_applied():
    r = parse("less sugar and more sugar")
    assert r.goals == ()
    assert r.clarifications


@pytest.mark.parametrize("word", ["healthier", "vegan", "organic", "keto", "cheaper", "per serving",
                                  "not too sweet"])
def test_unsupported_requests_ask_instead_of_guessing(word):
    r = parse(f"something {word}")
    assert r.hard == () and r.goals == ()
    assert r.clarifications
    assert not set(word.split()) & set(r.residual_terms)


def test_an_unknown_exclusion_is_never_dropped_silently_or_searched_for():
    r = parse("no raisins")
    assert r.hard == ()
    assert "raisins" in r.negated_terms
    assert r.clarifications
    assert "raisins" not in query_text(r, "breakfast cereals")


def test_a_type_that_contains_the_excluded_allergen_is_flagged():
    assert parse("nut-free peanut butter").clarifications


@pytest.mark.parametrize("text", [
    "a similar cereal with less sugar and no peanuts",
    "no peanuts or tree nuts, more fiber",
    "without milk, eggs and soy please",
    "dairy-free yogurt with almonds",
    "gluten-free crackers, no sesame",
    "no palm oil or gelatin",
    "no raisins",
    "peanut-free granola",
    "non-dairy chocolate drink",
])
def test_no_excluded_word_ever_reaches_the_query(text):
    r = parse(text)
    query = query_text(r, "breakfast cereals", "toasted oat cereal").split()
    excluded = {w for term in r.negated_terms for w in term.split()}
    assert not excluded & set(query)


def test_query_falls_back_to_the_category_and_reference_without_a_type():
    r = parse("crunchy, no milk")
    assert query_text(r, "breakfast cereals", "toasted oat cereal") == "breakfast cereals toasted oat cereal crunchy"


def test_negation_experiment_can_put_the_excluded_words_back():
    r = parse("cereal, no peanuts")
    assert query_text(r, keep_negated=True) == "cereal peanuts"


def test_no_on_a_nutrient_without_a_claim_threshold_asks_instead():
    r = parse("no protein")
    assert r.hard == () and r.goals == ()
    assert "can't be checked" in r.clarifications[0]


def test_an_unknown_free_from_word_is_not_applied_or_searched_for():
    r = parse("raisin-free granola")
    assert r.hard == ()
    assert "raisin" in r.negated_terms
    assert "raisin" not in query_text(r).split()
    assert r.type_terms == ("granola",)


def test_salt_written_after_the_number_and_milligrams():
    assert parse("salt under 500 mg").hard == (Constraint("max", "sodium", 0.2),)


def test_longest_type_wins():
    assert parse("greek yogurt").type_category == "en:greek-style-yogurts"
    assert parse("granola bar").type_category == "en:cereal-bars"
