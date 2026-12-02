"""The six pretend shoppers who write the evaluation's questions.

Each shopper turns real products into requests in their own style, by fixed rules and a fixed random
seed, so nobody picks the questions by hand. Each writes 2 practice questions and 20 final ones
(12 + 120 in all), each about a different product. The questions are about popular products with
complete records, spread over many categories. "SHOPPERS" is also what Claude is told when it plays
the shopper in a head-to-head.

Example: the allergy parent and Cheerios -> must: no peanuts; should: about the same sugar as yours.
"""

import random
from collections import Counter
from dataclasses import asdict

import pandas as pd

from foodswap.allergens import ALLERGENS
from foodswap.schema import Requirement, Verdict

SEED = 20261201
PRACTICE, FINAL = 2, 20
POOL = 4000  # the most-scanned products with complete records; questions are about these
PER_CATEGORY = 3  # at most this many questions about one category, so they spread out

SHOPPERS = {
    "health": "Health fan. Cares most about nutrition: wants less sugar, salt or saturated fat, or more fiber or "
              "protein, than the product they buy now, while staying with the same kind of food.",
    "allergy": "Allergy parent. Shops for a child with a food allergy: anything that contains the allergen, or "
               "that can't be checked, is out of the question. The child should still like it, so it should stay "
               "close to what they eat now.",
    "clean": "Clean-label shopper. Avoids certain additives and ingredients (such as palm oil, high fructose corn "
             "syrup, artificial sweeteners, colours and flavourings, carrageenan, gelatine and MSG) and wants the "
             "same kind of product without them.",
    "vegan": "Plant-based eater. Eats no animal products at all, and wants more protein.",
    "numbers": "Label reader. Follows numeric targets per 100 g from the nutrition label, such as a maximum amount "
               "of sugar or a minimum amount of protein.",
    "switcher": "Brand switcher. Their usual product isn't in the shop, so they want the closest possible "
                "replacement, with about the same nutrition.",
}

# What the clean-label shopper avoids: their own preferences, not the system's.
AVOID = ["en:palm-oil-and-fat", "en:high-fructose-corn-syrup", "en:e951", "en:e955", "en:e950", "en:e407",
         "en:e428", "en:e621", "en:hydrogenated-oil", "en:e102", "en:e129", "en:e133", "en:artificial-flavouring",
         "en:e211"]
LESS = ["sugars", "saturated_fat", "sodium"]
MORE = ["fiber", "proteins"]
NEEDED = ["sugars", "proteins", "fat", "saturated_fat", "sodium", "energy_kcal"]


def value(product, nutrient):
    v = product.get(nutrient)
    return None if v is None or pd.isna(v) else float(v)


def health(product, population, names, rng):
    """1 or 2 nutrients where your product is worse than its category's median; sometimes "at least 25%"."""
    options = []
    for nutrient in LESS + MORE:
        mine, median = value(product, nutrient), population[nutrient].median()
        if mine is not None and pd.notna(median):
            if nutrient in LESS and mine > median:
                options.append(("less", nutrient))
            if nutrient in MORE and mine < median:
                options.append(("more", nutrient))
    if not options:
        return None
    picked = rng.sample(options, min(len(options), rng.choice([1, 2])))
    return [Requirement("nutrient", n, how, by=0.25 if rng.random() < 0.3 else 0.0, must=False) for how, n in picked]


def allergy(product, population, names, rng):
    """1 allergen (sometimes 2), half the time one your product contains; and about the same sugar."""
    contains = [a for a in ALLERGENS if product[f"allergen_{a}"] == Verdict.FAIL]
    free = [a for a in ALLERGENS if product[f"allergen_{a}"] == Verdict.PASS]
    pool = contains if contains and (rng.random() < 0.5 or not free) else free
    if not pool:
        return None
    chosen = [rng.choice(pool)]
    if rng.random() < 0.3:
        chosen.append(rng.choice([a for a in ALLERGENS if a != chosen[0]]))
    return [Requirement("allergen", a, "absent") for a in chosen] + [
        Requirement("nutrient", "sugars", "same", must=False)]


def clean(product, population, names, rng):
    """1 or 2 of their avoided ingredients that your product contains."""
    inside = [tag for tag in AVOID if tag in set(product["ingredient_tags"])]
    if not inside:
        return None
    chosen = rng.sample(inside, min(len(inside), rng.choice([1, 1, 2])))
    return [Requirement("ingredient", tag, "absent", label=names.get(tag, tag)) for tag in chosen]


def vegan(product, population, names, rng):
    return [Requirement("diet", "vegan", "yes"), Requirement("nutrient", "proteins", "more", must=False)]


def numbers(product, population, names, rng):
    """Sugar at most the category's 30th percentile (rounded to half a gram); half the time, protein at least
    its 70th percentile."""
    sugar = population.sugars.quantile(0.3)
    if pd.isna(sugar):
        return None
    rows = [Requirement("nutrient", "sugars", "at_most", amount=round(sugar * 2) / 2)]
    protein = population.proteins.quantile(0.7)
    if rng.random() < 0.5 and pd.notna(protein) and round(protein) > 0:
        rows.append(Requirement("nutrient", "proteins", "at_least", amount=float(round(protein))))
    return rows


def switcher(product, population, names, rng):
    """Nothing at all (just the closest replacement), or about the same sugar and saturated fat."""
    if rng.random() < 0.5:
        return []
    return [Requirement("nutrient", "sugars", "same", must=False),
            Requirement("nutrient", "saturated_fat", "same", must=False)]


RULES = {"health": health, "allergy": allergy, "clean": clean, "vegan": vegan, "numbers": numbers,
         "switcher": switcher}


def make_questions(rec, seed=SEED):
    """12 practice and 120 final questions; each a dict with the product, the shopper and the rows."""
    products = rec.products
    complete = products[(products.ingredients_check == "ok") & products[NEEDED].notna().all(axis=1)
                        & products.brand.map(lambda b: isinstance(b, str) and bool(b.strip()))]
    pool = complete.sort_values(["scans", "code"], ascending=[False, True]).drop_duplicates("family_id").head(POOL)
    names = {tag: name for tag, (name, _) in rec.ingredients.items()}
    populations = {}
    used_products, per_category = set(), Counter()
    questions = []
    for shopper, rule in RULES.items():
        rng = random.Random(f"{seed}-{shopper}")
        order = list(pool.index)
        rng.shuffle(order)
        mine, my_categories = [], set()
        for i in order:
            if len(mine) == PRACTICE + FINAL:
                break
            product = products.loc[i]
            category = product.comparison_category
            if i in used_products or category in my_categories or per_category[category] >= PER_CATEGORY:
                continue
            if category not in populations:
                populations[category] = products[rec.in_category(category)]
            rows = rule(product, populations[category], names, rng)
            if rows is None:
                continue
            used_products.add(i)
            my_categories.add(category)
            per_category[category] += 1
            mine.append({"id": f"{shopper}-{len(mine) + 1:02d}", "shopper": shopper,
                         "split": "practice" if len(mine) < PRACTICE else "final", "code": product.code,
                         "product": f"{product['name']} ({product.brand})", "category": category,
                         "rows": [asdict(r) for r in rows]})
        questions += mine
    return questions
