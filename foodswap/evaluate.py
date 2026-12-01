"""Evaluation (proposal section 6) on the 18K sample corpus.

    python -m foodswap.evaluate scenarios        # 32 scenarios: eval/scenarios_dev.jsonl (12),
                                                 #   eval/private/scenarios_heldout.jsonl (20, git-ignored)
    python -m foodswap.evaluate run dev          # eval/runs/dev/<system>.trec + auto.json
    python -m foodswap.evaluate sheets dev       # eval/sheets/dev/grader1.csv, grader2.csv, key.csv
    python -m foodswap.evaluate kappa dev        # agreement before adjudication; writes adjudicate.csv
    python -m foodswap.evaluate tune             # grid over alpha, beta, gamma and MMR lambda on dev labels
    python -m foodswap.evaluate run heldout      # with the tuned settings (eval/tuned.json); tag the code first
    python -m foodswap.evaluate sheets heldout
    python -m foodswap.evaluate score heldout    # eval/results_heldout.md

Systems (all on the same corpus; none returns the reference's own product family):
    B1   raw request + reference name, fielded BM25, no filters   (Recommender.keyword_baseline)
    B2   category + hard-constraint filter, top 50 by BM25, sorted by nutrient improvement N
    B3   Open Food Facts' search service with its nearest filters (category, US, no declared allergen or
         trace), in its popularity order; fetched once and cached in eval/b3_cache/
    P1   B2 with relevance from RRF(BM25, dense)
    P2   full FoodSwap: S = aR + bC + gN, families collapsed, MMR    (Recommender.recommend)
Ablations of P2, measured with the same labels (unjudged items count as 0):
    P2-no-dense, P2-no-N (gamma 0), P2-no-MMR (lambda 1)
Negation test: raw BM25 with the excluded words kept vs removed, contamination@10.
"""

import argparse
import itertools
import json
import random
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from foodswap import constraints, rank
from foodswap.allergens import ALLERGENS
from foodswap.parse import parse, query_text
from foodswap.recommend import Recommender
from foodswap.search import FUSION_DEPTH, rrf, top

EVAL = Path(__file__).resolve().parent.parent / "eval"
PRIVATE = EVAL / "private"
SEED = 42
K = 5
POOL_DEPTH = 10
CATEGORIES = {"en:breakfast-cereals": "CE", "en:yogurts": "YO", "en:snacks": "SN", "en:beverages": "BE"}
PER_CATEGORY = 8
DEV_PER_CATEGORY = 3  # 12 dev, 20 held out
ALLERGEN_WORDS = {"peanuts": "peanuts", "tree_nuts": "tree nuts", "milk": "milk", "wheat": "wheat",
                  "soybeans": "soy", "eggs": "eggs", "gluten": "gluten"}
GOALS = ["less sugar", "more protein", "less sodium", "more fiber", "less saturated fat", "fewer calories"]
SYSTEMS = ["B1", "B2", "B3", "P1", "P2"]
ABLATIONS = ["P2-no-dense", "P2-no-N", "P2-no-MMR"]
B3_URL = "https://search.openfoodfacts.org/search"
USER_AGENT = "FoodSwap/0.1 (university course project)"


# ================================================================ scenarios

def make_scenarios(rec):
    """8 per category, half with allergen exclusions the reference itself contains. Chosen by seed among
    well-documented, much-scanned references; each must leave at least K eligible substitutes."""
    rng = random.Random(SEED)
    products = rec.products
    scenarios = []
    for category, prefix in CATEGORIES.items():
        members = products[products.categories.map(lambda t, c=category: c in t)]
        pool = members[(members.ingredients_check == "ok") & members.sugars.notna()]
        pool = pool.drop_duplicates("family_id").nlargest(150, "scans")
        codes = list(pool.code)
        rng.shuffle(codes)
        made = []
        for code in codes:
            if len(made) == PER_CATEGORY:
                break
            ref = products.iloc[rec.reference(code)]
            goals = rng.sample(GOALS, rng.choice([1, 2]))
            goal_text = " and ".join(goals)
            if len(made) % 2 == 0:  # allergen scenario: exclude one or two allergens the reference contains
                present = [a for a in ALLERGEN_WORDS if ref[f"allergen_{a}"] == 0]
                if not present:
                    continue
                excluded = rng.sample(present, min(len(present), rng.choice([1, 2])))
                text = f"something similar with {goal_text}, and no {' or '.join(ALLERGEN_WORDS[a] for a in excluded)}"
                kind = "one allergen" if len(excluded) == 1 else "two allergens"
            else:
                text = f"something similar with {goal_text}"
                kind = "nutrients only"
            request = parse(text)
            if request.clarifications or len(request.goals) != len(goals):
                continue  # the generated text must parse exactly
            results = rec.recommend(code, text, k=K)
            if results.attrs["eligible"] < K:
                continue
            made.append({"category": category, "code": code, "reference": f"{ref['name']} ({ref.brand})",
                         "text": text, "kind": kind, "eligible": results.attrs["eligible"]})
        rng.shuffle(made)
        for i, s in enumerate(made, 1):
            s["id"] = f"{prefix}{i}"
            s["split"] = "dev" if i <= DEV_PER_CATEGORY else "heldout"
        scenarios += made
    return scenarios


