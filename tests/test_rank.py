import numpy as np
import pandas as pd
import pytest

from foodswap.rank import (Weights, candidate_set, collapse_families, minmax, mmr, nutrient_deltas, percentiles,
                           score)
from foodswap.schema import NutrientGoal


def test_weights_must_sum_to_one():
    Weights(0.5, 0.5, 0.0)
    with pytest.raises(ValueError):
        Weights(0.5, 0.5, 0.5)
    with pytest.raises(ValueError):
        Weights(1.2, -0.2, 0.0)


def test_minmax():
    assert minmax([2, 4, 6]).tolist() == [0, 0.5, 1]
    assert minmax([3, 3]).tolist() == [0, 0]


def test_percentiles_use_mid_ranks_and_keep_missing_values_missing():
    population = np.array([1.0, 2.0, 3.0, 4.0, np.nan])
    result = percentiles(population, [0.0, 2.0, 5.0, np.nan])
    assert result[:3].tolist() == [0.0, 0.375, 1.0]
    assert np.isnan(result[3])


def test_candidates_are_top_by_relevance_plus_top_by_similarity():
    relevance = np.array([0.9, 0.8, 0.0, 0.0, 0.1])
    similarity = np.array([0.0, 0.1, 0.9, 0.2, 0.0])
    eligible = np.array([True, True, True, True, False])
    assert candidate_set(relevance, similarity, eligible, depth=1).tolist() == [0, 2]


def test_products_with_no_relevance_come_in_only_through_similarity():
    relevance = np.array([0.9, 0.0, 0.0, 0.0])
    similarity = np.array([0.5, 0.1, 0.9, 0.2])
    assert candidate_set(relevance, similarity, np.ones(4, bool), depth=2).tolist() == [0, 2]


def frame(sugars, basis="g"):
    return pd.DataFrame({"code": [str(i) for i in range(len(sugars))], "sugars": sugars, "basis": basis,
                         "scans": 0, "family_id": range(len(sugars))})


POPULATION = frame([float(v) for v in range(1, 21)])  # sugars 1..20 g


def test_less_sugar_rewards_candidates_below_the_reference():
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    deltas = nutrient_deltas(frame([2.0, 10.0, 18.0]), reference, [NutrientGoal("sugars", -1)], POPULATION)
    d = deltas.sugars.tolist()
    assert d[0] > 0 and d[1] == pytest.approx(0) and d[2] < 0


def test_missing_candidate_value_scores_minus_one():
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    deltas = nutrient_deltas(frame([np.nan]), reference, [NutrientGoal("sugars", -1)], POPULATION)
    assert deltas.sugars[0] == -1


def test_missing_reference_value_is_compared_with_the_median():
    reference = pd.Series({"sugars": np.nan, "basis": "g"})
    deltas = nutrient_deltas(frame([1.0]), reference, [NutrientGoal("sugars", -1)], POPULATION)
    assert deltas.sugars[0] == pytest.approx(0.5 - 0.025)


def test_percentiles_are_taken_within_the_same_basis():
    population = pd.concat([frame([1.0, 2.0, 3.0], "g"), frame([10.0, 20.0, 30.0], "ml")])
    reference = pd.Series({"sugars": 2.0, "basis": "g"})
    candidate = frame([20.0], "ml")  # the middle of the drinks, like the reference among the solids
    deltas = nutrient_deltas(candidate, reference, [NutrientGoal("sugars", -1)], population)
    assert deltas.sugars[0] == pytest.approx(0)


def test_score_combines_the_three_terms():
    cands = frame([2.0, 18.0])
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    goals = [NutrientGoal("sugars", -1)]
    # Equal relevance and similarity: the lower-sugar product must win on N.
    ranked = score(cands, [1.0, 1.0], [0.5, 0.5], reference, goals, POPULATION, Weights(0.4, 0.3, 0.3))
    assert ranked.code.tolist() == ["0", "1"]
    assert ranked.N.iloc[0] > 0.5 > ranked.N.iloc[1]
    s = 0.4 * ranked.R + 0.3 * ranked.C + 0.3 * ranked.N
    assert np.allclose(ranked.S, s)


def test_without_goals_nutrition_does_not_change_the_order():
    cands = frame([2.0, 18.0])
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    ranked = score(cands, [0.1, 0.9], [0.5, 0.5], reference, [], POPULATION)
    assert ranked.code.tolist() == ["1", "0"]
    assert (ranked.N == 0).all()


