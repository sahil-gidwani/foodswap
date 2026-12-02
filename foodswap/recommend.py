"""The full pipeline for one request: requirements, honesty checks, retrieval, ranking, explanations.

    your product + rows such as "no peanuts" (a must) and "less sugar than yours" (a should)
    1. where to look: your product's category, or one of its broader categories
    2. leave out your product itself: its pack sizes and other records of it (same brand, same name)
    3. honesty checks on rows that compare with your product: if it doesn't report the nutrient, the
       row can't be checked and is set aside; if nothing in the category has clearly less (or more),
       the row asks for about the same instead. Both are said, never done silently
    4. musts: only products that pass every one stay (constraints.py)
    5. search for the category's name: BM25 + dense, fused by RRF (search.py)
    6. score S = αR + βC + γN; products that meet every should come first, then those that miss one,
       and so on; one record per product; MMR so the top results aren't near-copies (rank.py)
    7. explain every result from the two records, and list why other products were left out (explain.py)

    python -m foodswap.recommend 0016000170032 --must allergen:peanuts:absent \\
        --should nutrient:sugars:less --should nutrient:proteins:more

A row is kind:target:how[:amount], amounts in grams per 100 g or 100 ml (kcal for energy).
"""

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from foodswap import constraints, explain, rank
from foodswap.allergens import ALLERGENS
from foodswap.data import LABEL_NUTRIENTS, identity, same_product
from foodswap.schema import NutrientGoal, Requirement
from foodswap.search import COLUMNS, FUSION_DEPTH, rrf, top

# What the recommender needs from the corpus on top of what search needs.
NUTRIENTS = list(constraints.NUTRIENT_NAMES)
EXTRA_COLUMNS = ["comparison_category", "basis", "ingredient_tags", "ingredients_check", "allergen_tags",
                 "trace_tags", "analysis_tags", "nutriscore_grade", "nova_group"]
WHY_NOT_DEPTH = 50  # rejected products are listed from the top 50 by relevance
WHY_NOT_EXAMPLES = 5
OFF_URL = "https://world.openfoodfacts.org/product/{}"
COMPARES = ("less", "same", "more")  # nutrient rows that compare with your product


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


def key(row):
    """What makes two rows the same request, whatever their strength."""
    return row.kind, row.target, row.how, row.amount, row.by


def merge(rows):
    """Drop repeated rows; a row asked for both as a must and as a should stays a must."""
    merged = {}
    for row in rows:
        merged[key(row)] = replace(merged[key(row)], must=merged[key(row)].must or row.must) if key(row) in merged else row
    return list(merged.values())


def checkable(row, reference):
    """Rows that compare with your product need your product's value."""
    return not (row.kind == "nutrient" and row.how in COMPARES
                and np.isnan(constraints.base_value(row, reference)))


def compared(row, label, reference_name, value):
    """'clearly less sugar than Cheerios (5.1 g)': what a nutrient row compares with, in words."""
    amount = constraints.shown(row.target, value)
    if row.how == "same":
        return f"about the same {label} as {reference_name} ({amount})"
    word = "fewer" if row.how == "less" and row.target == "energy_kcal" else row.how
    return f"{f'at least {row.by:.0%}' if row.by else 'clearly'} {word} {label} than {reference_name} ({amount})"