def scenario_path(split):
    return EVAL / "scenarios_dev.jsonl" if split == "dev" else PRIVATE / "scenarios_heldout.jsonl"


def load_scenarios(split):
    path = scenario_path(split)
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ================================================================ settings and systems

def settings():
    """The P2 settings: tuned on dev if eval/tuned.json exists, otherwise the defaults."""
    path = EVAL / "tuned.json"
    if path.exists():
        t = json.loads(path.read_text(encoding="utf-8"))
        return rank.Weights(*t["weights"]), t["mmr_lambda"]
    return rank.Weights(), rank.MMR_LAMBDA


class Prepared:
    """Everything about one scenario that doesn't depend on the ranking settings, computed once."""

    def __init__(self, rec, s):
        products, search = rec.products, rec.search
        self.rec, self.s = rec, s
        self.request = request = parse(s["text"])
        self.ref_index = rec.reference(s["code"])
        self.reference = reference = products.iloc[self.ref_index]
        category, _ = rec.choose_category(request, reference)
        in_category = rec.in_category(category)
        candidates = in_category & (products.family_id != reference.family_id).to_numpy()
        verdicts = constraints.check(products[candidates], request.hard)
        self.eligible = np.zeros(len(products), dtype=bool)
        self.eligible[np.flatnonzero(candidates)[verdicts.eligible.to_numpy()]] = True
        generic = reference.get("generic_name")
        query = query_text(request, rec.category_name(category), generic if isinstance(generic, str) else "")
        self.keyword = np.asarray(search.keyword_scores(query), float) if query else np.zeros(len(products))
        self.dense = np.asarray(search.dense_scores(query), float) if query else np.zeros(len(products))
        self.similarity = search.vectors @ search.vectors[self.ref_index]
        self.population = products[in_category]
        self.relevance = {d: self.fuse(d) for d in (True, False)}

    def fuse(self, dense):
        scores = np.zeros(len(self.keyword))
        lists = [top(self.keyword, self.eligible, FUSION_DEPTH, positive_only=True)]
        if dense:
            lists.append(top(self.dense, self.eligible, FUSION_DEPTH))
        for i, value in rrf(lists):
            scores[i] = value
        return scores

    def sort_by_n(self, dense, k):
        """B2 / P1: the top 50 eligible by relevance, sorted by nutrient improvement."""
        relevance = self.relevance[dense]
        chosen = top(relevance, self.eligible, 50, positive_only=True)
        ranked = rank.score(self.rec.products.iloc[chosen], relevance[chosen], self.similarity[chosen],
                            self.reference, self.request.goals, self.population, rank.Weights(0, 0, 1))
        return list(rank.collapse_families(ranked).code[:k])

    def full(self, weights, mmr_lambda, k, dense=True):
        """P2 and its ablations: the same steps as Recommender.recommend."""
        relevance = self.relevance[dense]
        chosen = rank.candidate_set(relevance, self.similarity, self.eligible)
        ranked = rank.score(self.rec.products.iloc[chosen], relevance[chosen], self.similarity[chosen],
                            self.reference, self.request.goals, self.population, weights)
        ranked = rank.collapse_families(ranked)
        vectors = self.rec.search.vectors[ranked.index.to_numpy()[:rank.MMR_POOL]]
        return list(rank.mmr(ranked, vectors, k, lam=mmr_lambda).code)


