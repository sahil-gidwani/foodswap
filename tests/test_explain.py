import ast
import random
import re
from pathlib import Path

import pytest

from foodswap.explain import (BETTER, FAIL, NOTE, PASS, UNKNOWN, WORSE, amount, excluded_line, explain,
                              goal_line, sources_checked)
from foodswap.schema import Constraint, NutrientGoal, ParsedRequest

ROOT = Path(__file__).resolve().parent.parent


def record(**values):
    base = {"name": "Cheerios", "basis": "g", "ingredient_tags": [], "trace_tags": [], "sugars": 5.1,
            "proteins": 12.8, "sodium": 0.487, "saturated_fat": 1.0}
    return {**base, **values}


def request(hard=(), goals=()):
    return ParsedRequest(raw="", hard=tuple(hard), goals=tuple(goals))


@pytest.mark.parametrize("nutrient, value, shown", [
    ("sugars", 3.04, "3.0 g"), ("sugars", 9.96, "10.0 g"), ("sugars", 12.4, "12 g"), ("sugars", 0, "0.0 g"),
    ("sodium", 0.487, "487 mg"), ("energy_kcal", 379.6, "380 kcal"), ("proteins", float("nan"), "not reported"),
    ("sugars", None, "not reported"),
])
def test_amount_formatting(nutrient, value, shown):
    assert amount(nutrient, value) == shown


def test_the_documented_examples():
    reference = record()
    product = record(name="Plain O's", sugars=3.0)
    assert goal_line(product, reference, NutrientGoal("sugars", -1), "Cheerios") == (
        BETTER, "Sugars: 3.0 g vs 5.1 g per 100 g (41% less than Cheerios)")
    worse = record(sugars=7.0)
    assert goal_line(worse, reference, NutrientGoal("sugars", -1), "Cheerios") == (
        WORSE, "Sugars: 7.0 g vs 5.1 g per 100 g, not lower than Cheerios")
    assert explain(record(), reference, request([Constraint("allergen", "peanuts")]), "Breakfast cereals")[0] == (
        PASS, "No peanut declared (allergen tags and ingredient list checked)")


def test_sources_list_only_what_the_record_has():
    assert sources_checked(record(trace_tags=["en:nuts"])) == "allergen tags, traces and ingredient list"
    assert sources_checked(record(trace_tags=None)) == "allergen tags and ingredient list"


def test_constraint_lines():
    lines = explain(record(sugars=6.0), record(), request([
        Constraint("max", "sugars", 8.0), Constraint("min", "proteins", 10.0), Constraint("ingredient", "gelatin"),
        Constraint("max", "sodium", 0.14)]), "Yogurts")
    texts = [text for _, text in lines]
    assert "Sugars 6.0 g per 100 g (your limit: 8.0 g)" in texts
    assert "Protein 13 g per 100 g (your minimum: 10 g)" in texts
    assert "No gelatin in the ingredient list" in texts
    assert "Sodium 487 mg per 100 g (your limit: 140 mg)" in texts


def test_missing_values_are_said_not_hidden():
    reference = record()
    assert goal_line(record(sugars=None), reference, NutrientGoal("sugars", -1), "Cheerios") == (
        WORSE, "Sugars: not reported for this product")
    status, text = goal_line(record(sugars=2.0), record(sugars=None), NutrientGoal("sugars", -1), "Cheerios")
    assert status == NOTE and "Cheerios doesn't report it" in text


def test_no_percentage_of_zero():
    status, text = goal_line(record(proteins=3.0), record(proteins=0.0), NutrientGoal("proteins", 1), "Water")
    assert status == BETTER and "%" not in text


def test_different_bases_are_both_shown():
    _, text = goal_line(record(sugars=2.0, basis="ml"), record(), NutrientGoal("sugars", -1), "Cheerios")
    assert "2.0 g per 100 ml vs 5.1 g per 100 g" in text


def test_unmentioned_regressions_similarity_sizes_and_scores():
    product = record(sodium=0.7, ingredient_tags=["en:oat", "en:sugar", "en:salt"], nutriscore_grade="c",
                     nova_group=4.0)
    reference = record(ingredient_tags=["en:oat", "en:sugar"])
    texts = [t for _, t in explain(product, reference, request(goals=[NutrientGoal("sugars", -1)]),
                                   "Breakfast cereals", other_sizes=2, worse={"sodium", "sugars"})]
    assert "Note: sodium 700 mg vs 487 mg per 100 g, higher than Cheerios" in texts
    assert not any(t.startswith("Note: sugars") for t in texts)  # asked about, so not an extra note
    assert "Same category: Breakfast cereals · shares 2 ingredients with Cheerios" in texts
    assert "Also sold in 2 other sizes" in texts
    assert "Nutri-Score C · NOVA group 4, as computed by Open Food Facts" in texts