@dataclass
class Request:
    """Everything about one request that doesn't depend on the ranking settings."""

    reference: pd.Series
    ref_index: int
    asked: list  # the rows as asked
    rows: list  # the rows applied, after the honesty checks
    applied: dict  # key(asked row) -> the row applied in its place, or None when it was set aside
    notes: list  # what the honesty checks changed or found, in words
    stands: dict  # for rows that compare with your product: how many products in the category meet them
    category: str
    category_label: str
    candidates: np.ndarray  # in the category, and not your product
    verdicts: pd.DataFrame  # constraints.check over the candidates
    eligible: np.ndarray  # candidates that pass every must
    missed: np.ndarray  # shoulds missed, for every product
    keyword: np.ndarray
    dense: np.ndarray
    similarity: np.ndarray
    population: pd.DataFrame
    goals: list
    query: str
    _fused: dict = field(default_factory=dict)
    _pool: np.ndarray | None = None

    def fuse(self, mask, dense=True):
        """RRF of keyword and meaning-based search, among the products in `mask`."""
        scores = np.zeros(len(self.keyword))
        if self.query:
            lists = [top(self.keyword, mask, FUSION_DEPTH, positive_only=True)]
            if dense:
                lists.append(top(self.dense, mask, FUSION_DEPTH))
            for i, value in rrf(lists):
                scores[i] = value
        return scores

    def relevance(self, dense=True):
        if dense not in self._fused:
            self._fused[dense] = self.fuse(self.eligible, dense)
        return self._fused[dense]

    def closeness(self, i):
        """The share of the category that is less similar to your product than product i."""
        if self._pool is None:
            self._pool = np.sort(self.similarity[self.candidates])
        if len(self._pool) == 0:
            return None
        return float(np.searchsorted(self._pool, self.similarity[i], side="left") / len(self._pool))