def b3(rec, s, k):
    """Open Food Facts' own search: category + US + no declared allergen or trace, in its popularity order.
    It has no notion of 'similar' or 'less sugar'. Cached so the run is reproducible."""
    cache = EVAL / "b3_cache" / f"{s['id']}.json"
    if not cache.exists():
        request = parse(s["text"])
        category, _ = rec.choose_category(request, rec.products.iloc[rec.reference(s["code"])])
        parts = [f'categories:"{category}"', 'countries:"en:united-states"']
        for c in request.hard:
            if c.kind == "allergen":
                for tag in ALLERGENS[c.target]["tags"]:
                    parts += [f'NOT allergens:"{tag}"', f'NOT traces:"{tag}"']
        query = " AND ".join(parts)
        url = B3_URL + "?" + urllib.parse.urlencode({"q": query, "page_size": 100, "fields": "code,product_name",
                                                     "sort_by": "-unique_scans_n"})
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as response:
            data = json.loads(response.read())
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"query": query, "fetched": time.strftime("%Y-%m-%d"), "hits": data["hits"]},
                                    indent=1), encoding="utf-8")
        time.sleep(1)  # be polite to the service
    hits = json.loads(cache.read_text(encoding="utf-8"))["hits"]
    ref_family = rec.products.family_id.iat[rec.reference(s["code"])]
    codes, families = [], {ref_family}
    for h in hits:  # same corpus as every other system: keep products we hold, one per family
        code = h["code"]
        if code in rec.by_code.index:
            family = rec.products.family_id.iat[rec.reference(code)]
            if family not in families:
                families.add(family)
                codes.append(code)
        if len(codes) == k:
            break
    return codes


def run_system(rec, prepared, name, k, weights, mmr_lambda):
    s = prepared.s
    if name == "B1":
        return list(rec.keyword_baseline(s["code"], s["text"], k=k).code)
    if name == "B2":
        return prepared.sort_by_n(dense=False, k=k)
    if name == "B3":
        return b3(rec, s, k)
    if name == "P1":
        return prepared.sort_by_n(dense=True, k=k)
    if name == "P2":
        return prepared.full(weights, mmr_lambda, k)
    if name == "P2-no-dense":
        return prepared.full(weights, mmr_lambda, k, dense=False)
    if name == "P2-no-N":
        rest = weights.alpha + weights.beta
        w = rank.Weights(weights.alpha / rest, weights.beta / rest, 0.0) if rest else rank.Weights(0.5, 0.5, 0)
        return prepared.full(w, mmr_lambda, k)
    if name == "P2-no-MMR":
        return prepared.full(weights, 1.0, k)
    raise KeyError(name)


# ================================================================ automatic metrics

def automatic(rec, s, codes):
    """Measured from the data, no grader: violations, healthier share, distinct brands, embedding diversity."""
    products = rec.products
    request = parse(s["text"])
    idx = [rec.reference(c) for c in codes]
    rows = products.iloc[idx]
    ref = products.iloc[rec.reference(s["code"])]
    violations = int((~constraints.check(rows, request.hard).eligible).sum()) if request.hard and idx else 0
    better = 0
    for _, row in rows.iterrows():
        ok = [pd.notna(row.get(g.nutrient)) and pd.notna(ref.get(g.nutrient))
              and g.direction * (row.get(g.nutrient) - ref.get(g.nutrient)) > 0 for g in request.goals]
        better += bool(ok) and all(ok)
    vectors = rec.search.vectors[idx]
    ild = float(np.mean([1 - vectors[i] @ vectors[j] for i, j in itertools.combinations(range(len(idx)), 2)])) \
        if len(idx) > 1 else 0.0
    return {"n": len(idx), "violations": violations, "healthier": better / max(len(idx), 1),
            "brands": int(rows.brand.nunique()), "ild": ild}


def negation(rec, s):
    """contamination@10 of raw BM25 when the excluded words are kept in the query vs removed."""
    request = parse(s["text"])
    if not request.hard:
        return None
    removed = s["text"].split(", and no ")[0]

    def contaminated(text):
        res = rec.keyword_baseline(s["code"], text, k=10)
        rows = rec.products.iloc[[rec.reference(c) for c in res.code]]
        return int((~constraints.check(rows, request.hard).eligible).sum()) if len(rows) else 0

    return {"kept": contaminated(s["text"]), "removed": contaminated(removed)}


