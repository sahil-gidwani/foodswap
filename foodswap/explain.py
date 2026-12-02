"""Explanations built only from the two product records.

Every line is a fixed template filled with values from the records. Nothing is generated, no health
claims are made, and every number can be recomputed from the record (the faithfulness test in
tests/test_explain.py does exactly that).

Each line is (status, text), with status one of:
    "pass"     a requirement the product meets
    "fail"     a requirement it doesn't meet (a missed should, or in the "why excluded" list)
    "unknown"  a requirement that can't be checked (same)
    "better"   a nutrient that moves the way you asked
    "worse"    a nutrient that doesn't
    "note"     a fact worth knowing: an unmentioned nutrient that got worse, similarity, pack sizes, scores
"""

import math

import pandas as pd

from foodswap import constraints
from foodswap.constraints import shown as amount

NAMES = {"energy_kcal": "Calories", "fat": "Fat", "saturated_fat": "Saturated fat", "trans_fat": "Trans fat",
         "cholesterol": "Cholesterol", "carbohydrates": "Carbohydrates", "sugars": "Sugars",
         "added_sugars": "Added sugars", "fiber": "Fiber", "proteins": "Protein", "sodium": "Sodium",
         "calcium": "Calcium", "iron": "Iron"}
ITEMS = {"tree_nuts": "tree nuts", "soybeans": "soy", "eggs": "egg", "peanuts": "peanut", "molluscs": "molluscs",
         "crustaceans": "crustaceans", "sesame": "sesame"}
# Nutrients flagged when they get clearly worse although the request didn't mention them.
WATCH = ["sugars", "saturated_fat", "sodium"]
WORSE_BY = 0.25  # percentile points within the category

PASS, FAIL, UNKNOWN, BETTER, WORSE, NOTE = "pass", "fail", "unknown", "better", "worse", "note"
ICONS = {PASS: "✓", FAIL: "✗", UNKNOWN: "?", BETTER: "▲", WORSE: "▼", NOTE: "ℹ"}


def missing(value):
    return value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value)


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


def comparison(nutrient, product, reference):
    """'3.0 g vs 5.1 g per 100 g', or with two bases when the products are measured differently."""
    a, b = amount(nutrient, product.get(nutrient)), amount(nutrient, reference.get(nutrient))
    if (product.get("basis") or "g") == (reference.get("basis") or "g"):
        return f"{a} vs {b} {per(product)}"
    return f"{a} {per(product)} vs {b} {per(reference)}"


def change(p, o, reference_name):
    """'41% less than Cheerios'; no percentage of zero."""
    if o == 0:
        return f"{'less' if p < o else 'more'} than {reference_name}"
    percent = round(abs(o - p) / o * 100)
    return f"{f'{percent}%' if percent >= 1 else 'under 1%'} {'less' if p < o else 'more'} than {reference_name}"


def nutrient_line(product, reference, row, verdict, reference_name):
    """The line for a nutrient requirement; its status agrees with the verdict from constraints.check."""
    nutrient = row.target
    label = NAMES.get(nutrient, nutrient)
    p = product.get(nutrient)
    if missing(p):
        return WORSE, f"{label}: not reported for this product"
    if row.how in ("at_most", "about", "at_least"):
        asked = constraints.amount(nutrient, row.amount)
        text = f"{label} {amount(nutrient, p)} {per(product)}"
        if verdict == constraints.PASS:
            return PASS, text + {"at_most": f" (your limit: {asked})", "at_least": f" (your minimum: {asked})",
                                 "about": f" (about the {asked} you asked for)"}[row.how]
        return WORSE, text + {"at_most": f", above your limit of {asked}", "at_least": f", below your minimum of {asked}",
                              "about": f", not about the {asked} you asked for"}[row.how]
    o = reference.get(nutrient)
    if missing(o):
        return NOTE, f"{label}: {amount(nutrient, p)} {per(product)}; {reference_name} doesn't report it"
    text = f"{label}: {comparison(nutrient, product, reference)}"
    if row.how == "same":
        if verdict == constraints.PASS:
            return PASS, f"{text}, about the same as {reference_name}"
        return WORSE, f"{text} ({change(p, o, reference_name)})"
    if verdict == constraints.PASS:
        return BETTER, f"{text} ({change(p, o, reference_name)})"
    direction = -1 if row.how == "less" else 1
    if abs(p - o) <= constraints.margin(nutrient, o):
        return WORSE, f"{text}, about the same as {reference_name}"
    if direction * (p - o) > 0:
        return WORSE, f"{text} ({change(p, o, reference_name)}; you asked for at least {row.by:.0%})"
    return WORSE, f"{text}, not {'lower' if direction < 0 else 'higher'} than {reference_name}"


def requirement_line(product, reference, row, verdict, reason, reference_name):
    """The line for one requirement, for a product shown as a result."""
    if row.kind == "nutrient":
        return nutrient_line(product, reference, row, verdict, reference_name)
    if verdict != constraints.PASS:
        return excluded_line(reason)
    if row.kind == "allergen":
        return PASS, f"No {item(row.target)} declared ({sources_checked(product)} checked)"
    if row.kind == "ingredient":
        what = constraints.name(row)
        return PASS, f"No {what} in the ingredient list" if row.how == "absent" else f"Contains {what} (ingredient list)"
    return PASS, f"{constraints.name(row).capitalize()}, according to Open Food Facts' ingredient analysis"


def regression_notes(product, reference, rows, worse, reference_name):
    """Unmentioned nutrients that are clearly worse; `worse` names them (computed by the recommender)."""
    asked = {row.target for row in rows if row.kind == "nutrient"}
    return [(NOTE, f"Note: {NAMES[n].lower()} {comparison(n, product, reference)}, higher than {reference_name}")
            for n in WATCH if n in worse and n not in asked]


def similarity_line(product, reference, category_label, reference_name, closeness=None):
    """How alike the two products are: how close in the category, and the ingredients they share."""
    shared = set(tags(product.get("ingredient_tags"))) & set(tags(reference.get("ingredient_tags")))
    if closeness is None:
        text = f"Same category: {category_label}"
    else:
        word = "Very similar" if closeness >= 0.9 else "Similar" if closeness >= 0.7 else "Loosely similar"
        text = f"{word} to {reference_name}: closer to it than {math.floor(closeness * 100)}% of {category_label}"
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


def explain(product, reference, rows, category_label, other_sizes=0, worse=(), closeness=None, verdicts=None):
    """Every explanation line for one result, in display order: musts, shoulds, then notes.

    `verdicts` holds (verdict, reason) per row for this product; when missing they are worked out here.
    """
    reference_name = reference.get("name") or "your product"
    if verdicts is None:
        verdicts = [constraints.verdict(product, row, reference) for row in rows]
    order = sorted(range(len(rows)), key=lambda i: not rows[i].must)
    lines = [requirement_line(product, reference, rows[i], *verdicts[i], reference_name) for i in order]
    lines += regression_notes(product, reference, rows, worse, reference_name)
    lines.append(similarity_line(product, reference, category_label, reference_name, closeness))
    if other_sizes:
        lines.append((NOTE, f"Also sold in {other_sizes} other size{'s' if other_sizes != 1 else ''}"))
    scores = scores_line(product)
    if scores:
        lines.append(scores)
    return lines


def excluded_line(reason):
    """A reason from constraints.check, as a line."""
    return (UNKNOWN if reason.startswith("can't") else FAIL), reason[0].upper() + reason[1:]
