# FoodSwap evaluation: dev

8 scenarios. Snapshot dates: 2026-11-30. Bootstrap: 10,000 resamples over scenarios, 95% percentile intervals.

## Automatic checks (no grades needed)

| System | Violations in top 5 | Unknown in top 5 | Scenarios with ≥5 eligible | Mean results | Distinct brands in top 5 | Latency mean / p95 (s, live) |
|---|---|---|---|---|---|---|
| B1 | 5 of 40 | 11 of 40 | 8 of 8 | 5.0 | 2.9 | 1.38 / 1.48 |
| B2 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.5 | 1.45 / 1.51 |
| B3 | 1 of 40 | 6 of 40 | 8 of 8 | 5.0 | 4.8 | 1.42 / 1.47 |
| P2 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.2 | 1.45 / 1.49 |
| NEG | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.1 | 1.61 / 1.91 |
| U1 | 0 of 40 | 5 of 40 | 8 of 8 | 5.0 | 4.2 | 1.49 / 1.66 |
| P2g25 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.1 | 1.46 / 1.53 |
| P2g50 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.2 | n/a |

Violations: a returned product whose record fails a requirement. Unknown: a returned product whose record can't be checked. Filtered systems (B2, P2, NEG) must show 0 for both; U1 must show 0 violations.

## NEG and U1 (automatic checks)

* **NEG** (excluded words kept in the query): 5.0% of the fetched pool declares an excluded item, against 4.4% for P2. Top 5 overlap with P2 (Jaccard): 0.88. Filters still run, so NEG shows how much the query wording pulls in products that then have to be removed.
* **U1** (UNKNOWN allowed): 5 of 40 top 5 results could not be checked against at least one requirement. Under the strict rule these are left out; this is the exposure the rule prevents.

## Graded results

Final grades: **not adjudicated**; where graders disagree the lower grade is used.

| System | n | P@5 | nDCG@5 |
|---|---|---|---|
| B1 | 8 | 0.400 [0.125, 0.750] | 0.417 [0.125, 0.750] |
| B2 | 8 | 0.750 [0.375, 1.000] | 0.674 [0.375, 0.924] |
| B3 | 8 | 0.650 [0.350, 0.925] | 0.542 [0.259, 0.814] |
| P2 | 8 | 0.750 [0.375, 1.000] | 0.697 [0.375, 0.960] |
| P2g25 | 8 | 0.750 [0.475, 0.975] | 0.662 [0.393, 0.895] |
| P2g50 | 8 | 0.775 [0.475, 1.000] | 0.662 [0.388, 0.896] |

**Primary comparison, P2 − B2 nDCG@5 (paired):** 0.024 [-0.006, 0.060]; the interval includes 0: no improvement is claimed.

## By constraint type

Each scenario counts under every type it has. CIs only where n ≥ 4.

| Type | n | B1 nDCG@5 | B2 nDCG@5 | B3 nDCG@5 | P2 nDCG@5 | P2 − B2 |
|---|---|---|---|---|---|---|
| allergen | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| goal | 7 | 0.477 [0.143, 0.857] | 0.669 [0.351, 0.963] | 0.620 [0.332, 0.878] | 0.700 [0.401, 0.986] | 0.031 [0.000, 0.074] |
| ingredient | 3 | 0.000 | 0.825 | 0.506 | 0.860 | 0.034 |
| limit | 1 | 0.000 | 0.702 | 0.000 | 0.677 | -0.026 |
