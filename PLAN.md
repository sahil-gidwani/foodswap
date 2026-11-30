# FoodSwap: 2 day implementation plan

Last updated: 2026-11-30 (after the eval-v1 freeze). This file replaces `docs/10-plan.md` (D-022). The design docs in `docs/` are still useful for details, but where they disagree with this file, this file wins.

**Status in one line:** the app works end to end on live Open Food Facts data, the evaluation code is built and tested (227 tests pass offline), dev is graded, γ = 0.75 is frozen and tagged `eval-v1` (`b9ffb0f`), and the held out snapshots and grading sheet are ready. What is left needs people: held out grading by two graders, adjudication, the report, the slides, the demo rehearsals, and the PR.

---

## 1. What changed since the first draft

The first draft planned to build everything on an 18K product snapshot from the 8 GB OFF dump. We dropped that: we decided not to download or store the dataset locally. The app now asks Open Food Facts live on every search.

| | Original proposal (4 weeks) | First draft of this plan | Now (built) |
|---|---|---|---|
| Data | about 400 products via the OFF API, cached | 18K products from the 8 GB dump, frozen | Live search on `search.openfoodfacts.org` for every request. Nothing stored on disk; responses kept in memory for 1 hour. |
| Nutrients | all | all | 6: calories, sugar, saturated fat, sodium, fiber, protein. No total fat or carbohydrates in the live data. |
| Retrieval | BM25 + OpenAI embeddings + RRF | bm25s + local embeddings + reference similarity, RRF | OFF's own search order + ingredient overlap with the reference product, merged with RRF. No embeddings. |
| Allergen rule | missing data means rejected | same | same, using the existing `allergens.py` unchanged |
| Score | αR + βC + γN | (1−γ)R + γN | (1−γ)R + γN, γ = 0.75 (tuned on dev, frozen at eval-v1) |
| Diversity | MMR | pack size collapse | pack size collapse |
| Systems graded | B1, B2, P1, P2 | B1, B2, P1, P2 | B1, B2, **B3**, P2. P1 dropped (identical to B2), B3 added (D-023). |
| Evaluation | 32 scenarios, top 10, kappa | 20 scenarios, top 5, kappa, bootstrap CIs | 20 scenarios, top 5, kappa, bootstrap CIs, all on **dated snapshots** of the live results. Harness built; grading not started. |

Why live data matters for the rest of the plan:
* **Results drift.** OFF records are edited all the time. A held out result graded today may not hold tomorrow, so evaluation runs on saved snapshots.
* **P1 equals B2.** P1 differed from B2 only by the embedding list, which no longer exists. Dropped from grading (D-023).
* **B3 is cheap now.** We already query OFF, so the "OFF's own search" baseline is now built and graded.

---

## 2. What is built

All of it runs from a fresh venv: `pip install -r requirements.txt && python -m pytest` gives 186 passed, 1 skipped (the skipped test is the old dump search, which needs `requirements-dump.txt`).

