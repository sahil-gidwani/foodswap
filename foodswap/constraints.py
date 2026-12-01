"""Step 4 of the proposal: hard constraints. Every result must pass every one.

For each product and constraint the verdict is FAIL, PASS or UNKNOWN (docs/07, D-007):

allergen    the verdict the data build already stored in allergen_<name> (see allergens.py)
ingredient  FAIL if an ingredient tag or the ingredient text names it; PASS only with a usable
            ingredient list (the same rule as allergens); UNKNOWN otherwise
max / min   FAIL if the value breaks the limit; UNKNOWN if the value is missing

A product is eligible only if every verdict is PASS. UNKNOWN is never eligible unless the caller
asks for it explicitly (the U1 ablation); it is never relaxed silently.
"""

import numpy as np
import pandas as pd

from foodswap.allergens import FREE_FROM, phrases
from foodswap.schema import Verdict

# Ingredients that can be excluded besides allergens: Open Food Facts ingredient ids, and words
# searched for in the ingredient text (whole words; a trailing * also matches longer words).
INGREDIENTS = {
    "palm oil": {"tags": ["en:palm-oil", "en:palm-kernel-oil", "en:palm-fat", "en:palm-kernel-fat"],
                 "words": ["palm oil", "palm kernel oil", "palm fat", "palm kernel fat", "palmolein", "palm olein"]},
    "high fructose corn syrup": {"tags": ["en:high-fructose-corn-syrup", "en:glucose-fructose-syrup"],
                                 "words": ["high fructose corn syrup", "hfcs", "glucose fructose syrup",
                                           "isoglucose"]},
    "gelatin": {"tags": ["en:gelatin", "en:gelatine", "en:e441", "en:beef-gelatin", "en:pork-gelatin", "en:fish-gelatine", "en:kosher-gelatin", "en:gelatin-powder"], "words": ["gelatin", "gelatine"]},
    "aspartame": {"tags": ["en:e951"], "words": ["aspartame"]},
    "sucralose": {"tags": ["en:e955"], "words": ["sucralose"]},
    "artificial sweeteners": {"tags": ["en:e950", "en:e951", "en:e952", "en:e954", "en:e955", "en:e961", "en:e962"],
                              "words": ["aspartame", "sucralose", "acesulfame*", "saccharin*", "neotame",
                                        "advantame", "cyclamate*"]},
    "carrageenan": {"tags": ["en:e407", "en:e407a", "en:carrageenan"], "words": ["carrageenan*"]},
}
PATTERNS = {name: phrases(spec["words"]) for name, spec in INGREDIENTS.items()}

UNKNOWN_REASONS = {
    "no_ingredients": "no English ingredient list",
    "not_parsed": "ingredient list not parsed",
    "low_recognition": "too few ingredients recognized",
    "name": "the name mentions it but the ingredient list doesn't",
}
LABELS = {"saturated_fat": "saturated fat", "added_sugars": "added sugar", "proteins": "protein",
          "energy_kcal": "calories", "sugars": "sugar", "tree_nuts": "tree nuts"}


def label(target):
    return LABELS.get(target, target.replace("_", " "))


def describe(constraint):
    """A short name for a constraint, used as a column name and in reasons."""
    if constraint.kind in ("allergen", "ingredient"):
        return f"no {label(constraint.target)}"
    sign = "≤" if constraint.kind == "max" else "≥"
    return f"{label(constraint.target)} {sign} {amount(constraint.target, constraint.value)}"


def amount(nutrient, value):
    if nutrient == "energy_kcal":
        return f"{value:g} kcal"
    if nutrient == "sodium" and value < 1:
        return f"{value * 1000:g} mg"
    return f"{value:g} g"


def allergen_verdicts(products, allergen):
    """The stored verdicts, and a reason for each FAIL or UNKNOWN."""
    verdicts = products[f"allergen_{allergen}"].to_numpy(dtype=int)
    sources = products.get(f"allergen_{allergen}_sources", pd.Series("", index=products.index)).fillna("")
    checks = products.get("ingredients_check", pd.Series("ok", index=products.index)).fillna("ok")
    name = label(allergen)
    reasons = []
    for verdict, source, check in zip(verdicts, sources, checks):
        if verdict == Verdict.FAIL:
            reasons.append(f"contains {name} ({source.replace('+', ', ') or 'record'})")
        elif verdict == Verdict.UNKNOWN:
            why = "name" if source == "name" or check == "ok" else check
            reasons.append(f"can't verify {name}: {UNKNOWN_REASONS.get(why, why)}")
        else:
            reasons.append(None)
    return verdicts, reasons


