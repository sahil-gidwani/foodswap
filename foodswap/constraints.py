"""Requirements: what every substitute must meet, and what it should meet.

A request is a list of rows (schema.Requirement): what (an allergen, an ingredient, a diet or a
nutrient), how (not in it or in it; less than, about the same as or more than your product; at
most, about or at least an amount) and whether it is a must or a should.

For each product and row the verdict is FAIL, PASS or UNKNOWN:
allergen    the allergen check's verdict (allergens.verdicts)
ingredient  found if an ingredient tag names it (Open Food Facts lists every parent group with each
            ingredient, so "palm oil" also finds the palm oils filed under it) or the ingredient text
            does, under its own name or another name labels use for it (ALSO_CALLED). "Not in it"
            passes only with a usable ingredient list and "in it" fails only with one; anything else
            is UNKNOWN
diet        Open Food Facts' own ingredient analysis: vegan, not vegan, or unclear (UNKNOWN)
nutrient    compared with your product or with an amount; a missing value is UNKNOWN

"About the same" means within 10%, or within what label rounding hides for small amounts (half a
gram, 5 mg of sodium, 5 kcal). "Less" and "more" mean clearly less or more: outside that band.

Every result passes every must. Shoulds remove nothing; they decide which products come first.
UNKNOWN never counts as meeting a row.
"""

import re

import numpy as np
import pandas as pd

from foodswap import allergens
from foodswap.allergens import FREE_FROM, phrases
from foodswap.schema import Verdict

PASS, FAIL, UNKNOWN = int(Verdict.PASS), int(Verdict.FAIL), int(Verdict.UNKNOWN)

ALLERGEN_NAMES = {"milk": "milk", "eggs": "eggs", "fish": "fish", "crustaceans": "crustaceans",
                  "molluscs": "molluscs", "tree_nuts": "tree nuts", "peanuts": "peanuts", "wheat": "wheat",
                  "gluten": "gluten", "soybeans": "soy", "sesame": "sesame"}
DIETS = {"vegan": ("en:vegan", "en:non-vegan"), "vegetarian": ("en:vegetarian", "en:non-vegetarian")}
ANIMAL_ALLERGENS = {"vegan": {"en:milk", "en:eggs", "en:fish", "en:crustaceans", "en:molluscs"},
                    "vegetarian": {"en:fish", "en:crustaceans", "en:molluscs"}}

# The nutrients people can pick: those reported for at least half the products. Masses are stored in grams.
NUTRIENT_NAMES = {"energy_kcal": "calories", "fat": "fat", "saturated_fat": "saturated fat",
                  "trans_fat": "trans fat", "cholesterol": "cholesterol", "carbohydrates": "carbohydrates",
                  "sugars": "sugar", "fiber": "fiber", "proteins": "protein", "sodium": "sodium",
                  "calcium": "calcium", "iron": "iron"}
MILLIGRAMS = {"sodium", "cholesterol", "calcium", "iron"}

SAME_WITHIN = 0.10
# Label rounding: values this close can print the same on a package, so they never count as different.
ROUNDING = {"energy_kcal": 5.0, "sodium": 0.005, "cholesterol": 0.002, "calcium": 0.005, "iron": 0.0005}
GRAMS_ROUNDING = 0.5

UNKNOWN_REASONS = {
    "no_ingredients": "no English ingredient list",
    "not_parsed": "ingredient list not parsed",
    "low_recognition": "too few ingredients recognized",
    "name": "the name mentions it but the ingredient list doesn't",
    "flour": "a flour whose grain isn't named",
}

# Names labels use for an ingredient that Open Food Facts files elsewhere or doesn't recognize, searched for
# in the ingredient text. "Glucose-fructose" is Canada's name for high fructose corn syrup, palm kernel oil
# has its own branch of the taxonomy, and "high fructose corn" still matches when a typo splits off "syrup".
ALSO_CALLED = {
    "en:high-fructose-corn-syrup": ["glucose fructose", "high fructose corn", "hfcs"],
    "en:palm-oil-and-fat": ["palm oil", "palm fat", "palm fruit oil", "palm kernel", "palm olein", "palmolein",
                            "palm stearin", "palm shortening"],
    "en:artificial-flavouring": ["artificial flavor", "artificially flavored", "artificial and natural flavor",
                                 "natural and artificial flavor", "artificial & natural flavor",
                                 "natural & artificial flavor"],
}


# ---------------------------------------------------------------- words