| File | What it does |
|---|---|
| `app.py` | Three step page: pick a product, say what you want, compare substitutes. Includes: a progress row; a highlighted top pick with nutrient tiles; two runners up; more options folded away; "Why this rank" popovers; an optional side by side with the B1 baseline; a "Left out" panel with grouped reasons; clarification notices; and the disclaimer on every view. Rechecked on 2026-11-30 with Streamlit's test runner: Honey Nut Cheerios, "less sugar, no peanuts", 76 of 95 eligible, no errors. |
| `.streamlit/config.toml` | Pastel light theme (cream, mint, sage green), Nunito and Fraunces fonts, rounded shapes. Built-in theme settings only, no custom CSS. |
| `foodswap/off.py` | Live client for `search.openfoodfacts.org` (US products only). Turns each record into our columns. Nutrients come from each record's Nutri-Score data. Only English ingredient text is used. `Unavailable` is raised when the service is down. **New:** swappable sources: `Live`, `Recorder` (keeps every response) and `Replay` (answers only from a snapshot file, raises `SnapshotMiss` otherwise); `save_snapshot`; service-side exclusions for B3. |
| `foodswap/parse.py` | Rule based parser, details below. |
| `foodswap/constraints.py` | `check(products, request)` returns `eligible` and a `reason` for every product. Covers allergens, the ingredient list, and max/min limits. UNKNOWN and missing values are always rejected. |
| `foodswap/rank.py` | R: RRF of OFF's search order and ingredient overlap with the reference. N: percentile improvement on the goal nutrients within the fetched pool (D-016 rules). S = (1−γ)R + γN. B2/P1 use "sort" mode. Products of one family (pack sizes) are collapsed. |
| `foodswap/explain.py` | Explanation lines built only from the two records. Differences are in grams per 100 g, never percentages. A reported 0 gets a "may be rounded" note. |
| `foodswap/pipeline.py` | `SYSTEMS` (B1, B2, B3, P1, P2, NEG, U1), `GRADED` and `Engine`. **New:** `Engine(source=...)` takes `"live"`, a snapshot path, or a source object; `gather()` returns the pool for the pilot; `recommend()` also takes a `SystemConfig` (used for γ tuning). |
| `foodswap/pilot.py` | **New (T3).** Coverage pilot over `eval/scenarios/drafts.jsonl`; writes `eval/pilot.md` and snapshots in `eval/pilot/snapshots/`. `--replay` recomputes offline. |
| `foodswap/evaluate.py` | **New (T6).** `run` (live once, then replay), `sheets` (blind, shuffled, pooled top 5 + hidden `key.csv`), `score` (automatic checks, kappa, P@5, nDCG@5, bootstrap CIs, paired P2−B2, table by constraint type, NEG and U1), `tune` (γ on dev). |
| `foodswap/schema.py` | `SystemConfig` and `Recommendation` (with `fetched`, the pool size). |
| `requirements.txt` / `requirements-dump.txt` | **New split (T1).** The app needs numpy, pandas, streamlit, pytest. The dump pipeline's duckdb, bm25s and sentence-transformers are in the second file. |
| `tests/` | `test_parse.py` (22 cases), `test_allergens.py`, **new:** `test_constraints.py` (T4), `test_pipeline.py` (T4, T5: offline fake service plus every saved snapshot), `test_explain.py` (T10), `test_evaluate.py` (T6: hand computed nDCG, kappa, bootstrap, and the run → sheets → score flow). `conftest.py` holds the hand built records. |
| `eval/` | **New.** `pilot.md` (PASS), `pilot-round1.md`, `scenarios/{drafts,dev}.jsonl` (+ `heldout.jsonl`, git-ignored until the freeze), `snapshots/dev/`, `runs/dev.json`, `sheets/dev/`, `results/dev.md`, `prereg.md` (draft). |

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

**Added after eval-v1 (app only, not used in evaluation):** `foodswap/references.py` flags products whose Open Food Facts category is top level (e.g. only "beverages"): the product picker lists them last, marks them "(broad category)" and warns when one is picked, because its substitute pool would be that whole category. Tests in `tests/test_references.py`.

**Still in the repo but not used by the app:** `foodswap/data.py` and `foodswap/search.py`, kept as tested reference code (D-023).

---

## 3. Systems, as they behave on live data

| | Query | Pool | Filters | Order | Graded |
|---|---|---|---|---|---|
| B1 | request words + reference name, any word matches | all US products | none | OFF relevance | yes |
| B2 | request words left after parsing | reference's category | all | top 50 by OFF order, sorted by N | yes |
| B3 | same as B2 | same, minus what OFF itself filters: allergen, trace and ingredient tags | OFF's only | OFF order | yes |
| P1 | same as B2 | same | all | identical to B2 on live data | no (D-023) |
| P2 | same as B2 | same | all | S = (1−γ) R + γ N, R includes ingredient overlap with the reference | yes |
| NEG | P2 with excluded words kept in the query | same | all | automatic check only | no |
| U1 | P2 with UNKNOWN allowed | same | all but unknown | automatic check only | no |

**Dev run (8 scenarios, snapshot 2026-11-30), automatic checks only** (`eval/results/dev.md`):

| | Violations in top 5 | Unknown in top 5 | Cold latency mean / p95 |
|---|---|---|---|
| B1 | 5 of 40 | 11 of 40 | 1.38 / 1.48 s |
| B2 | 0 | 0 | 1.45 / 1.51 s |
| B3 | 1 of 40 | 6 of 40 | 1.42 / 1.47 s |
| P2 | 0 | 0 | 1.45 / 1.49 s |
| U1 | 0 | 4 of 40 | |

---

## 4. Instructor feedback, and where each point stands

