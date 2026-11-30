# FoodSwap: 2 day implementation plan

Last updated: 2026-11-30. This version replaces the first draft of this file from 2026-11-29. It also replaces `docs/10-plan.md`. The design docs in `docs/` are still useful for details, but where they disagree with this file, this file wins.

**Status in one line:** the app works end to end on live Open Food Facts data. The evaluation (pilot, scenarios, grading, metrics) has not been started, and none of the new code is committed yet.

---

## 1. What changed since the first draft

The first draft planned to build everything on an 18K product snapshot from the 8 GB OFF dump. We dropped that: we decided not to download or store the dataset locally. The app now asks Open Food Facts live on every search.

| | Original proposal (4 weeks) | First draft of this plan | Now (built) |
|---|---|---|---|
| Data | about 400 products via the OFF API, cached | 18K products from the 8 GB dump, frozen | Live search on `search.openfoodfacts.org` for every request. Nothing stored on disk; responses kept in memory for 1 hour. |
| Nutrients | all | all | 6: calories, sugar, saturated fat, sodium, fiber, protein. No total fat or carbohydrates in the live data. |
| Retrieval | BM25 + OpenAI embeddings + RRF | bm25s + local embeddings + reference similarity, RRF | OFF's own search order + ingredient overlap with the reference product, merged with RRF. No embeddings. |
| Allergen rule | missing data means rejected | same | same, using the existing `allergens.py` unchanged |
| Score | αR + βC + γN | (1−γ)R + γN | (1−γ)R + γN, γ = 0.5, not tuned yet |
| Diversity | MMR | pack size collapse | pack size collapse |
| Evaluation | 32 scenarios, top 10, kappa | 20 scenarios, top 5, kappa, bootstrap CIs | **not started**. The plan stays as in the first draft, except that it now runs on saved snapshots of the live results (section 5). |

Why live data matters for the rest of the plan:
* **Results drift.** OFF records are edited all the time. A held out result graded today may not hold tomorrow, so evaluation must run on saved snapshots.
* **P1 equals B2.** P1 differed from B2 only by the embedding list, which no longer exists, so they give identical results. Decision needed in section 7.
* **B3 is cheap now.** We already query OFF, so the "OFF's own search" baseline costs almost nothing to add back.

---

## 2. What is built

None of this is committed yet (it all shows as new or modified in `git status`). The app runs with `streamlit run app.py`, and has been checked by driving the running page.

| File | What it does |
|---|---|
| `app.py` | Three step page: pick a product, say what you want, compare substitutes. Includes: a progress row; a highlighted top pick with nutrient tiles; two runners up; more options folded away; "Why this rank" popovers; an optional side by side with the B1 baseline; a "Left out" panel with grouped reasons; clarification notices; and the disclaimer on every view. |
| `.streamlit/config.toml` | Pastel light theme (cream, mint, sage green), Nunito and Fraunces fonts, rounded shapes. Built-in theme settings only, no custom CSS. |
| `foodswap/off.py` | Live client for `search.openfoodfacts.org` (US products only). Turns each record into our columns. Nutrients come from each record's Nutri-Score data. Only English ingredient text is used; other languages count as missing. `Unavailable` is raised when the service is down. |
| `foodswap/parse.py` | Rule based parser, details below. |
| `foodswap/constraints.py` | `check(products, request)` returns `eligible` and a `reason` for every product. Covers allergens (via `allergens.check`), the ingredient list, and max/min limits. UNKNOWN and missing values are always rejected. |
| `foodswap/rank.py` | R: RRF of OFF's search order and ingredient overlap with the reference. N: percentile improvement on the goal nutrients within the fetched pool (D-016 rules). S = (1−γ)R + γN. B2/P1 use "sort" mode. Products of one family (pack sizes) are collapsed. |
| `foodswap/explain.py` | Explanation lines built only from the two records. Differences are in grams per 100 g, never percentages. A reported 0 gets a "may be rounded" note. |
| `foodswap/pipeline.py` | `SYSTEMS` (B1, B2, P1, P2, NEG, U1) and `Engine` with `find_reference()` and `recommend()`. Candidates: up to 100 products from the reference's most specific category, widening up to 2 levels if fewer than 20 come back. |
| `foodswap/schema.py` | Adds `SystemConfig` and `Recommendation` (with `fetched`, the pool size). |
| `tests/test_parse.py` | 22 cases: every allergen phrasing (including "no salt and no peanuts"), no sugar forms, limits, goals, and refusals. All pass, but so far only through a stand-in script, because pytest isn't installed (section 6, T1). |