def run_split(rec, split):
    scenarios = load_scenarios(split)
    weights, mmr_lambda = settings()
    out = EVAL / "runs" / split
    out.mkdir(parents=True, exist_ok=True)
    prepared = {s["id"]: Prepared(rec, s) for s in scenarios}
    auto = {"settings": {"weights": [weights.alpha, weights.beta, weights.gamma], "mmr_lambda": mmr_lambda}}
    for name in SYSTEMS + ABLATIONS:
        lines, metrics, times = [], [], []
        for s in scenarios:
            start = time.time()
            codes = run_system(rec, prepared[s["id"]], name, POOL_DEPTH, weights, mmr_lambda)
            times.append(time.time() - start)
            lines += [f"{s['id']} Q0 {c} {i} {POOL_DEPTH + 1 - i} {name}" for i, c in enumerate(codes, 1)]
            metrics.append({"id": s["id"], "kind": s["kind"], **automatic(rec, s, codes[:K])})
        (out / f"{name}.trec").write_text("\n".join(lines) + "\n", encoding="utf-8")
        auto[name] = {"per_scenario": metrics, "latency_p50": float(np.median(times)),
                      "latency_p95": float(np.percentile(times, 95))}
        print(f"{split} {name}: median {np.median(times):.3f}s")
    # End-to-end latency of the real entry point, including parsing and explanations.
    times = []
    for s in scenarios:
        start = time.time()
        rec.recommend(s["code"], s["text"], k=K, weights=weights, mmr_lambda=mmr_lambda)
        times.append(time.time() - start)
    auto["end_to_end"] = {"p50": float(np.median(times)), "p95": float(np.percentile(times, 95))}
    auto["negation"] = {s["id"]: negation(rec, s) for s in scenarios}
    (out / "auto.json").write_text(json.dumps(auto, indent=2), encoding="utf-8")


# ================================================================ pooling and sheets