def test_gamma_zero_ignores_nutrition():
    cands = frame([2.0, 18.0])
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    ranked = score(cands, [0.1, 0.9], [0.5, 0.5], reference, [NutrientGoal("sugars", -1)], POPULATION,
                   Weights(1.0, 0.0, 0.0))
    assert ranked.code.tolist() == ["1", "0"]


def test_ties_break_on_scans_then_barcode():
    cands = frame([5.0, 5.0, 5.0]).assign(scans=[1, 9, 1])
    ranked = score(cands, [1, 1, 1], [1, 1, 1], pd.Series({"sugars": 5.0, "basis": "g"}), [], POPULATION)
    assert ranked.code.tolist() == ["1", "0", "2"]


def test_families_keep_their_best_member():
    ranked = pd.DataFrame({"code": ["a", "b", "c"], "family_id": [7, 7, 8], "S": [0.9, 0.8, 0.7]})
    collapsed = collapse_families(ranked)
    assert collapsed.code.tolist() == ["a", "c"]
    assert collapsed.other_sizes.tolist() == [1, 0]


def test_empty_inputs():
    assert minmax([]).tolist() == []
    assert candidate_set(np.ones(3), np.ones(3), np.zeros(3, bool)).tolist() == []
    assert np.isnan(percentiles(np.array([np.nan]), [1.0])).all()


def test_a_goal_on_a_nutrient_the_corpus_lacks_counts_against_everyone():
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    deltas = nutrient_deltas(frame([1.0]), reference, [NutrientGoal("added_sugars", -1)], POPULATION)
    assert deltas.added_sugars[0] == -1


def ranked_with(scores):
    return pd.DataFrame({"code": [str(i) for i in range(len(scores))], "S": scores})


def test_mmr_with_lambda_one_keeps_the_score_order():
    vectors = np.eye(4)
    vectors[1] = vectors[0]  # a near-copy of the best product
    result = mmr(ranked_with([0.9, 0.8, 0.7, 0.6]), vectors, k=4, lam=1.0)
    assert result.code.tolist() == ["0", "1", "2", "3"]


def test_mmr_pushes_a_near_copy_down():
    vectors = np.eye(3)
    vectors[1] = vectors[0]
    result = mmr(ranked_with([0.9, 0.85, 0.8]), vectors, k=3, lam=0.7)
    assert result.code.tolist() == ["0", "2", "1"]
    assert result.redundancy.tolist() == [0.0, 0.0, 1.0]


def test_mmr_respects_k_and_the_pool():
    result = mmr(ranked_with([0.9, 0.8, 0.7, 0.6]), np.eye(4), k=2, pool=3)
    assert len(result) == 2
    assert mmr(ranked_with([0.5] * 4), np.eye(4), k=10, pool=3).code.tolist() == ["0", "1", "2"]
    assert mmr(ranked_with([]), np.zeros((0, 3)), k=5).empty


def test_mmr_remembers_every_earlier_pick():
    # Product 2 copies product 1 (the second pick), not product 0.
    vectors = np.array([[1, 0, 0], [0, 1, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    result = mmr(ranked_with([0.9, 0.85, 0.84, 0.6]), vectors, k=4, lam=0.7)
    assert result.code.tolist() == ["0", "1", "3", "2"]


def test_products_that_meet_every_should_come_first_whatever_their_score():
    cands = frame([2.0, 18.0, 5.0])
    reference = pd.Series({"sugars": 10.0, "basis": "g"})
    ranked = score(cands, [0.1, 0.9, 0.5], [0.5, 0.5, 0.5], reference, [], POPULATION, missed=[1, 0, 2])
    assert ranked.code.tolist() == ["1", "0", "2"]
    assert ranked.missed.tolist() == [0, 1, 2]


def test_mmr_never_lifts_a_product_that_misses_more_shoulds():
    vectors = np.eye(3)
    vectors[1] = vectors[0]  # the second product copies the first, so MMR would like to skip it...
    ranked = ranked_with([0.9, 0.85, 0.8]).assign(missed=[0, 0, 1])
    result = mmr(ranked, vectors, k=3, lam=0.5)
    assert result.code.tolist() == ["0", "1", "2"]  # ...but the third misses a should, so it stays last