def name(row):
    """What a row is about, in words: "peanuts", "palm oil", "vegan", "sugar"."""
    if row.label:
        return row.label
    if row.kind == "allergen":
        return ALLERGEN_NAMES.get(row.target, row.target.replace("_", " "))
    if row.kind == "nutrient":
        return NUTRIENT_NAMES.get(row.target, row.target.replace("_", " "))
    return row.target.split(":", 1)[-1].replace("-", " ")


def amount(nutrient, value):
    """An amount someone typed: "8 g", "140 mg", "200 kcal"."""
    if nutrient == "energy_kcal":
        return f"{value:g} kcal"
    if nutrient in MILLIGRAMS:
        return f"{value * 1000:g} mg"
    return f"{value:g} g"


def shown(nutrient, value):
    """A value from a record as it is shown: one decimal below 10, whole numbers from 10, in mg for
    sodium, cholesterol and minerals, in kcal for energy and in grams otherwise."""
    if value is None or pd.isna(value):
        return "not reported"
    if nutrient in MILLIGRAMS:
        milligrams = value * 1000
        return f"{milligrams:.1f} mg" if milligrams < 10 else f"{milligrams:.0f} mg"
    if nutrient == "energy_kcal":
        return f"{value:.0f} kcal"
    return f"{value:.1f} g" if value < 10 else f"{value:.0f} g"


def describe(row):
    """A short name for a row, used for chips, columns and reasons: "no peanuts", "less sugar than yours"."""
    what = name(row)
    if row.kind == "allergen":
        return f"no {what}"
    if row.kind == "ingredient":
        return f"no {what}" if row.how == "absent" else f"contains {what}"
    if row.kind == "diet":
        return what
    if row.how in ("less", "more"):
        word = "fewer" if row.how == "less" and row.target == "energy_kcal" else row.how
        return f"{f'at least {row.by:.0%} ' if row.by else ''}{word} {what} than yours"
    if row.how == "same":
        return f"about the same {what} as yours"
    sign = {"at_most": "≤", "about": "≈", "at_least": "≥"}[row.how]
    return f"{what} {sign} {amount(row.target, row.amount)}"


def sentence(rows):
    """The rows as the short words someone would type into a keyword search box: "no peanuts, less sugar"."""
    return ", ".join(describe(row).removesuffix(" than yours").removesuffix(" as yours") for row in rows)


# ---------------------------------------------------------------- verdicts

def tag_set(value):
    """The tags in one record's field: parquet gives arrays, hand-made records give lists, missing gives none."""
    return set(value) if isinstance(value, (list, tuple, np.ndarray)) else set()


def tag_hits(tag_lists, tag):
    """True where a list of tags contains the tag."""
    if len(tag_lists) == 0:
        return np.zeros(0, dtype=bool)
    exploded = tag_lists.explode()
    hits = exploded.eq(tag).groupby(level=0).any()
    return hits.reindex(tag_lists.index, fill_value=False).to_numpy(dtype=bool)


def text_hits(texts, words):
    """True where the text mentions any of the words, after free-from claims are removed."""
    if len(texts) == 0 or not words:
        return np.zeros(len(texts), dtype=bool)
    text = texts.where(texts.map(lambda t: isinstance(t, str)), "").str.lower()
    text = text.str.replace(FREE_FROM, " freefrom ", regex=True)
    return text.str.contains(phrases(words), regex=True).to_numpy(dtype=bool)


def ingredient_words(row):
    """The words an ingredient goes by in ingredient text: its id, its shown name, the other names labels use
    for it, and US spellings ("flavouring" is "flavoring" on US labels)."""
    words = {row.target.split(":", 1)[-1].replace("-", " "), *ALSO_CALLED.get(row.target, [])}
    if row.label:
        words.add(re.sub(r"\s*\(.*\)$", "", row.label).lower())
    words |= {w.replace("flavour", "flavor").replace("colour", "color") for w in words}
    return sorted(w for w in words if len(w) >= 3)


def checks_of(products):
    return products.get("ingredients_check", pd.Series("ok", index=products.index)).fillna("ok")


def allergen_verdicts(products, row):
    """The allergen check's verdicts, and a reason for each FAIL or UNKNOWN."""
    stored = products[f"allergen_{row.target}"].to_numpy(dtype=int)
    verdicts = allergens.verdicts(products, row.target)
    sources = products.get(f"allergen_{row.target}_sources", pd.Series("", index=products.index)).fillna("")
    what = name(row)
    reasons = []
    for verdict, before, source, check in zip(verdicts, stored, sources, checks_of(products)):
        if verdict == FAIL:
            reasons.append(f"contains {what} ({source.replace('+', ', ') or 'record'})")
        elif verdict == UNKNOWN:
            why = "flour" if before == PASS else "name" if source == "name" or check == "ok" else check
            reasons.append(f"can't verify {what} ({UNKNOWN_REASONS.get(why, why)})")
        else:
            reasons.append(None)
    return verdicts, reasons


