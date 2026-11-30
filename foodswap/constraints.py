"""Hard constraints: a product is eligible only if every one passes. Missing data never passes.

Allergens use allergens.check (FAIL, PASS or UNKNOWN); only PASS is eligible. Ingredient
exclusions and numeric limits follow the same rule: no ingredient list, or no value for the
nutrient, means the product is left out.
"""

import pandas as pd

from foodswap.allergens import check as allergen_check, ingredients_problem, phrases
from foodswap.schema import Verdict

INGREDIENTS = {
    "palm oil": {"tags": ["en:palm-oil", "en:palm-kernel-oil", "en:palm-fat"], "words": ["palm oil", "palm kernel oil", "palm fat", "palmolein"]},
    "high fructose corn syrup": {"tags": ["en:high-fructose-corn-syrup"], "words": ["high fructose corn syrup", "hfcs", "glucose fructose syrup", "isoglucose"]},
    "gelatin": {"tags": ["en:gelatin"], "words": ["gelatin", "gelatine"]},
    "aspartame": {"tags": ["en:e951"], "words": ["aspartame"]},
    "sucralose": {"tags": ["en:e955"], "words": ["sucralose"]},
    "artificial sweeteners": {"tags": ["en:e950", "en:e951", "en:e954", "en:e955", "en:e962"],
                              "words": ["aspartame", "sucralose", "acesulfame*", "saccharin", "neotame", "advantame"]},
    "carrageenan": {"tags": ["en:e407", "en:carrageenan"], "words": ["carrageenan*"]},
}
PATTERNS = {name: phrases(spec["words"]) for name, spec in INGREDIENTS.items()}
LABELS = {"energy_kcal": "calories", "saturated_fat": "saturated fat", "proteins": "protein"}


def check(products: pd.DataFrame, request, carried=None, unknown_ok=False) -> pd.DataFrame:
    """One row per product: eligible (bool) and the first reason it was left out (or None)."""
    carried = carried or {}
    reasons = [reason(p, request, carried, unknown_ok) for p in products.to_dict("records")]
    return pd.DataFrame({"eligible": [r is None for r in reasons], "reason": reasons}, index=products.index)


def reason(product, request, carried, unknown_ok):
    for c in request.hard:
        if c.kind == "allergen":
            verdict, evidence = allergen_check(product, c.target, carried)
            name = c.target.replace("_", " ")
            if verdict == Verdict.FAIL:
                return f"fails {name}: " + "+".join(sorted({source for source, _ in evidence}))
            if verdict == Verdict.UNKNOWN and not unknown_ok:
                detail = "named in product name" if evidence[0][0] == "name" else evidence[0][1]
                return f"unknown {name}: {detail}"
    for c in request.hard:
        if c.kind == "ingredient":
            spec = INGREDIENTS[c.target]
            text = product["ingredients_text"]
            if any(t in spec["tags"] for t in product["ingredient_tags"]) or (
                    isinstance(text, str) and PATTERNS[c.target].search(text.lower())):
                return f"contains {c.target}"
            if ingredients_problem(product) and not unknown_ok:
                return f"unknown {c.target}: no usable ingredient list"
    for c in request.hard:
        if c.kind in ("max", "min"):
            value = product[c.target]
            label = LABELS.get(c.target, c.target)
            if pd.isna(value):
                if not unknown_ok:
                    return f"unknown {label}: not reported"
                continue
            if c.kind == "max" and value > c.value:
                return f"{label} {value:.3g} > max {c.value:g}"
            if c.kind == "min" and value < c.value:
                return f"{label} {value:.3g} < min {c.value:g}"
    return None