class Recommender:
    """Works on anything with .products, .vectors, .keyword_scores(text), .name_scores(text) and
    .dense_scores(text) (search.Search, or a small stand-in in the tests)."""

    def __init__(self, search, category_name=None, ingredient_names=None):
        self.search = search
        self.products = search.products
        self.category_name = category_name or (lambda tag: tag.split(":", 1)[-1].replace("-", " "))
        self.by_code = pd.Series(np.arange(len(self.products)), index=self.products.code)
        self.ingredients = constraints.ingredient_vocabulary(self.products, ingredient_names)
        self.numbers = self.products.reindex(columns=LABEL_NUTRIENTS).to_numpy(dtype=float).round(1)
        self._category_sizes = None
        self._in_category = {}
        self._identities = {}

    @classmethod
    def load(cls):
        """The recommender on the frozen data copy; RuntimeError if this computer doesn't have that copy."""
        from foodswap.data import load_taxonomy, snapshot_problem
        from foodswap.search import Search, english_category_names

        problem = snapshot_problem()
        if problem:
            raise RuntimeError(problem)
        names = constraints.ingredient_names(load_taxonomy("ingredients"), load_taxonomy("additives"))
        columns = COLUMNS + EXTRA_COLUMNS + NUTRIENTS + [f"allergen_{a}_sources" for a in ALLERGENS]
        return cls(Search(list(dict.fromkeys(columns))), english_category_names(), names)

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
            # Among equally good name matches, better-known products first, then by barcode.
            rows = sorted(order, key=lambda i: (-scores[i], -self.products.scans.iat[i], self.products.code.iat[i]))
        return self.products.iloc[list(rows)][["code", "name", "brand", "category"]].reset_index(drop=True)

    def in_category(self, category):
        if category not in self._in_category:
            if len(self._in_category) > 50:
                self._in_category.clear()
            self._in_category[category] = self.products.categories.map(lambda tags: category in tags).to_numpy()
        return self._in_category[category]

    def category_choices(self, code):
        """Where to look, as (category, products in it): your product's comparison category first,
        then its broader categories, smallest first."""
        reference = self.products.iloc[self.reference(code)]
        if self._category_sizes is None:
            self._category_sizes = Counter(tag for tags in self.products.categories for tag in tags)
        start = reference.comparison_category
        size = self._category_sizes.get(start, 0)
        broader = [t for t in explain.tags(reference.categories) if self._category_sizes.get(t, 0) > size]
        return [(t, self._category_sizes.get(t, 0)) for t in [start, *sorted(broader, key=self._category_sizes.get)]]

    def _identity(self, i):
        if i not in self._identities:
            product = self.products.iloc[i]
            record = {"brand": product.get("brand"), "name": product.get("name"),
                      "ingredient_tags": product.get("ingredient_tags")}
            record.update(zip(LABEL_NUTRIENTS, self.numbers[i]))
            self._identities[i] = identity(record)
        return self._identities[i]

    def same_as(self, ref_index, within):
        """Records of your product itself among `within`: its pack sizes, and other records of it
        (same brand and name; see data.same_product)."""
        products = self.products
        same = products.family_id.to_numpy() == products.family_id.iat[ref_index]
        named =np.asarray(self.search.name_scores(str(products["name"].iat[ref_index])), dtype=float) > 0
        numbers = self.numbers[ref_index]
        numbered = np.zeros(len(products), dtype=bool)
        if not np.isnan(numbers).all():
            numbered = ((self.numbers == numbers) | (np.isnan(self.numbers) & np.isnan(numbers))).all(axis=1)
        reference = self._identity(ref_index)
        for i in np.flatnonzero(within & ~same & (named | numbered)):
            if same_product(reference, self._identity(i)):
                same[i] = True
        return same

    def collapse_duplicates(self, ranked, pool=rank.MMR_POOL):
        """Keep the first of several records of one product among the top `pool`."""
        kept, seen = [], []
        for i in ranked.index[:pool]:
            this = self._identity(i)
            if not any(same_product(this, other) for other in seen):
                kept.append(i)
                seen.append(this)
        return ranked.loc[kept + list(ranked.index[pool:])]

    def prepare(self, code, rows=(), category=None):
        """Everything about a request that doesn't depend on the ranking settings (a Request)."""
        products = self.products
        ref_index = self.reference(code)
        reference = products.iloc[ref_index]
        category = category or reference.comparison_category
        category_label = self.category_name(category)
        in_category = self.in_category(category)
        candidates = in_category & ~self.same_as(ref_index, in_category)
        pool = products[candidates]
        reference_name = reference.get("name") or "your product"

        asked = merge(rows)
        applied, notes, stands, replaced = [], [], {}, {}
        for original in asked:
            row = original
            replaced[key(original)] = None
            if row.kind == "nutrient" and row.how in COMPARES:
                label, base = constraints.name(row), constraints.base_value(row, reference)
                if np.isnan(base):
                    notes.append(f"{reference_name} doesn't report {label}, so “{constraints.describe(row)}” "
                                 "can't be checked and was left out. Use an amount instead (at most, about or at least).")
                    continue
                values = constraints.values_of(pool, row.target)
                reported = int((~np.isnan(values)).sum())
                meeting = int(constraints.meets(row, values, base).sum())
                if row.how != "same" and meeting == 0 and reported:
                    looser = replace(row, by=0.0) if row.by else replace(row, how="same")
                    if row.by and not constraints.meets(looser, values, base).sum():
                        looser = replace(row, how="same", by=0.0)
                    notes.append(f"Nothing in {category_label} has {compared(row, label, reference_name, base)}, "
                                 f"so “{constraints.describe(row)}” now asks for "
                                 f"{'clearly ' + row.how if looser.how != 'same' else 'about the same'} instead.")
                    row = looser
                    meeting = int(constraints.meets(row, values, base).sum())
                stands[constraints.describe(row)] = (
                    f"{meeting:,} of the {reported:,} products in {category_label} that report {label} have "
                    f"{compared(row, label, reference_name, base)}")
            replaced[key(original)] = row
            applied.append(row)

        verdicts = constraints.check(pool, applied, reference)
        positions = np.flatnonzero(candidates)
        eligible = np.zeros(len(products), dtype=bool)
        eligible[positions[verdicts.eligible.to_numpy()]] = True
        missed = np.zeros(len(products), dtype=int)
        missed[positions] = verdicts.missed.to_numpy()
        musts = [row for row in applied if row.must]
        if musts and not eligible.any() and len(pool):
            worst = max(musts, key=lambda r: int((verdicts[constraints.describe(r)] != constraints.PASS).sum()))
            column = verdicts[constraints.describe(worst)]
            notes.append(f"No product in {category_label} meets every must. “{constraints.describe(worst)}” rules out "
                         f"the most: {int((column == constraints.FAIL).sum()):,} don't meet it and "
                         f"{int((column == constraints.UNKNOWN).sum()):,} can't be checked. "
                         "Make it a should to see the closest products.")

        generic = reference.get("generic_name")
        query = " ".join(p for p in [category_label, generic if isinstance(generic, str) else ""] if p).strip()
        keyword = np.asarray(self.search.keyword_scores(query), dtype=float) if query else np.zeros(len(products))
        dense = np.asarray(self.search.dense_scores(query), dtype=float) if query else np.zeros(len(products))
        goals = [NutrientGoal(r.target, -1 if r.how == "less" else 1)
                 for r in applied if r.kind == "nutrient" and r.how in ("less", "more")]
        return Request(reference=reference, ref_index=ref_index, asked=asked, rows=applied, applied=replaced, notes=notes,
                       stands=stands, category=category, category_label=category_label, candidates=candidates,
                       verdicts=verdicts, eligible=eligible, missed=missed, keyword=keyword, dense=dense,
                       similarity=self.search.vectors @ self.search.vectors[ref_index],
                       population=products[in_category], goals=goals, query=query)

    def ranked(self, request, k=5, weights=rank.Weights(), depth=rank.DEPTH, mmr_lambda=rank.MMR_LAMBDA, dense=True):
        """The top k eligible products for a prepared request, with R, C, N, S and the shoulds missed."""
        relevance = request.relevance(dense)
        chosen = rank.candidate_set(relevance, request.similarity, request.eligible, depth)
        ranked = rank.score(self.products.iloc[chosen], relevance[chosen], request.similarity[chosen],
                            request.reference, request.goals, request.population, weights,
                            missed=request.missed[chosen])
        ranked = self.collapse_duplicates(rank.collapse_families(ranked))
        return rank.mmr(ranked, self.search.vectors[ranked.index.to_numpy()[: rank.MMR_POOL]], k, lam=mmr_lambda)

    def recommend(self, code, rows=(), k=5, category=None, weights=rank.Weights(), depth=rank.DEPTH,
                  mmr_lambda=rank.MMR_LAMBDA, request=None):
        """The top k substitutes for your product, best first, each with its explanation lines.

        Products that meet every should come first; "missed" counts the shoulds a result doesn't
        meet and "misses" names them. The result's .attrs holds the rows as asked and as applied,
        what the honesty checks said, counts per row, and examples of left-out products.
        """
        request = request or self.prepare(code, rows, category)
        reference = request.reference
        ranked = self.ranked(request, k, weights, depth, mmr_lambda)

        lines, misses, closeness = [], [], []
        for i, product in ranked.iterrows():
            verdicts = [constraints.verdict(product, row, reference) for row in request.rows]
            misses.append([constraints.describe(row) for row, (v, _) in zip(request.rows, verdicts)
                           if not row.must and v != constraints.PASS])
            closeness.append(request.closeness(i))
            lines.append(explain.explain(product, reference, request.rows, request.category_label,
                                         product.other_sizes, worse_nutrients(product, reference, request.population),
                                         closeness[-1], verdicts))
        ranked["misses"], ranked["closeness"], ranked["lines"] = misses, closeness, lines
        ranked["url"] = [OFF_URL.format(c) for c in ranked.code]

        goal_columns = [g.nutrient for g in request.goals if g.nutrient in ranked]
        delta_columns = [c for c in ranked if c.startswith("delta_")]
        columns = ["code", "name", "brand", "S", "R", "C", "N", "missed", "misses", "closeness", *goal_columns,
                   *delta_columns, "redundancy", "other_sizes", "lines", "url"]
        results = ranked[columns].reset_index(drop=True)
        results.index += 1
        musts = [row for row in request.rows if row.must]
        results.attrs.update({
            "rows": request.rows,
            "applied": request.applied,
            "notes": request.notes,
            "stands": request.stands,
            "query": request.query,
            "category": request.category,
            "category_label": request.category_label,
            "reference": reference.to_dict(),
            "in_category": int(request.candidates.sum()),
            "eligible": int(request.eligible.sum()),
            "everything": int((request.eligible & (request.missed == 0)).sum()),
            "counts": constraints.counts(request.verdicts, request.rows),
            "left_out": constraints.counts(request.verdicts, musts),
            "why_not": self.why_not(request.fuse(request.candidates), request.verdicts),
        })
        return results

    def why_not(self, relevance, verdicts):
        """Products that fail a must, among the top 50 by relevance, grouped by reason."""
        rejected = verdicts.index[~verdicts.eligible.to_numpy()]
        rejected = rejected[relevance[rejected] > 0]
        best = rejected[np.argsort(-relevance[rejected], kind="stable")][:WHY_NOT_DEPTH]
        groups = {}
        for i in best:
            reason = verdicts.reason.at[i]
            group = reason.split(" (")[0]
            groups.setdefault(group, [])
            if len(groups[group]) < WHY_NOT_EXAMPLES:
                product = self.products.iloc[i]
                groups[group].append({"code": product.code, "name": product["name"], "brand": product.brand,
                                      "line": explain.excluded_line(reason), "url": OFF_URL.format(product.code)})
        return groups

    def keyword_baseline(self, code, rows=(), k=5, text=None):
        """What a plain store search returns for the request written out as words, plus your product's
        name: fielded BM25, no filters at all, so excluded words are searched for. Each result is
        checked against the musts, only to show what the filters prevent."""
        products = self.products
        ref_index = self.reference(code)
        reference = products.iloc[ref_index]
        text = constraints.sentence(rows) if text is None else text
        scores = np.asarray(self.search.keyword_scores(f"{text} {reference['name']}"), dtype=float)
        family = (products.family_id == products.family_id.iat[ref_index]).to_numpy()
        yours = self._identity(ref_index)
        order = top(scores, ~family, k + 50, positive_only=True)
        picked = [i for i in order if not same_product(yours, self._identity(i))][:k]
        results = products.iloc[picked].copy()
        musts = [row for row in merge(rows) if row.must and checkable(row, reference)]
        results["reason"] = constraints.check(results, musts, reference).reason.to_numpy()
        results["url"] = [OFF_URL.format(c) for c in results.code]
        results = results[["code", "name", "brand", "category", "reason", "url"]].reset_index(drop=True)
        results.index += 1
        results.attrs["violations"] = int(results.reason.notna().sum())
        return results


