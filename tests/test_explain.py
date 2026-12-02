import ast
import random
import re
from pathlib import Path

import pytest

from foodswap import constraints
from foodswap.explain import (BETTER, FAIL, NOTE, PASS, UNKNOWN, WORSE, amount, excluded_line, explain, nutrient_line,
                              similarity_line, sources_checked)
from foodswap.schema import Requirement

ROOT = Path(__file__).resolve().parent.parent


def record(**values):
    base = {"name": "Cheerios", "basis": "g", "ingredient_tags": [], "trace_tags": [], "sugars": 5.1,
            "proteins": 12.8, "sodium": 0.487, "saturated_fat": 1.0, "allergen_peanuts": 1,
            "allergen_peanuts_sources": "", "ingredients_text": "oats", "ingredients_check": "ok",
            "analysis_tags": []}
    return {**base, **values}


def nutrient(target, how, amount=None, by=0.0, must=False):
    return Requirement("nutrient", target, how, amount=amount, by=by, must=must)


def line_for(product, reference, row):
    status, reason = constraints.verdict(product, row, reference)
    return nutrient_line(product, reference, row, status, "Cheerios")


@pytest.mark.parametrize("nutrient_name, value, text", [
    ("sugars", 3.04, "3.0 g"), ("sugars", 9.96, "10.0 g"), ("sugars", 12.4, "12 g"), ("sugars", 0, "0.0 g"),
    ("sodium", 0.487, "487 mg"), ("iron", 0.0046, "4.6 mg"), ("energy_kcal", 379.6, "380 kcal"),
    ("proteins", float("nan"), "not reported"), ("sugars", None, "not reported"),
])
def test_amount_formatting(nutrient_name, value, text):
    assert amount(nutrient_name, value) == text


def test_the_documented_examples():
    reference = record()
    assert line_for(record(name="Plain O's", sugars=3.0), reference, nutrient("sugars", "less")) == (
        BETTER, "Sugars: 3.0 g vs 5.1 g per 100 g (41% less than Cheerios)")
    assert line_for(record(sugars=7.0), reference, nutrient("sugars", "less")) == (
        WORSE, "Sugars: 7.0 g vs 5.1 g per 100 g, not lower than Cheerios")
    assert explain(record(), reference, [Requirement("allergen", "peanuts", "absent")], "Breakfast cereals")[0] == (
        PASS, "No peanut declared (allergen tags and ingredient list checked)")


def test_about_the_same_is_said_and_never_called_less():
    assert line_for(record(sugars=4.8), record(), nutrient("sugars", "less")) == (
        WORSE, "Sugars: 4.8 g vs 5.1 g per 100 g, about the same as Cheerios")
    assert line_for(record(sugars=4.8), record(), nutrient("sugars", "same")) == (
        PASS, "Sugars: 4.8 g vs 5.1 g per 100 g, about the same as Cheerios")
    assert line_for(record(sugars=8.0), record(), nutrient("sugars", "same")) == (
        WORSE, "Sugars: 8.0 g vs 5.1 g per 100 g (57% more than Cheerios)")


def test_less_but_not_by_the_25_percent_asked_for():
    assert line_for(record(sugars=4.4), record(), nutrient("sugars", "less", by=0.25)) == (
        WORSE, "Sugars: 4.4 g vs 5.1 g per 100 g (14% less than Cheerios; you asked for at least 25%)")


def test_sources_list_only_what_the_record_has():
    assert sources_checked(record(trace_tags=["en:nuts"])) == "allergen tags, traces and ingredient list"
    assert sources_checked(record(trace_tags=None)) == "allergen tags and ingredient list"


def test_lines_for_amounts_ingredients_and_diets():
    product = record(sugars=6.0, ingredient_tags=["en:oat"], analysis_tags=["en:vegan"])
    rows = [nutrient("sugars", "at_most", 8.0, must=True), nutrient("proteins", "at_least", 10.0, must=True),
            Requirement("ingredient", "en:e428", "absent", label="gelatine (E428)"),
            Requirement("ingredient", "en:oat", "present", label="oat"), nutrient("sodium", "at_most", 0.14),
            Requirement("diet", "vegan", "yes"), nutrient("sugars", "about", 5.0)]
    texts = [text for _, text in explain(product, record(), rows, "Yogurts")]
    assert "Sugars 6.0 g per 100 g (your limit: 8 g)" in texts
    assert "Protein 13 g per 100 g (your minimum: 10 g)" in texts
    assert "No gelatine (E428) in the ingredient list" in texts
    assert "Contains oat (ingredient list)" in texts
    assert "Sodium 487 mg per 100 g, above your limit of 140 mg" in texts
    assert "Vegan, according to Open Food Facts' ingredient analysis" in texts
    assert "Sugars 6.0 g per 100 g, not about the 5 g you asked for" in texts


def test_musts_come_first_and_missed_shoulds_say_why():
    product = record(allergen_peanuts=0, allergen_peanuts_sources="may contain", sugars=3.0)
    rows = [Requirement("allergen", "peanuts", "absent", must=False), nutrient("sugars", "less", must=True)]
    lines = explain(product, record(), rows, "Breakfast cereals")
    assert lines[0][0] == BETTER and lines[1] == (FAIL, "Contains peanuts (may contain)")


def test_missing_values_are_said_not_hidden():
    assert line_for(record(sugars=None), record(), nutrient("sugars", "less")) == (
        WORSE, "Sugars: not reported for this product")
    status, text = nutrient_line(record(sugars=2.0), record(sugars=None), nutrient("sugars", "less"), 0, "Cheerios")
    assert status == NOTE and "Cheerios doesn't report it" in text