**What the parser handles:**
* **Exclusions:** `no / zero / without / free of / avoid / allergic to / X-free / non-X`. Lists like "no milk, no eggs, or soy" work.
* **Allergen synonyms:** dairy and lactose mean milk. "nuts" means peanuts and tree nuts. "shellfish" means crustaceans and molluscs.
* **Ingredient exclusions:** palm oil, high fructose corn syrup, gelatin, aspartame, sucralose, artificial sweeteners, carrageenan.
* **Limits:** `under / at most / no more than N g|mg X` and `at least / over N g X`.
* **Goals:** `less / low / more / high / rich in X`.
* **"No X" on a nutrient:** "no sugar", "zero sugar" and "sugar-free" become a strict limit at the EU "free" thresholds per 100 g, plus a preference for the lowest values.

  | Nutrient | Limit per 100 g |
  |---|---|
  | sugar | 0.5 g |
  | sodium | 5 mg |
  | saturated fat | 0.1 g |
  | calories | 4 kcal |
* **Asks for clarification instead of guessing:** fat, carbs, added sugar, vegan, keto, organic, healthier, and any exclusion it doesn't know.

**Still in the repo but no longer used by the app:** `foodswap/data.py` and `foodswap/search.py`, the dump based pipeline. Their tests (`test_allergens.py`, `test_search.py`) still describe working code.

**Verified by hand on live data (Honey Nut Cheerios as reference):**
* "less sugar, more protein, no peanuts": 95 cereals fetched, 76 eligible. 5 are rejected for declaring peanuts and 14 as unknown.
* "no sugar and no peanuts, more fiber": 4 eligible, with the "few matches" warning.
* B1 mostly returns Honey Nut Cheerios itself, and its cards say "Not checked against your requirements".

---

## 3. Systems, as they behave on live data

| | Query | Pool | Filters | Order |
|---|---|---|---|---|
| B1 | request words + reference name, any word matches | all US products | none | OFF relevance |
| B2 | request words left after parsing | reference's category | all | top 50 by OFF order, sorted by N |
| P1 | same as B2 | same | all | **identical to B2 on live data** |
| P2 | same as B2 | same | all | S = 0.5 R + 0.5 N, R includes ingredient overlap with the reference |
| NEG | P2 with excluded words kept in the query | same | all | automatic check only |
| U1 | P2 with UNKNOWN allowed | same | all but unknown | automatic check only |

---

## 4. Instructor feedback, and where each point stands

| Point | Status | What is left |
|---|---|---|
| Pilot the sample early to confirm enough eligible products remain | **not done** | T3 below. Run it first, before scenarios are final. |
| Report results by constraint type | **not done** | Part of T6. Each scenario carries `types`. |
| Uncertainty for the small held out set | **not done** | Part of T6: bootstrap 95% CIs and a paired CI for P2−B2. |

---

## 5. Evaluation on live data: snapshot first, then grade

Grading and metrics must not touch the live service, so the evaluation runs on saved snapshots:

1. `python -m foodswap.evaluate run --split heldout` runs each scenario once, live.
2. For every scenario it saves the reference record and every fetched pool to `eval/snapshots/{split}/{scenario}.json`: the raw OFF hits and the snapshot date.
3. `Engine(source=path)` replays those files instead of calling OFF. `off.search` and `off.by_code` read from the snapshot.
4. Every system is scored on the same saved pools, so both graders see the same products, and the numbers can be recomputed later.
5. The snapshot date goes into the results and the report.

Everything else follows the first draft:
* **Scenarios:** 20 (5 per category, 2 dev and 3 held out). Format: `eval/scenarios/{dev,heldout}.jsonl` with `id, category, reference_code, request, types, expect`.
* **Grading sheets:** pooled top 5 of the graded systems, shuffled, system hidden.
* **Rubric:** substitutability 0/1/2, plus exclusion status (satisfied / violated / cannot tell). Strict gain counts only items whose exclusion is satisfied.
* **Graders:** two, on held out only. Weighted kappa is computed before adjudication.
* **Metrics:** P@5, nDCG@5, violations, scenarios with ≥5 eligible, distinct brands, latency.
* **Uncertainty:** 10,000 bootstrap resamples over scenarios. A paired CI for P2−B2. No improvement is claimed unless the CI on the difference excludes 0.
* **Breakdown:** the same table for each constraint type, with n shown. CIs only where n ≥ 4.

---

## 6. What is left to do

Ordered by priority. Each task has a done check.

