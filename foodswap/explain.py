"""Step 7 of the proposal: explanations built only from the two product records.

Every line is a fixed template filled with values from the records (docs/08 section 2). Nothing is
generated, no health claims are made, and every number can be recomputed from the record (the
faithfulness test in tests/test_explain.py does exactly that).

Each line is (status, text), with status one of:
    "pass"     a hard constraint the product meets
    "fail"     a hard constraint it breaks (only in the "why excluded" list)
    "unknown"  a hard constraint that can't be checked (only in the "why excluded" list)
    "better"   a goal the product meets
    "worse"    a goal it doesn't meet
    "note"     a fact worth knowing: an unmentioned nutrient that got worse, similarity, pack sizes, scores
"""

import math

import pandas as pd

NAMES = {"energy_kcal": "Calories", "fat": "Fat", "saturated_fat": "Saturated fat", "carbohydrates": "Carbohydrates",
         "sugars": "Sugars", "added_sugars": "Added sugars", "fiber": "Fiber", "proteins": "Protein",
         "sodium": "Sodium"}
ITEMS = {"tree_nuts": "tree nuts", "soybeans": "soy", "eggs": "egg", "peanuts": "peanut", "molluscs": "molluscs",
         "crustaceans": "crustaceans", "sesame": "sesame"}
# Nutrients flagged when they get clearly worse although the request didn't mention them (docs/06 6.2).
WATCH = ["sugars", "saturated_fat", "sodium"]
WORSE_BY = 0.25  # percentile points within the category

PASS, FAIL, UNKNOWN, BETTER, WORSE, NOTE = "pass", "fail", "unknown", "better", "worse", "note"
ICONS = {PASS: "✓", FAIL: "✗", UNKNOWN: "?", BETTER: "▲", WORSE: "▼", NOTE: "ℹ"}


def missing(value):
    return value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value)


def amount(nutrient, value):
    """Grams with one decimal below 10 g and whole numbers from 10 g; sodium in mg; energy in kcal."""
    if missing(value):
        return "not reported"
    if nutrient == "sodium":
        return f"{value * 1000:.0f} mg"
    if nutrient == "energy_kcal":
        return f"{value:.0f} kcal"
    return f"{value:.1f} g" if value < 10 else f"{value:.0f} g"


def per(product):
    return f"per 100 {product.get('basis') or 'g'}"


def item(target):
    return ITEMS.get(target, target.replace("_", " "))


def tags(value):
    """A tag list from a record: parquet gives numpy arrays, hand-made records give lists, missing gives []."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return []
    return list(value)


def sources_checked(product):
    """Only the sources this record actually has."""
    sources = ["allergen tags"]
    if tags(product.get("trace_tags")):
        sources.append("traces")
    sources.append("ingredient list")
    return ", ".join(sources[:-1]) + " and " + sources[-1]


def constraint_line(product, constraint):
    """The line for a hard constraint the product meets."""
    if constraint.kind == "allergen":
        return PASS, f"No {item(constraint.target)} declared ({sources_checked(product)} checked)"
    if constraint.kind == "ingredient":
        return PASS, f"No {constraint.target} in the ingredient list"
    nutrient = constraint.target
    word = "limit" if constraint.kind == "max" else "minimum"
    return PASS, (f"{NAMES.get(nutrient, nutrient)} {amount(nutrient, product.get(nutrient))} {per(product)} "
                  f"(your {word}: {amount(nutrient, constraint.value)})")


def comparison(nutrient, product, reference):
    """'3.0 g vs 5.1 g per 100 g', or with two bases when the products are measured differently."""
    a, b = amount(nutrient, product.get(nutrient)), amount(nutrient, reference.get(nutrient))
    if (product.get("basis") or "g") == (reference.get("basis") or "g"):
        return f"{a} vs {b} {per(product)}"
    return f"{a} {per(product)} vs {b} {per(reference)}"


def goal_line(product, reference, goal, reference_name):
    nutrient = goal.nutrient
    name = NAMES.get(nutrient, nutrient)
    p, o = product.get(nutrient), reference.get(nutrient)
    if missing(p):
        return WORSE, f"{name}: not reported for this product"
    if missing(o):
        return NOTE, f"{name}: {amount(nutrient, p)} {per(product)}; {reference_name} doesn't report it"
    text = f"{name}: {comparison(nutrient, product, reference)}"
    if amount(nutrient, p) == amount(nutrient, o):
        # The difference doesn't survive rounding; claiming "less" next to two equal numbers would mislead.
        return NOTE, f"{text}, about the same as {reference_name}"
    if goal.direction * (p - o) <= 0:
        return WORSE, f"{text}, not {'lower' if goal.direction < 0 else 'higher'} than {reference_name}"
    if o == 0:
        return BETTER, text  # no percentage of zero
    percent = round(abs(o - p) / o * 100)
    shown = f"{percent}%" if percent >= 1 else "under 1%"
    return BETTER, f"{text} ({shown} {'less' if p < o else 'more'} than {reference_name})"


def regression_notes(product, reference, request, worse, reference_name):
    """Unmentioned nutrients that are clearly worse; `worse` names them (computed by the recommender)."""
    asked = {g.nutrient for g in request.goals} | {c.target for c in request.hard}
    return [(NOTE, f"Note: {NAMES[n].lower()} {comparison(n, product, reference)}, higher than {reference_name}")
            for n in WATCH if n in worse and n not in asked]


def similarity_line(product, reference, category_label, reference_name):
    shared = set(tags(product.get("ingredient_tags"))) & set(tags(reference.get("ingredient_tags")))
    text = f"Same category: {category_label}"
    if shared:
        text += f" · shares {len(shared)} ingredient{'s' if len(shared) != 1 else ''} with {reference_name}"
    return NOTE, text


def scores_line(product):
    parts = []
    grade, nova = product.get("nutriscore_grade"), product.get("nova_group")
    if isinstance(grade, str) and grade:
        parts.append(f"Nutri-Score {grade.upper()}")
    if not missing(nova):
        parts.append(f"NOVA group {int(nova)}")
    return (NOTE, " · ".join(parts) + ", as computed by Open Food Facts") if parts else None


def explain(product, reference, request, category_label, other_sizes=0, worse=()):
    """Every explanation line for one result, in display order."""
    reference_name = reference.get("name") or "your product"
    lines = [constraint_line(product, c) for c in request.hard]
    lines += [goal_line(product, reference, g, reference_name) for g in request.goals]
    lines += regression_notes(product, reference, request, worse, reference_name)
    lines.append(similarity_line(product, reference, category_label, reference_name))
    if other_sizes:
        lines.append((NOTE, f"Also sold in {other_sizes} other size{'s' if other_sizes != 1 else ''}"))
    scores = scores_line(product)
    if scores:
        lines.append(scores)
    return lines


def excluded_line(reason):
    """A why-not reason from constraints.check, as a line."""
    return (UNKNOWN if reason.startswith("can't verify") else FAIL), reason[0].upper() + reason[1:]