def test_no_percentage_of_zero():
    status, text = line_for(record(proteins=3.0), record(proteins=0.0), nutrient("proteins", "more"))
    assert status == BETTER and "%" not in text and "more than Cheerios" in text


def test_different_bases_are_both_shown():
    _, text = line_for(record(sugars=2.0, basis="ml"), record(), nutrient("sugars", "less"))
    assert "2.0 g per 100 ml vs 5.1 g per 100 g" in text


def test_unmentioned_regressions_similarity_sizes_and_scores():
    product = record(sodium=0.7, ingredient_tags=["en:oat", "en:sugar", "en:salt"], nutriscore_grade="c",
                     nova_group=4.0)
    reference = record(ingredient_tags=["en:oat", "en:sugar"])
    texts = [t for _, t in explain(product, reference, [nutrient("sugars", "less")], "Breakfast cereals",
                                   other_sizes=2, worse={"sodium", "sugars"}, closeness=0.97)]
    assert "Note: sodium 700 mg vs 487 mg per 100 g, higher than Cheerios" in texts
    assert not any(t.startswith("Note: sugars") for t in texts)  # asked about, so not an extra note
    assert ("Very similar to Cheerios: closer to it than 97% of Breakfast cereals · shares 2 ingredients "
            "with Cheerios") in texts
    assert "Also sold in 2 other sizes" in texts
    assert "Nutri-Score C · NOVA group 4, as computed by Open Food Facts" in texts


@pytest.mark.parametrize("closeness, word", [(0.95, "Very similar"), (0.75, "Similar"), (0.2, "Loosely similar")])
def test_closeness_words(closeness, word):
    assert similarity_line(record(), record(), "Yogurts", "Cheerios", closeness)[1].startswith(f"{word} to Cheerios")
    assert similarity_line(record(), record(), "Yogurts", "Cheerios")[1] == "Same category: Yogurts"


def test_excluded_lines():
    assert excluded_line("contains milk (allergen list)") == (FAIL, "Contains milk (allergen list)")
    assert excluded_line("can't verify milk (no English ingredient list)")[0] == UNKNOWN
    assert excluded_line("can't tell whether it contains oat (no English ingredient list)")[0] == UNKNOWN


# ------------------------------------------------------------------ faithfulness

NUTRIENTS = ["sugars", "proteins", "sodium", "saturated_fat", "fiber", "energy_kcal"]
NUMBER = r"(\d+(?:\.\d)?) (g|mg|kcal)"
LINE = re.compile(rf"^(\w[\w ]*): {NUMBER}(?: per 100 (g|ml))? vs {NUMBER} per 100 (g|ml)"
                  r"(?: \((?:(\d+)%|under 1%)? ?(less|more) than [^;)]+(; you asked for at least 25%)?\)"
                  r"|, not (lower|higher) than .+|, (about the same) as .+)?$")


def shown_matches(value, shown, unit):
    """The shown number is the record's value under the formatting rules."""
    if unit == "mg":
        value = value * 1000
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


def test_every_number_in_every_nutrient_line_matches_the_records_and_the_verdict():
    rng = random.Random(7)
    checked = 0
    for _ in range(1000):
        product = {"basis": rng.choice(["g", "ml"]), **{n: random_value(rng) for n in NUTRIENTS}}
        reference = {"name": "Ref", "basis": rng.choice(["g", "ml"]), **{n: random_value(rng) for n in NUTRIENTS}}
        row = nutrient(rng.choice(NUTRIENTS), rng.choice(["less", "same", "more"]), by=rng.choice([0.0, 0.25]))
        p, o = product[row.target], reference[row.target]
        if o != o:
            continue  # the recommender sets such rows aside before ranking
        verdict, _ = constraints.verdict(product, row, reference)
        status, text = nutrient_line(product, reference, row, verdict, "Ref")
        if p != p:
            assert status == WORSE and "not reported for this product" in text
            continue
        match = LINE.match(text)
        assert match, text
        _, p_shown, p_unit, p_basis, o_shown, o_unit, o_basis, percent, word, short, not_word, same = match.groups()
        assert shown_matches(p, p_shown, p_unit) and shown_matches(o, o_shown, o_unit), text
        assert o_basis == reference["basis"] and (p_basis or o_basis) == product["basis"], text
        # The status says exactly what the check decided.
        assert (status in (BETTER, PASS)) == (verdict == constraints.PASS), text
        if same:
            assert abs(p - o) <= constraints.margin(row.target, o), text
        if word and o > 0 and percent is not None:
            assert int(percent) == round(abs(o - p) / o * 100), text
            assert word == ("less" if p < o else "more"), text
        if status == BETTER:
            assert p_shown != o_shown, text  # a better claim always comes with visibly different numbers
        checked += 1
    assert checked > 700


# ------------------------------------------------------------------ wording

BANNED = re.compile(r"\b(safe|healthy|healthier|recommended)\b", re.IGNORECASE)


@pytest.mark.parametrize("path", ["foodswap/explain.py", "foodswap/recommend.py", "foodswap/constraints.py",
                                  "app/streamlit_app.py"])
def test_no_banned_words_in_anything_shown_to_users(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body
                  and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    strings = [node.value for node in ast.walk(tree)
               if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings]
    offending = [s for s in strings if BANNED.search(s)]
    assert not offending