| # | Task | Owner | Done when |
|---|---|---|---|
| T1 | **Environment that runs the tests.** Split `requirements.txt` into the app needs (streamlit, pandas, numpy, pytest) and the old dump pipeline needs (duckdb, bm25s, sentence-transformers), so nobody installs torch for the app. | B | `pip install -r requirements.txt && python -m pytest` passes on a fresh venv. |
| T2 | **Commit** the built work on a branch and open a PR. Add decision D-022 ("live OFF data; PLAN.md supersedes 10-plan") to `docs/decisions.md`, and update the README (run steps, live data, limitations). | B | PR open; README run steps work on a clean clone. |
| T3 | **Coverage pilot (instructor point 1).** `python -m foodswap.pilot` runs D's 24 draft scenarios live. For each draft it reports: pool size, eligible count, unknown rate per allergen, missing rate per nutrient, and how many products beat the reference on each goal. | A, D | `eval/pilot.md` committed with a PASS line. PASS means ≥75% of drafts have ≥20 eligible and ≥5 improving, and each category has ≥3 passing drafts. If it fails: switch the reference product, then the category (crackers, cereal bars), then drop that constraint type and note it. |
| T4 | **Safety tests.** `test_constraints.py` uses hand built rows, covering: FAIL / UNKNOWN / PASS; a NaN value under a limit; palm oil with no ingredient text; "nuts" rejecting a peanut only product. `test_pipeline.py` runs on snapshots: every P2/B2 result passes every requirement for every scenario. | A | Tests pass and run offline. |
| T5 | **Snapshot replay.** `Engine(source=path)` plus the snapshot writer from section 5. | B | Replaying a snapshot gives exactly the results of the live run that saved it. |
| T6 | **Evaluation harness.** `foodswap/evaluate.py` with `run`, `sheets` and `score`: kappa, bootstrap CIs, paired difference, table by constraint type, NEG and U1 numbers. `tests/test_evaluate.py` checks nDCG, kappa and the bootstrap on hand computed cases. | D | `score` writes `eval/results/heldout.md`. |
| T7 | **Scenarios.** 20 scenarios written after the pilot. Held out ones stay private until the freeze. | D | `dev.jsonl` committed; `heldout.jsonl` committed only after the `eval-v1` tag. |
| T8 | **Tune γ on dev** from {0.25, 0.5, 0.75} using one grader's dev grades. Then freeze: write `eval/prereg.md` and tag `eval-v1`. | B, A | Tag exists; prereg names P2−B2 nDCG@5 as the primary comparison. |
| T9 | **Held out run and grading.** Snapshot run, two graders independently, kappa, adjudication, `score`. | A, D | Results table with CIs and the breakdown by type. |
| T10 | **Explanation tests.** Fail the build if banned words (safe, healthy, healthier, recommended) appear. Faithfulness test: every number in an explanation matches the record. | C | Both pass on all snapshot results. |
| T11 | **Demo prep.** Script, 3 rehearsals, a recorded backup video. Plan for the risk that OFF is down: the demo can replay a snapshot with `Engine(source=...)`. | all | Backup video exists; demo works with wifi off from a snapshot. |
| T12 | **Report and slides.** Methods, results with CIs, breakdown by type, and limitations (section 8). | C, D | Submitted. |

**Nice to have, only if ahead:**
* B3 (OFF search with only its own filters), added to the graded pool.
* Load OFF's ingredient taxonomy into memory at startup, so allergens are inherited through ingredients ("whey" → milk) as `allergens.py` was designed to. Today the live check relies on OFF's own allergen field and the ingredient text.
* Fetch the product page API for the top 5 only, to fill in protein and other missing nutrients.

---

## 7. Decisions needed now

1. **P1:** drop it from grading (recommended, it was already first on the cut list) or add an embedding list back (needs the local model, about 130 MB).
2. **Old dump pipeline:** keep `data.py` and `search.py` as reference code (recommended, they are tested and cost nothing), or delete them.
3. **B3:** add it back now that it is cheap, or leave it as a limitation.
4. **Who is A, B, C and D**, and which two people grade. The graders must not be the people who wrote ranking or parsing.
5. **Demo date and time**, and whether a report, slides or video are due.

---

## 8. Known limitations (for the report and the demo)

* **Live data drifts.** Results come from the live OFF service and change as records are edited. The evaluation uses dated snapshots.
* **One working endpoint.** OFF's main search endpoints (`/cgi/search.pl`, `/api/v2/search`) returned "temporarily unavailable" (503) during development. We use `search.openfoodfacts.org`. If it is down, the app shows an error.
* **Six nutrients only.** The live index has calories, sugar, saturated fat, sodium, fiber and protein. Protein is often missing.
* **English ingredient text only.** Other languages count as missing, which makes the allergen check stricter, not looser.
* **Weaker allergen inheritance.** Without the ingredient taxonomy, an allergen is caught only through OFF's own allergen field, "may contain" list, or words in the ingredient text.
* **"Eligible" is relative.** It counts products out of the up to 100 fetched for the category, not the whole database.
* **Records can be wrong.** For example, a sweetened cereal listed at 0 g sugar. We show records as they are, mark reported zeros as possibly rounded, and keep the disclaimer on every view.

---

## 9. Cut next if behind

1. P1 (already redundant on live data).
2. The B1 side by side in the demo; show a screenshot instead.
3. Diversity metric and latency p95.
4. NEG check (keep U1).
5. Ingredient exclusions; they become clarifications.
6. Dev grading; fix γ = 0.5.
7. Held out reduced from 12 to 8 scenarios.
8. Second grader on half the held out items only.

**Never cut:**
* UNKNOWN and missing data rejection and its tests
* the disclaimer
* the pilot
* the breakdown by constraint type
* bootstrap CIs
* snapshots for evaluation
