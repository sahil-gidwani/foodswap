"""The four ways of answering a question, compared in the evaluation.

    ours           FoodSwap: musts filter; products that meet every should first; within that
                   S = 0.2 R + 0.2 C + 0.6 N; one record per product; the variety step (recommend.py)
    most_similar   only similarity: C = cosine(product's embedding, your product's embedding), highest first
    best_numbers   only nutrients: N, the improvement on the requested nutrients (rank.py), highest first;
                   with no nutrient to improve, the most popular first
    store_search   a plain keyword search box: BM25 over the request written as words plus your product's
                   name, no category and no checks

The first three look in your product's category, apply the same musts, never return your product and
keep one record per product; only the order differs. The store search box has no filters, like a
shop's website. Each takes a prepared request (Recommender.prepare) and returns barcodes, best first.
"""

import numpy as np

from foodswap import rank
from foodswap.search import top

EXTRA = 50  # candidates beyond k, so removing duplicate records still leaves k


def distinct(rec, positions, k):
    """The first k products in this order, keeping one record per product."""
    ranked = rec.products.iloc[list(positions)]
    return list(rec.collapse_duplicates(rank.collapse_families(ranked)).code[:k])


def ours(rec, request, k):
    return list(rec.ranked(request, k).code)


def most_similar(rec, request, k):
    return distinct(rec, top(request.similarity, request.eligible, k + EXTRA), k)


def best_numbers(rec, request, k):
    chosen = np.flatnonzero(request.eligible)
    zeros = np.zeros(len(chosen))
    ranked = rank.score(rec.products.iloc[chosen], zeros, zeros, request.reference, request.goals,
                        request.population, rank.Weights(0.0, 0.0, 1.0))
    return distinct(rec, ranked.index[: k + EXTRA], k)


def store_search(rec, request, k):
    return list(rec.keyword_baseline(request.reference.code, request.asked, k).code)


METHODS = {"ours": ours, "most_similar": most_similar, "best_numbers": best_numbers, "store_search": store_search}
NAMES = {"ours": "Ours", "most_similar": "Most similar", "best_numbers": "Best numbers", "store_search": "Store search"}
