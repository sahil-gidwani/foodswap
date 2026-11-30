"""Order eligible candidates: S = (1 - gamma) R + gamma N.

R  relevance: rank fusion (RRF) of the search order and similarity to the reference product's
   ingredients, min max normalized over the candidates.
N  nutrient improvement: for each goal, d * (percentile of candidate - percentile of reference),
   percentiles taken within the candidate pool; averaged and mapped from [-1, 1] to [0, 1].
   A candidate missing the value scores -1 on that goal; a reference missing it counts as the median.
"""

import re

import numpy as np
import pandas as pd

RRF_K = 60  # as in search.py


def rrf(ranked_lists, k=RRF_K):
    """Reciprocal Rank Fusion, the same as search.rrf (copied so the live app doesn't need the indexes)."""
    fused = {}
    for ranked in ranked_lists:
        for rank, i in enumerate(ranked, start=1):
            fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (k + rank)
    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))


SIZE_WORDS = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:fl\.?\s*oz|oz|ounces?|lbs?|kg|g|ml|l|ct|count|pk|pack)\b")


def family_key(name, brand):
    text = SIZE_WORDS.sub(" ", f"{brand} {name}".lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def ingredient_similarity(cands, reference):
    ref = set(reference["ingredient_tags"])
    if not ref:
        return np.zeros(len(cands))
    return np.array([len(ref & set(t)) / len(ref | set(t)) if t else 0.0 for t in cands.ingredient_tags])


def relevance(cands, reference, use_reference):
    """Fused relevance in [0, 1]; cands are in search order."""
    lists = [np.arange(len(cands))]
    if use_reference:
        lists.append(np.argsort(-ingredient_similarity(cands, reference), kind="stable"))
    fused = dict(rrf(lists))
    r = np.array([fused[i] for i in range(len(cands))])
    span = r.max() - r.min() if len(r) else 0
    return (r - r.min()) / span if span else np.ones(len(r))


def percentiles(pool, nutrient):
    return pool[nutrient].rank(pct=True)


def nutrient_score(cands, reference, goals):
    if not goals:
        return np.full(len(cands), 0.5)
    pool = pd.concat([cands, reference.to_frame().T], ignore_index=True)
    deltas = []
    for goal in goals:
        pct = percentiles(pool.assign(**{goal.nutrient: pd.to_numeric(pool[goal.nutrient])}), goal.nutrient)
        ref_pct = pct.iloc[-1] if pd.notna(pct.iloc[-1]) else 0.5
        cand_pct = pct.iloc[:-1].to_numpy(dtype=float)
        delta = np.where(np.isnan(cand_pct), -1.0, goal.direction * (cand_pct - ref_pct))
        deltas.append(delta)
    return (np.mean(deltas, axis=0) + 1) / 2


def order(cands, reference, request, config, k):
    """Score, sort and collapse product families; returns the top k with R, N, S and family_size."""
    if cands.empty:
        return cands.assign(R=[], N=[], S=[], family_size=[])
    cands = cands.copy()
    cands["R"] = relevance(cands, reference, config.reference)
    cands["N"] = nutrient_score(cands, reference, request.goals) if config.nutrition != "none" else 0.5
    if config.nutrition == "score":
        cands["S"] = (1 - config.gamma) * cands.R + config.gamma * cands.N
        cands = cands.sort_values(["S", "scans", "code"], ascending=[False, False, True])
    elif config.nutrition == "sort":
        cands["S"] = cands.N
        cands = cands.nlargest(50, "R").sort_values(["N", "R"], ascending=False)
    else:
        cands["S"] = cands.R
        cands = cands.sort_values(["R", "scans"], ascending=False)
    cands["family"] = [family_key(n, b) for n, b in zip(cands.name, cands.brand)]
    cands["family_size"] = cands.groupby("family").code.transform("count")
    return cands.drop_duplicates("family").head(k).drop(columns="family")
