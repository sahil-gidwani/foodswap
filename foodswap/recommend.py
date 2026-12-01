"""The full pipeline for one request: parse, filter, retrieve, rank, diversify, explain.

    reference product + "a similar cereal with less sugar and no peanuts"
    1. parse the request (parse.py)
    2. pick the comparison category: the request's type, else the reference's comparison category
    3. hard constraints (constraints.py): only products passing every one stay eligible
    4. search the formulated query, never the excluded words: BM25 + dense, fused by RRF (search.py)
    5. score the candidates with S = αR + βC + γN, keep one pack size per product (rank.py)
    6. rerank the top 50 with MMR so the top five aren't near-copies of each other (rank.py)
    7. explain every result from the two records, and list why other products were left out (explain.py)

    python -m foodswap.recommend 0016000275287 "a similar cereal with less sugar and no peanuts" [--sample]
"""

import argparse
import sys

import numpy as np
import pandas as pd

from foodswap import constraints, explain, rank
from foodswap.parse import parse, query_text
from foodswap.search import COLUMNS, FUSION_DEPTH, rrf, top

# What the recommender needs from the corpus on top of what search needs.
NUTRIENTS = ["energy_kcal", "fat", "saturated_fat", "carbohydrates", "sugars", "added_sugars", "fiber",
             "proteins", "sodium"]
EXTRA_COLUMNS = ["comparison_category", "basis", "ingredient_tags", "ingredients_check", "allergen_tags",
                 "trace_tags", "nutriscore_grade", "nova_group"]
WHY_NOT_DEPTH = 50  # rejected products are listed from the top 50 by relevance, as in docs/06 section 9
WHY_NOT_EXAMPLES = 5
OFF_URL = "https://world.openfoodfacts.org/product/{}"


def corpus_columns(path):
    """Every column the recommender uses that the corpus file actually has."""
    import pyarrow.parquet as pq

    from foodswap.allergens import ALLERGENS

    available = set(pq.read_schema(path).names)
    wanted = COLUMNS + EXTRA_COLUMNS + NUTRIENTS + [f"allergen_{a}_sources" for a in ALLERGENS]
    return [c for c in dict.fromkeys(wanted) if c in available]


def worse_nutrients(product, reference, population):
    """WATCH nutrients where the product sits at least 25 percentile points above the reference."""
    worse = set()
    for nutrient in explain.WATCH:
        if nutrient not in population:
            continue
        p, o = product.get(nutrient), reference.get(nutrient)
        if explain.missing(p) or explain.missing(o):
            continue
        p_pct = percentile_of(population, nutrient, product.get("basis"), p)
        o_pct = percentile_of(population, nutrient, reference.get("basis"), o)
        if p_pct - o_pct >= explain.WORSE_BY:
            worse.add(nutrient)
    return worse


def percentile_of(population, nutrient, basis, value):
    pool = pd.to_numeric(population[nutrient][population.basis == basis], errors="coerce").to_numpy(dtype=float)
    result = rank.percentiles(pool, [value])[0]
    return 0.5 if np.isnan(result) else result