| Point | Status | What is left |
|---|---|---|
| Pilot the sample early to confirm enough eligible products remain | **done** | `eval/pilot.md`: PASS. Round 1 passed 19 of 24 (79%); three failures were data problems (protein missing for 46–89% of each cereal pool, a zero sugar reference, a reference reporting 0 g saturated fat). After the T3 fallbacks (D-024), 24 of 24 pass. |
| Report results by constraint type | **built** | `score` writes the table per type with n. Held out has allergen 7, goal 9, limit 4, ingredient 4, so every type gets a CI. Needs held out grades. |
| Uncertainty for the small held out set | **built** | Bootstrap 95% CIs (10,000 resamples) and a paired CI for P2−B2, tested on hand computed cases. Needs held out grades. |

---

## 5. Evaluation on live data: snapshot first, then grade

Grading and metrics never touch the live service:

1. `python -m foodswap.evaluate run --split heldout` runs each scenario once, live. Later runs replay the snapshot; `--refresh` re-records.
2. For every scenario it saves every OFF response it used to `eval/snapshots/{split}/{scenario}.json`, with the snapshot date and the cold latency of each system.
3. `Engine(source=path)` replays those files instead of calling OFF. A request the snapshot doesn't hold raises `SnapshotMiss` rather than going to the network.
4. Every system is scored on the same saved pools, so both graders see the same products, and the numbers can be recomputed later.
5. The snapshot date goes into the results and the report.

The rest of the protocol:
* **Scenarios:** 20 (5 per category, 2 dev and 3 held out), chosen from the 24 pilot drafts (C03, Y04, S06 and D05 dropped as the most marginal). Format: `eval/scenarios/{dev,heldout}.jsonl` with `id, category, reference_code, request, types, expect`. References are pinned by barcode.
* **Grading sheets:** pooled top 5 of the graded systems, shuffled, system hidden (`eval/sheets/{split}/sheet.csv`). The key is a separate file graders must not open. Dev also pools P2 at γ = 0.25 and 0.75 for tuning (140 dev items).
* **Rubric:** substitutability 0/1/2, plus exclusion status (satisfied / violated / cannot tell; prefilled "n/a" when the request excludes nothing). Strict gain counts only items whose exclusion is satisfied.
* **Graders:** two, on held out only. Weighted kappa is computed before adjudication. Without `adjudicated.csv`, `score` uses the lower grade and says so.
* **Metrics:** P@5, nDCG@5 (ideal from all graded items of the scenario), violations, unknowns, scenarios with ≥5 eligible, distinct brands, cold latency.
* **Uncertainty:** 10,000 bootstrap resamples over scenarios. A paired CI for P2−B2. No improvement is claimed unless the CI on the difference excludes 0.
* **Breakdown:** the same table for each constraint type, with n shown. CIs only where n ≥ 4.

---

## 6. Tasks

| # | Task | Owner | Status | Done when |
|---|---|---|---|---|
| T1 | Environment that runs the tests: split requirements | B | **done** | Fresh venv: `pip install -r requirements.txt && python -m pytest` passes (186 passed, 1 skipped). |
| T2 | Commit and open a PR. D-022 in `docs/decisions.md`, README updated | B | **partly done** | App and evaluation work committed: `3894187` on `nikita`, `25ad9a6`, and the freeze `b9ffb0f` on `mrunalini`. Still to do: open the PR into `main`. |
| T3 | Coverage pilot | A, D | **done** | `eval/pilot.md` PASS, 24 of 24 after the fallbacks (D-024). |
| T4 | Safety tests | A | **done** | `test_constraints.py` (FAIL / UNKNOWN / PASS, NaN under a limit, palm oil without ingredient text, "nuts" vs a peanut only product) and `test_pipeline.py` (every B2/P2 result passes every requirement, offline and on every snapshot). |
| T5 | Snapshot replay | B | **done** | `test_replay_gives_exactly_the_recorded_results` and the dev run: replay equals the recorded run. |
| T6 | Evaluation harness | D | **done** | `score` writes `eval/results/{split}.md`; `test_evaluate.py` checks nDCG, kappa and the bootstrap by hand. |
| T7 | Scenarios | D | **done** | `dev.jsonl` and `heldout.jsonl` (12 scenarios: allergen 7, goal 9, limit 4, ingredient 4) committed with the `eval-v1` tag. |
| T8 | Tune γ on dev, then freeze | B, A | **done** | γ = 0.75 (dev nDCG@5 of P2: 0.691 / 0.692 / 0.719 at 0.25 / 0.5 / 0.75; decided by C02, S04 and D03 only). Dev graded by one human grader (`eval/grades/dev/mrunalini2.csv`); an earlier AI-drafted set was replaced and also gave 0.75. Tagged `eval-v1` = `b9ffb0f`. |
| T9 | Held out run and grading | A, D | **waiting for graders** (sheet: 188 items; blank copies in `eval/grades/heldout/grader1.csv` and `grader2.csv`, to be renamed) | Two graders, each alone → `eval/grades/heldout/{name}.csv` → `score --split heldout` → adjudicate → `score` again. |
| T10 | Explanation tests | C | **done** | `test_explain.py`: banned words, and every number in an explanation matches the record, on hand built rows, the offline pipeline and every snapshot. |
| T11 | Demo prep | all | **script drafted** (`docs/demo-script.md`) | Script, 3 rehearsals, a recorded backup video. If OFF is down, run a scenario from a snapshot with `Engine(source="eval/snapshots/dev/C02.json")`. |
| T12 | Report and slides | C, D | **report drafted** (`report_draft.md`: methods, dev results and failure analysis done; held out tables, abstract numbers and author names pending). Slides not started. | Methods, results with CIs, breakdown by type, limitations (section 8). |