def read_run(split, name):
    path = EVAL / "runs" / split / f"{name}.trec"
    rows = [line.split() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return pd.DataFrame(rows, columns=["qid", "q0", "code", "rank", "score", "system"]).astype({"rank": int})


def make_sheets(rec, split):
    """Pool the top 10 of every system, shuffle, hide the systems. Each grader gets the same items in a
    different order; key.csv says which system returned what and must not be opened before scoring."""
    scenarios = {s["id"]: s for s in load_scenarios(split)}
    runs = pd.concat([read_run(split, n) for n in SYSTEMS + ABLATIONS])
    pooled = runs[["qid", "code"]].drop_duplicates()
    rows = []
    for qid, code in pooled.itertuples(index=False):
        s = scenarios[qid]
        p = rec.products.iloc[rec.reference(code)]
        ingredients = p.ingredients_text if isinstance(p.ingredients_text, str) else ""
        has_exclusion = bool(parse(s["text"]).hard)
        rows.append({"qid": qid, "code": code, "original": s["reference"], "wants": s["text"],
                     "suggested": f"{p['name']} ({p.brand if isinstance(p.brand, str) and p.brand.strip() else 'no brand'})", "category": rec.category_name(p.category),
                     "ingredients": ingredients[:300],
                     "allergens declared": ", ".join(t.split(":")[-1] for t in p.allergen_tags) or "none listed",
                     "may contain": ", ".join(t.split(":")[-1] for t in p.trace_tags) or "none listed",
                     "mark (0/1/2)": "",
                     "exclusion (satisfied/violated/cannot tell)": "" if has_exclusion else "n/a",
                     "note": ""})
    sheet = pd.DataFrame(rows)
    folder = (EVAL if split == "dev" else PRIVATE) / "sheets" / split
    folder.mkdir(parents=True, exist_ok=True)
    for i, grader in enumerate(["grader1", "grader2"]):
        shuffled = sheet.sample(frac=1, random_state=SEED + i).reset_index(drop=True)
        shuffled.insert(0, "row", range(1, len(shuffled) + 1))
        shuffled.to_csv(folder / f"{grader}.csv", index=False, encoding="utf-8-sig")
    runs.to_csv(folder / "key.csv", index=False)
    print(f"{len(sheet)} items per grader -> {folder}")


# ================================================================ labels, agreement, scoring

MARK, EXCL = "mark (0/1/2)", "exclusion (satisfied/violated/cannot tell)"


def sheets_folder(split):
    return (EVAL if split == "dev" else PRIVATE) / "sheets" / split


def read_grades(split):
    folder = sheets_folder(split)
    # keep_default_na=False: "n/a" must stay the text "n/a", and a blank must stay blank (an error).
    g = [pd.read_csv(folder / f"grader{i}.csv", dtype=str, keep_default_na=False) for i in (1, 2)]
    # Every pooled item must come back exactly once from each grader. Sheets edited by hand or by a
    # chat model can lose rows, duplicate them, or turn barcodes into numbers (dropping leading zeros),
    # so match on the barcode without leading zeros and fail loudly on anything missing or extra.
    key = pd.read_csv(folder / "key.csv", dtype=str, keep_default_na=False)
    pool = key[["qid", "code"]].drop_duplicates()
    canonical = {(q, c.lstrip("0")): c for q, c in pool.itertuples(index=False)}
    for i, sheet in enumerate(g, 1):
        sheet["code"] = [canonical.get((q, str(c).strip().lstrip("0")), str(c).strip())
                         for q, c in zip(sheet.qid.str.strip(), sheet.code)]
        sheet["qid"] = sheet.qid.str.strip()
        pairs = list(zip(sheet.qid, sheet.code))
        expected = set(map(tuple, pool.values))
        missing = expected - set(pairs)
        extra = set(pairs) - expected
        dupes = len(pairs) - len(set(pairs))
        if missing or extra or dupes:
            sys.exit(f"grader{i}.csv: {len(missing)} pooled rows missing, {len(extra)} unknown rows, "
                     f"{dupes} duplicated rows. Every row of the original sheet must come back exactly once."
                     + (f" First missing: {sorted(missing)[:3]}" if missing else ""))
    merged = g[0].merge(g[1], on=["qid", "code"], suffixes=("_1", "_2"))
    for i in (1, 2):
        marks = merged[f"{MARK}_{i}"].str.strip()
        bad = ~marks.isin(["0", "1", "2"])
        if bad.any():
            sys.exit(f"grader{i}: {int(bad.sum())} rows have no valid mark (0, 1 or 2).")
        merged[f"{MARK}_{i}"] = marks.astype(int)
        excl = merged[f"{EXCL}_{i}"].str.strip().str.lower()
        bad = ~excl.isin(["satisfied", "violated", "cannot tell", "n/a"])
        if bad.any():
            sys.exit(f"grader{i}: {int(bad.sum())} rows have no valid exclusion status "
                     "(satisfied, violated, cannot tell; n/a is pre-filled where nothing is excluded).")
        merged[f"{EXCL}_{i}"] = excl
    return merged


def weighted_kappa(a, b, levels=3):
    """Cohen's kappa with quadratic weights."""
    a, b = np.asarray(a, int), np.asarray(b, int)
    observed = np.zeros((levels, levels))
    for x, y in zip(a, b):
        observed[x, y] += 1
    observed /= observed.sum()
    expected = np.outer(observed.sum(1), observed.sum(0))
    w = np.array([[(i - j) ** 2 for j in range(levels)] for i in range(levels)], float)
    return 1 - (w * observed).sum() / (w * expected).sum()


def kappa(split):
    """Agreement before discussion, and the list of items the graders must adjudicate together."""
    merged = read_grades(split)
    k = weighted_kappa(merged[f"{MARK}_1"], merged[f"{MARK}_2"])
    raw = float((merged[f"{MARK}_1"] == merged[f"{MARK}_2"]).mean())
    differ = merged[(merged[f"{MARK}_1"] != merged[f"{MARK}_2"]) |
                    (merged[f"{EXCL}_1"].astype(str) != merged[f"{EXCL}_2"].astype(str))]
    cols = ["qid", "code", "original_1", "wants_1", "suggested_1", f"{MARK}_1", f"{MARK}_2", f"{EXCL}_1", f"{EXCL}_2"]
    adj = differ[cols].assign(**{"final mark": "", "final exclusion": ""})
    adj.to_csv(sheets_folder(split) / "adjudicate.csv", index=False, encoding="utf-8-sig")
    summary = {"items": len(merged), "raw_agreement": raw, "weighted_kappa": float(k), "to_adjudicate": len(adj)}
    (sheets_folder(split) / "agreement.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


def qrels(split):
    """Final gain per (qid, code). Adjudicated values win; where none was given the lower mark is used.
    Gain is 0 unless the exclusion status is satisfied (D-012), for scenarios with exclusions."""
    merged = read_grades(split)
    merged["mark"] = merged[[f"{MARK}_1", f"{MARK}_2"]].min(axis=1)
    e1, e2 = merged[f"{EXCL}_1"], merged[f"{EXCL}_2"]
    merged["excl"] = np.where(e1 == e2, e1, "cannot tell")
    adj_path = sheets_folder(split) / "adjudicate.csv"
    if adj_path.exists():
        adj = pd.read_csv(adj_path, dtype=str, keep_default_na=False)
        for _, a in adj.iterrows():
            m = (merged.qid == a.qid) & (merged.code == a.code)
            if a["final mark"].strip() in ("0", "1", "2"):
                merged.loc[m, "mark"] = int(a["final mark"])
            if a["final exclusion"].strip():
                merged.loc[m, "excl"] = str(a["final exclusion"]).strip().lower()
    gain = np.where(merged.excl.isin(["satisfied", "n/a"]), merged.mark, 0)
    return {(q, c): int(g) for q, c, g in zip(merged.qid, merged.code, gain)}


def ndcg(gains, ideal, k=K):
    disc = 1 / np.log2(np.arange(2, k + 2))
    dcg = sum(g * d for g, d in zip(gains[:k], disc))
    idcg = sum(g * d for g, d in zip(sorted(ideal, reverse=True)[:k], disc))
    return dcg / idcg if idcg else 0.0


def per_scenario(labels, ids, ranked):
    """P@5 (marked 2), nDCG@5, judged@5 for one system's ranked codes per scenario."""
    out = {"P@5": [], "nDCG@5": [], "judged@5": []}
    for q in ids:
        codes = ranked.get(q, [])[:K]
        gains = [labels.get((q, c), 0) for c in codes]
        ideal = [g for (qq, _), g in labels.items() if qq == q]
        out["P@5"].append(sum(g == 2 for g in gains) / K)
        out["nDCG@5"].append(ndcg(gains, ideal))
        out["judged@5"].append(sum((q, c) in labels for c in codes) / K)
    return out


def bootstrap(values, n=10000):
    rng = np.random.default_rng(SEED)
    values = np.asarray(values, float)
    return np.percentile(rng.choice(values, (n, len(values))).mean(1), [2.5, 97.5])


def randomization(a, b, n=10000):
    """Paired two-sided sign-flip randomization test on the mean difference."""
    rng = np.random.default_rng(SEED)
    d = np.asarray(a, float) - np.asarray(b, float)
    signs = rng.choice([-1, 1], (n, len(d)))
    return float(((np.abs((signs * d).mean(1)) >= abs(d.mean()) - 1e-12).sum() + 1) / (n + 1))


def holm(pvalues):
    order = np.argsort(pvalues)
    adjusted, running = np.empty(len(pvalues)), 0.0
    for r, i in enumerate(order):
        running = max(running, min(1.0, pvalues[i] * (len(pvalues) - r)))
        adjusted[i] = running
    return adjusted


def tune(rec):
    """Grid over the simplex (step 0.1) and MMR lambda on dev labels; objective mean nDCG@5 (unjudged = 0)."""
    labels = qrels("dev")
    scenarios = load_scenarios("dev")
    ids = [s["id"] for s in scenarios]
    prepared = {s["id"]: Prepared(rec, s) for s in scenarios}
    grid = [(a / 10, b / 10, round(1 - a / 10 - b / 10, 1)) for a in range(11) for b in range(11 - a)]
    results = []
    for w in grid:
        weights = rank.Weights(*w)
        for lam in (0.5, 0.7, 0.9, 1.0):
            ranked = {q: prepared[q].full(weights, lam, K) for q in ids}
            m = per_scenario(labels, ids, ranked)
            results.append({"weights": list(w), "mmr_lambda": lam, "nDCG@5": float(np.mean(m["nDCG@5"])),
                            "P@5": float(np.mean(m["P@5"])), "judged@5": float(np.mean(m["judged@5"]))})
    table = pd.DataFrame(results).sort_values(["nDCG@5", "judged@5"], ascending=False)
    table.to_csv(EVAL / "tuning_dev.csv", index=False)
    best = table.iloc[0]
    tuned = {"weights": best.weights, "mmr_lambda": float(best.mmr_lambda), "dev_nDCG@5": float(best["nDCG@5"]),
             "dev_judged@5": float(best["judged@5"])}
    (EVAL / "tuned.json").write_text(json.dumps(tuned, indent=2), encoding="utf-8")
    print(table.head(10).to_string(index=False))
    if tuned["dev_judged@5"] < 0.8:
        print("\nWARNING: under 80% of the chosen setting's top 5 is judged. Label the unjudged items "
              "(run dev, sheets dev again) and re-tune before freezing.")
    corner = sum(x == 0 for x in tuned["weights"]) >= 2
    if corner:
        print("Note: the best setting is a corner of the simplex: one signal dominates. Say so in the report.")


def score(split):
    labels = qrels(split)
    scenarios = load_scenarios(split)
    ids = [s["id"] for s in scenarios]
    kinds = {s["id"]: s["kind"] for s in scenarios}
    auto = json.loads((EVAL / "runs" / split / "auto.json").read_text(encoding="utf-8"))
    agreement_path = sheets_folder(split) / "agreement.json"
    agreement = json.loads(agreement_path.read_text(encoding="utf-8")) if agreement_path.exists() else None

    per = {}
    for name in SYSTEMS + ABLATIONS:
        run = read_run(split, name)
        ranked = {q: list(g.sort_values("rank").code) for q, g in run.groupby("qid")}
        per[name] = per_scenario(labels, ids, ranked)

    w = auto["settings"]
    out = [f"# Results: {split} ({len(ids)} scenarios, 18K sample corpus)", "",
           f"P2 settings: alpha, beta, gamma = {w['weights']}, MMR lambda = {w['mmr_lambda']}. "
           "Generated by `python -m foodswap.evaluate score`.", ""]
    if agreement:
        adj_path = sheets_folder(split) / "adjudicate.csv"
        settled = 0
        if adj_path.exists():
            adj_rows = pd.read_csv(adj_path, dtype=str, keep_default_na=False)
            settled = int((adj_rows["final mark"].str.strip().isin(["0", "1", "2"])
                           | adj_rows["final exclusion"].str.strip().ne("")).sum())
        fallback = agreement["to_adjudicate"] - settled
        by = agreement.get("adjudicated_by", "a person")
        out += [f"Graders: {agreement['items']} pooled items; raw agreement {agreement['raw_agreement']:.2f}, "
                f"quadratic-weighted Cohen's kappa {agreement['weighted_kappa']:.2f} (before adjudication). "
                f"The graders disagreed on {agreement['to_adjudicate']} items: {settled} were adjudicated by {by}, "
                f"{fallback} used the fallback rule (the lower mark; a disagreeing exclusion status counts as "
                "'cannot tell', so the item earns no gain).", ""]
    out += ["## Graded metrics (mean over scenarios, 95% bootstrap interval)", "",
            "| System | P@5 | nDCG@5 | judged@5 |", "|---|---|---|---|"]
    for name in SYSTEMS + ABLATIONS:
        m = per[name]
        p_lo, p_hi = bootstrap(m["P@5"])
        n_lo, n_hi = bootstrap(m["nDCG@5"])
        out.append(f"| {name} | {np.mean(m['P@5']):.3f} [{p_lo:.2f}, {p_hi:.2f}] | "
                   f"{np.mean(m['nDCG@5']):.3f} [{n_lo:.2f}, {n_hi:.2f}] | {np.mean(m['judged@5']):.2f} |")

    comparisons = [("P2", "B2"), ("P1", "B2"), ("P2", "P1"), ("P2", "B1"), ("P2", "B3"),
                   ("P2", "P2-no-dense"), ("P2", "P2-no-N"), ("P2", "P2-no-MMR")]
    diffs = [np.asarray(per[a]["nDCG@5"]) - np.asarray(per[b]["nDCG@5"]) for a, b in comparisons]
    pvals = [randomization(per[a]["nDCG@5"], per[b]["nDCG@5"]) for a, b in comparisons]
    adj = holm(pvals)
    out += ["", "## Paired differences in nDCG@5", "",
            "Two-sided paired randomization test (10,000 sign flips), Holm-corrected across all rows. "
            "A difference is claimed only if the 95% interval excludes zero AND the Holm-corrected p is below 0.05; "
            "an interval that excludes zero without a significant corrected p is reported as a trend only.", "",
            "| Comparison | mean diff | 95% CI | wins/ties/losses | p | Holm p | Claim |", "|---|---|---|---|---|---|---|"]
    for (a, b), d, p, h in zip(comparisons, diffs, pvals, adj):
        lo, hi = bootstrap(d)
        direction = "better" if lo > 0 else ("worse" if hi < 0 else None)
        if direction is None:
            claim = "no claim"
        elif h < 0.05:
            claim = "improves" if direction == "better" else "worse"
        else:
            claim = f"trend {direction}, not significant after correction"
        out.append(f"| {a} vs {b} | {d.mean():+.3f} | [{lo:+.2f}, {hi:+.2f}] | "
                   f"{int((d > 0).sum())}/{int((d == 0).sum())}/{int((d < 0).sum())} | {p:.3f} | {h:.3f} | {claim} |")

    out += ["", "## nDCG@5 by scenario kind", "", "| System | " + " | ".join(sorted(set(kinds.values()))) + " |",
            "|---|" + "---|" * len(set(kinds.values()))]
    for name in SYSTEMS:
        vals = [np.mean([v for q, v in zip(ids, per[name]["nDCG@5"]) if kinds[q] == k]) for k in sorted(set(kinds.values()))]
        out.append(f"| {name} | " + " | ".join(f"{v:.3f}" for v in vals) + " |")

    out += ["", "## Automatic metrics (top 5, from the data, no grading)", "",
            "| System | violations@5 (total) | healthier share | distinct brands@5 | intra-list distance@5 | scenarios with 5 results | median latency (s) |",
            "|---|---|---|---|---|---|---|"]
    for name in SYSTEMS + ABLATIONS:
        m = auto[name]["per_scenario"]
        out.append(f"| {name} | {sum(x['violations'] for x in m)} | {np.mean([x['healthier'] for x in m]):.2f} | "
                   f"{np.mean([x['brands'] for x in m]):.1f} | {np.mean([x['ild'] for x in m]):.3f} | "
                   f"{sum(x['n'] >= K for x in m)}/{len(m)} | {auto[name]['latency_p50']:.3f} |")
    e2e = auto["end_to_end"]
    out += ["", f"End-to-end P2 latency (parse, filter, retrieve, rank, explain): p50 {e2e['p50']:.3f} s, "
            f"p95 {e2e['p95']:.3f} s.", "",
            "## Negation test: raw BM25 contamination@10", "",
            "Products in the top 10 that violate the exclusion, with the excluded words kept in the query vs removed.", "",
            "| Scenario | kept | removed |", "|---|---|---|"]
    neg = {k: v for k, v in auto["negation"].items() if v}
    out += [f"| {k} | {v['kept']} | {v['removed']} |" for k, v in neg.items()]
    if neg:
        out.append(f"| **total** | **{sum(v['kept'] for v in neg.values())}** | "
                   f"**{sum(v['removed'] for v in neg.values())}** |")
    path = EVAL / f"results_{split}.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


# ================================================================ main

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["scenarios", "run", "sheets", "kappa", "tune", "score"])
    parser.add_argument("split", nargs="?", choices=["dev", "heldout"], default="dev")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.command == "kappa":
        return kappa(args.split)
    if args.command == "score":
        return score(args.split)
    rec = Recommender.load("sample")
    if args.command == "scenarios":
        scenarios = make_scenarios(rec)
        PRIVATE.mkdir(parents=True, exist_ok=True)
        for split in ("dev", "heldout"):
            chosen = [s for s in scenarios if s["split"] == split]
            scenario_path(split).write_text("".join(json.dumps(s) + "\n" for s in chosen), encoding="utf-8")
        for s in scenarios:
            print(s["split"], s["id"], s["kind"], s["eligible"], s["reference"], "|", s["text"])
        counts = pd.Series([s["category"] for s in scenarios]).value_counts().to_dict()
        print("per category:", counts)
    elif args.command == "run":
        run_split(rec, args.split)
    elif args.command == "sheets":
        make_sheets(rec, args.split)
    elif args.command == "tune":
        tune(rec)


if __name__ == "__main__":
    main()