class Recommender:
    """Works on anything with .products, .vectors, .keyword_scores(text), .name_scores(text) and
    .dense_scores(text) (search.Search, or a small stand-in in the tests)."""

    def __init__(self, search, category_name=None):
        self.search = search
        self.products = search.products
        self.category_name = category_name or (lambda tag: tag.split(":", 1)[-1].replace("-", " "))
        self.by_code = pd.Series(np.arange(len(self.products)), index=self.products.code)
        self.known_categories = None  # filled on first use

    @classmethod
    def load(cls, corpus="products"):
        from foodswap.data import CORPUS_DIR
        from foodswap.search import Search, english_category_names

        return cls(Search(corpus, columns=corpus_columns(CORPUS_DIR / f"{corpus}.parquet")),
                   english_category_names())

    def reference(self, code):
        if code not in self.by_code:
            raise KeyError(f"No product with barcode {code} in the corpus")
        return int(self.by_code[code])

    def find(self, text, n=20):
        """Products whose name, generic name or brand match the text, best first. A barcode matches exactly."""
        text = text.strip()
        if text in self.by_code:
            rows = [self.reference(text)]
        else:
            scores = np.asarray(self.search.name_scores(text), dtype=float)
            order = top(scores, np.ones(len(scores), dtype=bool), n, positive_only=True)
            # Among equally good name matches, better-known products first.
            rows = sorted(order, key=lambda i: (-scores[i], -self.products.scans.iat[i]))
        return self.products.iloc[list(rows)][["code", "name", "brand", "category"]].reset_index(drop=True)

    def in_category(self, category):
        return self.products.categories.map(lambda tags: category in tags).to_numpy()

    def choose_category(self, request, reference):
        """The request's product type if the corpus has it, otherwise the reference's comparison category."""
        if request.type_category:
            if self.known_categories is None:
                self.known_categories = set(self.products.categories.explode().dropna())
            if request.type_category in self.known_categories:
                return request.type_category, None
            note = (f'No products in the category for "{" ".join(request.type_terms)}"; '
                    "comparing within the reference product's category instead.")
            return reference.comparison_category, note
        return reference.comparison_category, None

    def recommend(self, code, text, k=5, weights=rank.Weights(), depth=rank.DEPTH, mmr_lambda=rank.MMR_LAMBDA,
                  unknown_ok=False):
        """The top k substitutes for the reference product, best first, each with its explanation lines.

        The result's .attrs holds the parse, the formulated query, the category, the counts that
        explain how many products were left out and why, and examples of left-out products.
        """
        products = self.products
        request = parse(text)
        ref_index = self.reference(code)
        reference = products.iloc[ref_index]
        category, category_note = self.choose_category(request, reference)
        category_label = self.category_name(category)

        in_category = self.in_category(category)
        candidates = in_category & (products.family_id != reference.family_id).to_numpy()
        verdicts = constraints.check(products[candidates], request.hard, unknown_ok=unknown_ok)
        eligible = np.zeros(len(products), dtype=bool)
        eligible[np.flatnonzero(candidates)[verdicts.eligible.to_numpy()]] = True

        generic = reference.get("generic_name")
        query = query_text(request, category_label, generic if isinstance(generic, str) else "")
        keyword = np.asarray(self.search.keyword_scores(query), dtype=float) if query else None
        dense = np.asarray(self.search.dense_scores(query), dtype=float) if query else None

        def fused(mask):
            scores = np.zeros(len(products))
            if query:
                lists = [top(keyword, mask, FUSION_DEPTH, positive_only=True), top(dense, mask, FUSION_DEPTH)]
                for i, value in rrf(lists):
                    scores[i] = value
            return scores

        relevance = fused(eligible)
        similarity = self.search.vectors @ self.search.vectors[ref_index]

        chosen = rank.candidate_set(relevance, similarity, eligible, depth)
        population = products[in_category]
        ranked = rank.score(products.iloc[chosen], relevance[chosen], similarity[chosen], reference,
                            request.goals, population, weights)
        ranked = rank.collapse_families(ranked)
        ranked = rank.mmr(ranked, self.search.vectors[ranked.index.to_numpy()], k, lam=mmr_lambda)

        reference_check = constraints.check(products.iloc[[ref_index]], request.hard, unknown_ok=True)
        violated = [constraints.describe(c) for c in request.hard
                    if reference_check[constraints.describe(c)].iloc[0] == 0]
        notes = list(request.notes) + ([category_note] if category_note else [])
        if violated:
            notes.append(f"Your reference doesn't meet: {', '.join(violated)}; showing alternatives that do.")

        ranked["lines"] = [
            explain.explain(row, reference, request, category_label, row.other_sizes,
                            worse_nutrients(row, reference, population))
            for _, row in ranked.iterrows()
        ]
        ranked["url"] = [OFF_URL.format(c) for c in ranked.code]

        goal_columns = [g.nutrient for g in request.goals if g.nutrient in ranked]
        delta_columns = [c for c in ranked if c.startswith("delta_")]
        columns = ["code", "name", "brand", "S", "R", "C", "N", *goal_columns, *delta_columns, "redundancy",
                   "other_sizes", "lines", "url"]
        results = ranked[columns].reset_index(drop=True)
        results.index += 1
        results.attrs.update({
            "request": request,
            "query": query,
            "category": category,
            "category_label": category_label,
            "weights": weights,
            "mmr_lambda": mmr_lambda,
            "reference": reference.to_dict(),
            "in_category": int(candidates.sum()),
            "eligible": int(eligible.sum()),
            "candidates": int(len(chosen)),
            "left_out": constraints.counts(verdicts, request.hard),
            "why_not": self.why_not(fused(candidates), verdicts),
            "notes": notes,
            "clarifications": list(request.clarifications),
        })
        return results

    def why_not(self, relevance, verdicts):
        """Rejected products among the top 50 by relevance (ignoring the hard constraints), grouped by reason."""
        rejected = verdicts.index[~verdicts.eligible.to_numpy()]
        rejected = rejected[relevance[rejected] > 0]
        best = rejected[np.argsort(-relevance[rejected], kind="stable")][:WHY_NOT_DEPTH]
        groups = {}
        for i in best:
            reason = verdicts.reason.at[i]
            group = reason.split(" (")[0].split(":")[0]
            groups.setdefault(group, [])
            if len(groups[group]) < WHY_NOT_EXAMPLES:
                product = self.products.iloc[i]
                groups[group].append({"code": product.code, "name": product["name"], "brand": product.brand,
                                      "line": explain.excluded_line(reason), "url": OFF_URL.format(product.code)})
        return groups

    def keyword_baseline(self, code, text, k=5):
        """B1: what a plain keyword engine returns. The raw request plus the reference's name, fielded BM25,
        no filters at all, so excluded words are searched for. Each result is checked against the parsed
        constraints, only to show what the filters prevent."""
        products = self.products
        request = parse(text)
        ref_index = self.reference(code)
        reference = products.iloc[ref_index]
        mask = (products.family_id != reference.family_id).to_numpy()
        scores = np.asarray(self.search.keyword_scores(f"{text} {reference['name']}"), dtype=float)
        rows = top(scores, mask, k, positive_only=True)
        results = products.iloc[rows].copy()
        verdicts = constraints.check(results, request.hard)
        results["reason"] = verdicts.reason.to_numpy()
        results["url"] = [OFF_URL.format(c) for c in results.code]
        results = results[["code", "name", "brand", "category", "reason", "url"]].reset_index(drop=True)
        results.index += 1
        results.attrs["violations"] = int(results.reason.notna().sum())
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("code", help="barcode of the reference product")
    parser.add_argument("request")
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--sample", action="store_true")
    args = parser.parse_args()
    # The Windows console defaults to cp1252, which can't print ✓ or ≤.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    results = Recommender.load("sample" if args.sample else "products").recommend(args.code, args.request, args.k)
    info = results.attrs
    print(f"Reference: {info['reference']['name']} ({info['reference']['brand']})")
    print(f"Searched for: {info['query']!r} in {info['category']}")
    print(f"{info['eligible']:,} of {info['in_category']:,} products in the category pass every constraint")
    for name, count in info["left_out"].items():
        print(f"  {name}: {count['fail']:,} fail, {count['unknown']:,} can't be verified")
    for line in info["notes"] + info["clarifications"]:
        print(f"Note: {line}")
    for position, row in results.iterrows():
        print(f"\n{position}. {row['name']} ({row.brand})  S={row.S:.3f}  {row.url}")
        for status, text in row.lines:
            print(f"   {explain.ICONS[status]} {text}")


if __name__ == "__main__":
    main()