**Nice to have, only if ahead:**
* ~~B3, added to the graded pool.~~ Done (D-023).
* Load OFF's ingredient taxonomy into memory at startup, so allergens are inherited through ingredients ("whey" → milk) as `allergens.py` was designed to. Today the live check relies on OFF's own allergen field and the ingredient text.
* Fetch the product page API for the top 5 only, to fill in protein and other missing nutrients. **More valuable now:** the pilot found protein missing for 46–89% of each cereal pool.
* A "replay snapshot" switch in the app, so the demo can run with the wifi off.

---

## 7. Decisions

Resolved on 2026-11-30, following the recommendations:

1. **P1:** dropped from grading (D-023).
2. **Old dump pipeline:** kept as reference code; its dependencies moved to `requirements-dump.txt` (D-023).
3. **B3:** added and graded (D-023).

Still open (only the team can decide):

4. **Who is A, B, C and D**, and which two people grade. The graders must not be the people who wrote ranking or parsing.
5. **Demo date and time**, and whether a report, slides or video are due.

---

## 8. Known limitations (for the report and the demo)

* **Live data drifts.** Results come from the live OFF service and change as records are edited. The evaluation uses dated snapshots.
* **One working endpoint.** OFF's main search endpoints (`/cgi/search.pl`, `/api/v2/search`) returned "temporarily unavailable" (503) during development. We use `search.openfoodfacts.org`. If it is down, the app shows an error.
* **Six nutrients only.** The live index has calories, sugar, saturated fat, sodium, fiber and protein. **Protein is missing for 46–89% of each cereal pool and 77–87% of each snack pool** in the pilot, so cereal scenarios use no protein goals (D-024).
* **English ingredient text only.** Other languages count as missing, which makes the allergen check stricter, not looser.
* **Weaker allergen inheritance.** Without the ingredient taxonomy, an allergen is caught only through OFF's own allergen field, "may contain" list, or words in the ingredient text.
* **"Eligible" is relative.** It counts products out of the up to 100 fetched for the category, not the whole database.
* **Records can be wrong.** For example, a sweetened cereal listed at 0 g sugar, or Cinnamon Toast Crunch at 0 g saturated fat. We show records as they are, mark reported zeros as possibly rounded, and keep the disclaimer on every view.
* **Name search can pick an odd reference.** "chobani vanilla greek yogurt" resolved to a zero sugar variant. The app lets the user choose; the evaluation pins barcodes.
* **Strict filters can leave no real substitute.** On dev, D06 (Frappuccino, "no milk") returns only sodas and water from every filtered system: the filter is right, but no non-dairy coffee drink was in the pool. A similarity cutoff or a "no close substitute" message would be more honest.
* **γ rests on little evidence.** It was chosen on 8 dev scenarios graded by one person, and only 3 scenarios differ between the γ values.
* **OFF's own filters miss things.** On dev, B3 (OFF's filters only) still returned 1 violating and 6 uncheckable products in 40.

---

## 9. Cut next if behind

1. ~~P1~~ (cut, D-023).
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
