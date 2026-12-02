"""Ranking the products that pass every must.

    S(p) = α R(p) + β C(p, o) + γ N(p, o),    α + β + γ = 1

R  relevance: how well the product matches the name of the category searched in (keyword and
   meaning search fused by RRF, search.py), min-max normalized over the candidates
C  similarity to your product o: cosine of the two embeddings, min-max normalized
N  nutrient improvement over o: for each "less" or "more" row with direction d (-1 less, +1 more),
       Δ = d · (P(candidate) − P(reference))
   where P is the percentile of the value among the comparison category's products with the
   same basis (per 100 g or per 100 ml). A missing candidate value scores Δ = −1; a missing
   reference value is compared with the category median (P = 0.5). N is the mean Δ, mapped from
   [−1, 1] to [0, 1]. Without goals N is 0 for everyone: there is no implicit "healthier".

Candidates are the top `depth` products by R plus the top `depth` by C, so a product with a big
nutrient improvement but nothing in common with your product can't win on N alone.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

DEPTH = 200


@dataclass(frozen=True)
class Weights:
    # Chosen on the 12 development requests of an earlier evaluation (Nov 30, 2026): of the settings with about
    # the same substitute quality, the one that improved the asked-for nutrients most. Started at 0.4 / 0.3 / 0.3.
    alpha: float = 0.2  # relevance to the request
    beta: float = 0.2  # similarity to the reference product
    gamma: float = 0.6  # nutrient improvement

    def __post_init__(self):
        values = (self.alpha, self.beta, self.gamma)
        if min(values) < 0 or not np.isclose(sum(values), 1.0):
            raise ValueError(f"Weights must be non-negative and sum to 1, got {values}")


def minmax(values):
    values = np.asarray(values, dtype=float)
    if len(values) == 0:
        return values
    low, high = values.min(), values.max()
    return (values - low) / (high - low) if high > low else np.zeros(len(values))


def candidate_set(relevance, similarity, eligible, depth=DEPTH):
    """Indices of the top `depth` eligible products by R (R > 0 only) and the top `depth` by C."""
    eligible = np.flatnonzero(eligible)
    if len(eligible) == 0:
        return eligible
    r, c = relevance[eligible], similarity[eligible]
    by_r = eligible[np.argsort(-r, kind="stable")][: depth]
    by_r = by_r[relevance[by_r] > 0]
    by_c = eligible[np.argsort(-c, kind="stable")][: depth]
    return np.unique(np.concatenate([by_r, by_c]))


def percentiles(population, values):
    """Mid-rank percentile of each value within the population (ties count half), in [0, 1]. NaN stays NaN."""
    population = np.sort(population[~np.isnan(population)])
    values = np.asarray(values, dtype=float)
    if len(population) == 0:
        return np.full(len(values), np.nan)
    below = np.searchsorted(population, values, side="left")
    at_or_below = np.searchsorted(population, values, side="right")
    result = (below + at_or_below) / 2 / len(population)
    return np.where(np.isnan(values), np.nan, result)


def nutrient_deltas(candidates, reference, goals, population):
    """One column per goal: Δ in [−1, 1] for every candidate (see the module docstring)."""
    deltas = pd.DataFrame(index=candidates.index)
    for goal in goals:
        nutrient = goal.nutrient
        if nutrient not in population:
            deltas[nutrient] = -1.0  # the corpus doesn't have this nutrient at all
            continue
        values = pd.to_numeric(candidates[nutrient], errors="coerce").to_numpy(dtype=float)
        cand_pct = np.full(len(candidates), np.nan)
        for basis in candidates.basis.unique():
            same = (population.basis == basis).to_numpy()
            rows = (candidates.basis == basis).to_numpy()
            pool = pd.to_numeric(population[nutrient][same], errors="coerce").to_numpy(dtype=float)
            cand_pct[rows] = percentiles(pool, values[rows])

        ref_value = pd.to_numeric(pd.Series([reference.get(nutrient)]), errors="coerce").iloc[0]
        same = (population.basis == reference.get("basis")).to_numpy()
        pool = pd.to_numeric(population[nutrient][same], errors="coerce").to_numpy(dtype=float)
        ref_pct = percentiles(pool, [ref_value])[0]
        if np.isnan(ref_pct):
            ref_pct = 0.5  # reference doesn't report it: compare with the category median

        deltas[nutrient] = np.where(np.isnan(cand_pct), -1.0, goal.direction * (cand_pct - ref_pct))
    return deltas


def score(candidates, relevance, similarity, reference, goals, population, weights=Weights(), missed=None):
    """Add R, C, N, S and one delta_<nutrient> column per goal; sorted best first.

    `missed` counts, per candidate, the shoulds it doesn't meet: candidates that meet every should
    come first, then those that miss one, and so on; S orders each group. Ties break on scan count,
    then barcode, as in every system.
    """
    ranked = candidates.copy()
    ranked["R"] = minmax(relevance)
    ranked["C"] = minmax(similarity)
    if goals:
        deltas = nutrient_deltas(ranked, reference, goals, population)
        ranked["N"] = (deltas.mean(axis=1).to_numpy() + 1) / 2
        for nutrient in deltas:
            ranked[f"delta_{nutrient}"] = deltas[nutrient].to_numpy()
    else:
        ranked["N"] = 0.0
    ranked["S"] = weights.alpha * ranked.R + weights.beta * ranked.C + weights.gamma * ranked.N
    ranked["missed"] = 0 if missed is None else np.asarray(missed, dtype=int)
    return ranked.sort_values(["missed", "S", "scans", "code"], ascending=[True, False, False, True], kind="stable")


MMR_POOL = 50
MMR_LAMBDA = 0.5  # chosen with the weights, among 0.5, 0.7, 0.9 and 1.0; the starting value was 0.7


def mmr(ranked, vectors, k, lam=MMR_LAMBDA, pool=MMR_POOL):
    """Step 6: maximal marginal relevance (Carbonell and Goldstein, 1998) over the top `pool` by S.

        next = argmax over unpicked p of  λ · S(p) − (1 − λ) · max over picked q of cos(p, q)

    `vectors` holds one normalized embedding per row of `ranked`, in the same order. λ = 1 keeps the
    S order exactly. Adds "redundancy": the max cosine to the products picked before it. A product
    that misses more shoulds never goes above one that misses fewer.
    """
    top = ranked.head(pool)
    vectors = np.asarray(vectors, dtype=float)[: len(top)]
    if len(top) == 0:
        return top.assign(redundancy=[])
    scores = top.S.to_numpy(dtype=float)
    missed = top["missed"].to_numpy(dtype=float) if "missed" in top else np.zeros(len(top))
    similarity = vectors @ vectors.T
    picked, redundancy = [0], [0.0]
    closest = similarity[0].copy()
    remaining = list(range(1, len(top)))
    while remaining and len(picked) < k:
        # S and cosine both lie within [-1, 1], so a step of 10 per missed should outweighs any trade between them.
        values = lam * scores[remaining] - (1 - lam) * closest[remaining] - 10 * missed[remaining]
        best = remaining[int(np.argmax(values))]  # ties go to the earlier, higher-S product
        picked.append(best)
        redundancy.append(float(closest[best]))
        remaining.remove(best)
        closest = np.maximum(closest, similarity[best])
    return top.iloc[picked].assign(redundancy=redundancy)


def collapse_families(ranked):
    """Keep the best-scoring member of each product family and count the other pack sizes."""
    sizes = ranked.groupby("family_id").code.transform("count")
    collapsed = ranked.assign(other_sizes=sizes - 1).drop_duplicates("family_id", keep="first")
    return collapsed