def parse_row(text, must):
    """kind:target:how[:amount] from the command line, e.g. nutrient:sugars:at_most:5."""
    kind, target, how, *rest = text.split(":")
    return Requirement(kind, target, how, amount=float(rest[0]) if rest else None, must=must)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("code", help="barcode of your product")
    parser.add_argument("--must", action="append", default=[], help="a requirement every result meets")
    parser.add_argument("--should", action="append", default=[], help="a requirement results that meet come first")
    parser.add_argument("--category", help="a broader category to look in")
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args()
    # The Windows console defaults to cp1252, which can't print ✓ or ≤.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    rows = [parse_row(r, True) for r in args.must] + [parse_row(r, False) for r in args.should]
    try:
        recommender = Recommender.load()
    except RuntimeError as error:
        sys.exit(f"{error} Run: python -m foodswap.data fetch")
    results = recommender.recommend(args.code, rows, args.k, args.category)
    info = results.attrs
    print(f"Your product: {info['reference']['name']} ({info['reference']['brand']})")
    print(f"Looking in: {info['category_label']} ({info['in_category']:,} other products)")
    print(f"{info['eligible']:,} meet every must; {info['everything']:,} also meet every should")
    for name, count in info["counts"].items():
        print(f"  {name}: {count['pass']:,} meet it, {count['fail']:,} don't, {count['unknown']:,} can't be checked")
    for line in info["notes"] + list(info["stands"].values()):
        print(f"Note: {line}")
    for position, row in results.iterrows():
        misses = f"  (misses: {', '.join(row.misses)})" if row.misses else ""
        print(f"\n{position}. {row['name']} ({row.brand})  S={row.S:.3f}{misses}  {row.url}")
        for status, text in row.lines:
            print(f"   {explain.ICONS[status]} {text}")


if __name__ == "__main__":
    main()