def ingredient_verdicts(products, ingredient):
    spec = INGREDIENTS[ingredient]
    tags = set(spec["tags"])
    pattern = PATTERNS[ingredient]
    checks = products.get("ingredients_check", pd.Series("ok", index=products.index)).fillna("ok")
    verdicts, reasons = [], []
    for ingredient_tags, text, check in zip(products.ingredient_tags, products.ingredients_text, checks):
        in_tags = any(t in tags for t in ingredient_tags)
        in_text = isinstance(text, str) and pattern.search(FREE_FROM.sub(" freefrom ", text.lower()))
        if in_tags or in_text:
            verdicts.append(Verdict.FAIL)
            reasons.append(f"contains {ingredient} ({'ingredient' if in_tags else 'ingredient text'})")
        elif check != "ok":
            verdicts.append(Verdict.UNKNOWN)
            reasons.append(f"can't verify {ingredient}: {UNKNOWN_REASONS.get(check, check)}")
        else:
            verdicts.append(Verdict.PASS)
            reasons.append(None)
    return np.array(verdicts, dtype=int), reasons


def limit_verdicts(products, constraint):
    nutrient, limit = constraint.target, constraint.value
    name = label(nutrient)
    if nutrient not in products:
        values = np.full(len(products), np.nan)
    else:
        values = pd.to_numeric(products[nutrient], errors="coerce").to_numpy(dtype=float)
    missing = np.isnan(values)
    broken = (values > limit) if constraint.kind == "max" else (values < limit)
    verdicts = np.where(missing, Verdict.UNKNOWN, np.where(broken, Verdict.FAIL, Verdict.PASS)).astype(int)
    word = "over" if constraint.kind == "max" else "under"
    reasons = [
        f"can't verify {name}: not reported" if v == Verdict.UNKNOWN
        else f"{name} {amount(nutrient, x)} is {word} the limit of {amount(nutrient, limit)}" if v == Verdict.FAIL
        else None
        for v, x in zip(verdicts, values)
    ]
    return verdicts, reasons


def verdicts_for(products, constraint):
    if constraint.kind == "allergen":
        return allergen_verdicts(products, constraint.target)
    if constraint.kind == "ingredient":
        if constraint.target not in INGREDIENTS:
            raise ValueError(f"Unknown ingredient {constraint.target!r}; choose from {sorted(INGREDIENTS)}")
        return ingredient_verdicts(products, constraint.target)
    if constraint.kind in ("max", "min"):
        return limit_verdicts(products, constraint)
    raise ValueError(f"Unknown constraint kind {constraint.kind!r}")


def check(products: pd.DataFrame, hard, unknown_ok: bool = False) -> pd.DataFrame:
    """One row per product, on the same index.

    Columns: one verdict column per constraint (named by describe()), "eligible", and "reason":
    the first FAIL reason, else the first UNKNOWN reason, else None.
    """
    result = pd.DataFrame(index=products.index)
    fail_reason = pd.Series([None] * len(products), index=products.index, dtype=object)
    unknown_reason = fail_reason.copy()
    eligible = np.ones(len(products), dtype=bool)
    for constraint in hard:
        verdicts, reasons = verdicts_for(products, constraint)
        result[describe(constraint)] = verdicts
        reasons = pd.Series(reasons, index=products.index, dtype=object)
        failed = verdicts == Verdict.FAIL
        unknown = verdicts == Verdict.UNKNOWN
        fail_reason = fail_reason.where(fail_reason.notna() | ~failed, reasons)
        unknown_reason = unknown_reason.where(unknown_reason.notna() | ~unknown, reasons)
        eligible &= ~failed & (unknown_ok | ~unknown)
    result["eligible"] = eligible
    result["reason"] = fail_reason.where(fail_reason.notna(), unknown_reason).where(~eligible, None)
    return result


def counts(verdicts: pd.DataFrame, hard) -> dict:
    """For the "why so few results?" line: how many products failed or couldn't be verified per constraint."""
    summary = {}
    for constraint in hard:
        column = verdicts[describe(constraint)]
        summary[describe(constraint)] = {
            "fail": int((column == Verdict.FAIL).sum()),
            "unknown": int((column == Verdict.UNKNOWN).sum()),
            "pass": int((column == Verdict.PASS).sum()),
        }
    return summary
