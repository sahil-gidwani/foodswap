# FoodSwap evaluation: dev

8 scenarios. Snapshot dates: 2026-11-30. Bootstrap: 10,000 resamples over scenarios, 95% percentile intervals.

## Automatic checks (no grades needed)

| System | Violations in top 5 | Unknown in top 5 | Scenarios with ≥5 eligible | Mean results | Distinct brands in top 5 | Latency mean / p95 (s, live) |
|---|---|---|---|---|---|---|
| B1 | 5 of 40 | 11 of 40 | 8 of 8 | 5.0 | 2.9 | 1.38 / 1.48 |
| B2 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.5 | 1.45 / 1.51 |
| B3 | 1 of 40 | 6 of 40 | 8 of 8 | 5.0 | 4.8 | 1.42 / 1.47 |
| P2 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.2 | 1.45 / 1.49 |
| NEG | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.0 | 1.61 / 1.91 |
| U1 | 0 of 40 | 4 of 40 | 8 of 8 | 5.0 | 4.1 | 1.49 / 1.66 |
| P2g25 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.1 | 1.46 / 1.53 |
| P2g75 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.2 | 1.44 / 1.50 |

Violations: a returned product whose record fails a requirement. Unknown: a returned product whose record can't be checked. Filtered systems (B2, P2, NEG) must show 0 for both; U1 must show 0 violations.

## NEG and U1 (automatic checks)

* **NEG** (excluded words kept in the query): 5.0% of the fetched pool declares an excluded item, against 4.4% for P2. Top 5 overlap with P2 (Jaccard): 0.88. Filters still run, so NEG shows how much the query wording pulls in products that then have to be removed.
* **U1** (UNKNOWN allowed): 4 of 40 top 5 results could not be checked against at least one requirement. Under the strict rule these are left out; this is the exposure the rule prevents.

## Graded results

No grades yet in eval/grades/dev/.