def test_excluded_lines():
    assert excluded_line("contains milk (allergen list)") == (FAIL, "Contains milk (allergen list)")
    assert excluded_line("can't verify milk: no English ingredient list")[0] == UNKNOWN


# ------------------------------------------------------------------ faithfulness (docs/08 section 7)

NUTRIENTS = ["sugars", "proteins", "sodium", "saturated_fat", "fiber", "energy_kcal"]
NUMBER = r"(\d+(?:\.\d)?) (g|mg|kcal)"
GOAL = re.compile(rf"^(\w[\w ]*): {NUMBER}(?: per 100 (g|ml))? vs {NUMBER} per 100 (g|ml)"
                  r"(?: \((?:(\d+)%|under 1%) (less|more) than .+\)|, not (lower|higher) than .+"
                  r"|, (about the same) as .+)?$")


def shown_matches(value, shown, unit):
    """The shown number is the record's value under the formatting rules."""
    if unit == "mg":
        return round(value * 1000) == float(shown)
    if unit == "kcal" or value >= 10:
        return round(value) == float(shown)
    return round(value, 1) == float(shown)


def random_value(rng):
    roll = rng.random()
    if roll < 0.1:
        return float("nan")
    if roll < 0.15:
        return 0.0
    return rng.choice([rng.uniform(0, 1), rng.uniform(0, 10), rng.uniform(10, 100)])


def test_every_number_in_every_goal_line_matches_the_records():
    rng = random.Random(7)
    checked = 0
    for _ in range(1000):
        product = {"basis": rng.choice(["g", "ml"]), **{n: random_value(rng) for n in NUTRIENTS}}
        reference = {"name": "Ref", "basis": rng.choice(["g", "ml"]), **{n: random_value(rng) for n in NUTRIENTS}}
        nutrient, direction = rng.choice(NUTRIENTS), rng.choice([-1, 1])
        status, text = goal_line(product, reference, NutrientGoal(nutrient, direction), "Ref")
        p, o = product[nutrient], reference[nutrient]
        if p != p:
            assert status == WORSE and "not reported for this product" in text
            continue
        if o != o:
            assert status == NOTE and "Ref doesn't report it" in text
            continue
        match = GOAL.match(text)
        assert match, text
        _, p_shown, p_unit, p_basis, o_shown, o_unit, o_basis, percent, word, not_word, same = match.groups()
        assert shown_matches(p, p_shown, p_unit) and shown_matches(o, o_shown, o_unit), text
        assert o_basis == reference["basis"] and (p_basis or o_basis) == product["basis"], text
        if same:
            assert p_shown == o_shown and status == NOTE, text
            checked += 1
            continue
        assert p_shown != o_shown, text  # a better or worse claim always comes with visibly different numbers
        improved = direction * (p - o) > 0
        assert status == (BETTER if improved else WORSE), text
        if not improved:
            assert not_word == ("lower" if direction < 0 else "higher"), text
        elif o > 0 and percent is not None:
            assert int(percent) == round(abs(o - p) / o * 100), text
            assert word == ("less" if p < o else "more"), text
        checked += 1
    assert checked > 700


# ------------------------------------------------------------------ wording (docs/07 section 8)

BANNED = re.compile(r"\b(safe|healthy|healthier|recommended)\b", re.IGNORECASE)


@pytest.mark.parametrize("path", ["foodswap/explain.py", "foodswap/recommend.py", "app.py"])
def test_no_banned_words_in_anything_shown_to_users(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body
                  and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    strings = [node.value for node in ast.walk(tree)
               if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings]
    offending = [s for s in strings if BANNED.search(s)]
    assert not offending


def test_a_difference_lost_in_rounding_is_about_the_same():
    status, text = goal_line(record(sugars=5.12), record(sugars=5.08), NutrientGoal("sugars", -1), "Cheerios")
    assert (status, text) == (NOTE, "Sugars: 5.1 g vs 5.1 g per 100 g, about the same as Cheerios")