def ingredient_verdicts(products, row):
    in_tags = tag_hits(products.get("ingredient_tags", pd.Series([[]] * len(products), index=products.index)),
                       row.target)
    in_text = text_hits(products.get("ingredients_text", pd.Series(None, index=products.index, dtype=object)),
                        ingredient_words(row))
    found = in_tags | in_text
    usable = (checks_of(products) == "ok").to_numpy()
    what = name(row)
    verdicts, reasons = [], []
    for hit, tag_hit, ok, check in zip(found, in_tags, usable, checks_of(products)):
        why = UNKNOWN_REASONS.get(check, check)
        if row.how == "absent":
            if hit:
                verdicts.append(FAIL)
                reasons.append(f"contains {what} ({'ingredient list' if tag_hit else 'ingredient text'})")
            elif not ok:
                verdicts.append(UNKNOWN)
                reasons.append(f"can't verify {what} ({why})")
            else:
                verdicts.append(PASS)
                reasons.append(None)
        else:
            if hit:
                verdicts.append(PASS)
                reasons.append(None)
            elif not ok:
                verdicts.append(UNKNOWN)
                reasons.append(f"can't tell whether it contains {what} ({why})")
            else:
                verdicts.append(FAIL)
                reasons.append(f"doesn't contain {what} (ingredient list checked)")
    return np.array(verdicts, dtype=int), reasons


def diet_verdicts(products, row):
    """Open Food Facts' ingredient analysis, except that a record declaring an animal allergen (milk for
    vegan, fish for vegetarian) can't be shown to fit the diet, whatever the analysis says."""
    yes, no = DIETS[row.target]
    tags = products.get("analysis_tags", pd.Series([[]] * len(products), index=products.index))
    verdicts = np.where(tag_hits(tags, yes), PASS, np.where(tag_hits(tags, no), FAIL, UNKNOWN)).astype(int)
    declared = products.get("allergen_tags", pd.Series([[]] * len(products), index=products.index))
    what = name(row)
    reasons = []
    for i, tags_of_one in enumerate(declared):
        animal = sorted(ANIMAL_ALLERGENS[row.target] & tag_set(tags_of_one))
        if verdicts[i] == PASS and animal:
            verdicts[i] = UNKNOWN
            reasons.append(f"can't verify {what} (the record declares {', '.join(t.split(':', 1)[1] for t in animal)})")
        else:
            reasons.append(None if verdicts[i] == PASS else
                           f"not {what} (Open Food Facts' ingredient analysis)" if verdicts[i] == FAIL else
                           f"can't verify {what} (Open Food Facts' ingredient analysis is unclear)")
    return verdicts, reasons


def values_of(products, nutrient):
    if nutrient not in products:
        return np.full(len(products), np.nan)
    return pd.to_numeric(products[nutrient], errors="coerce").to_numpy(dtype=float)


def base_value(row, reference):
    """What a nutrient row compares with: your product's value, or the amount typed. NaN if missing."""
    if row.how in ("less", "same", "more"):
        value = None if reference is None else reference.get(row.target)
        return float(pd.to_numeric(pd.Series([value], dtype=object), errors="coerce").iloc[0])
    return float(row.amount) if row.amount is not None else float("nan")


def margin(nutrient, base):
    """How far apart two values can be and still count as about the same."""
    return max(SAME_WITHIN * abs(base), ROUNDING.get(nutrient, GRAMS_ROUNDING))


def meets(row, values, base):
    """Which values meet a nutrient row, compared with `base`."""
    band = margin(row.target, base)
    if row.how == "less":
        ok = values < base - band
        if row.by:
            ok &= values <= base * (1 - row.by)
    elif row.how == "more":
        ok = values > base + band
        if row.by:
            ok &= values >= base * (1 + row.by)
    elif row.how in ("same", "about"):
        ok = np.abs(values - base) <= band
    elif row.how == "at_most":
        ok = values <= base
    elif row.how == "at_least":
        ok = values >= base
    else:
        raise ValueError(f"Unknown way to compare {row.how!r}")
    return ok


def nutrient_verdicts(products, row, reference=None):
    values = values_of(products, row.target)
    base = base_value(row, reference)
    if np.isnan(base):
        raise ValueError(f"Nothing to compare {row.target} with: your product doesn't report it and no amount was given")
    verdicts = np.where(np.isnan(values), UNKNOWN, np.where(meets(row, values, base), PASS, FAIL)).astype(int)
    what, nutrient = name(row), row.target
    reasons = []
    for verdict, value in zip(verdicts, values):
        if verdict == PASS:
            reasons.append(None)
        elif verdict == UNKNOWN:
            reasons.append(f"can't verify {what} (not reported)")
        elif row.how in ("less", "same", "more"):
            reasons.append(f"not {describe(row)} ({shown(nutrient, value)} vs {shown(nutrient, base)})")
        elif row.how == "at_most":
            reasons.append(f"over your {what} limit ({shown(nutrient, value)}, limit {amount(nutrient, base)})")
        elif row.how == "at_least":
            reasons.append(f"under your {what} minimum ({shown(nutrient, value)}, minimum {amount(nutrient, base)})")
        else:
            reasons.append(f"not about {amount(nutrient, base)} of {what} ({shown(nutrient, value)})")
    return verdicts, reasons


def verdicts_for(products, row, reference=None):
    """(verdicts, reasons) for every product: a reason for each FAIL or UNKNOWN, None for each PASS."""
    if row.kind == "allergen":
        return allergen_verdicts(products, row)
    if row.kind == "ingredient":
        return ingredient_verdicts(products, row)
    if row.kind == "diet":
        return diet_verdicts(products, row)
    if row.kind == "nutrient":
        return nutrient_verdicts(products, row, reference)
    raise ValueError(f"Unknown requirement kind {row.kind!r}")


def verdict(product, row, reference=None):
    """(verdict, reason) for one product record."""
    verdicts, reasons = verdicts_for(pd.DataFrame([dict(product)]), row, reference)
    return int(verdicts[0]), reasons[0]


def check(products: pd.DataFrame, rows, reference=None) -> pd.DataFrame:
    """One row per product, on the same index.

    Columns: one verdict column per requirement (named by describe()); "eligible": passes every must;
    "missed": how many shoulds it doesn't meet; "reason": for products that fail a must, the first
    FAIL reason, else the first UNKNOWN reason.
    """
    result = pd.DataFrame(index=products.index)
    fail_reason = pd.Series([None] * len(products), index=products.index, dtype=object)
    unknown_reason = fail_reason.copy()
    eligible = np.ones(len(products), dtype=bool)
    missed = np.zeros(len(products), dtype=int)
    for row in rows:
        verdicts, reasons = verdicts_for(products, row, reference)
        result[describe(row)] = verdicts
        if row.must:
            reasons = pd.Series(reasons, index=products.index, dtype=object)
            failed, unknown = verdicts == FAIL, verdicts == UNKNOWN
            fail_reason = fail_reason.where(fail_reason.notna() | ~failed, reasons)
            unknown_reason = unknown_reason.where(unknown_reason.notna() | ~unknown, reasons)
            eligible &= verdicts == PASS
        else:
            missed += verdicts != PASS
    result["eligible"] = eligible
    result["missed"] = missed
    result["reason"] = fail_reason.where(fail_reason.notna(), unknown_reason).where(~eligible, None)
    return result


def counts(verdicts: pd.DataFrame, rows) -> dict:
    """How many products meet, fail or can't be checked for each row."""
    summary = {}
    for row in rows:
        column = verdicts[describe(row)]
        summary[describe(row)] = {"pass": int((column == PASS).sum()), "fail": int((column == FAIL).sum()),
                                  "unknown": int((column == UNKNOWN).sum())}
    return summary


# ---------------------------------------------------------------- what people can pick

def ingredient_names(ingredients, additives=None):
    """English names for ingredient tags, from the ingredient taxonomy; E-numbers get their additive
    name, so "en:e428" is "gelatine (E428)" rather than "E428"."""
    names = {tag: node["name"]["en"] for tag, node in ingredients.items() if node.get("name", {}).get("en")}
    for tag, node in (additives or {}).items():
        code, _, common = node.get("name", {}).get("en", "").partition(" - ")
        if common:
            names[tag] = f"{common.lower()} ({code})"
    return names


def ingredient_vocabulary(products, names=None, limit=2000, min_products=5):
    """The ingredients people can pick, most common first: {tag: (name, products containing it)}."""
    if "ingredient_tags" not in products or products.empty:
        return {}
    counts = products.ingredient_tags.explode().dropna().value_counts()
    counts = counts[counts >= min_products].head(limit)
    names = names or {}
    return {tag: (names.get(tag) or tag.split(":", 1)[-1].replace("-", " "), int(n)) for tag, n in counts.items()}
