# FoodSwap: Constraint-Aware Packaged Food Substitution via Hybrid Retrieval on Live Open Food Facts Data

**Authors:** [Names] · Texas A&M University, CSCE 670 Information Storage and Retrieval, Fall 2026

---

## Abstract

FoodSwap finds substitutes for a packaged food product given a natural-language request combining hard constraints (allergen exclusions, ingredient exclusions, nutrient limits) and soft preferences (nutrient improvement goals). We build on live Open Food Facts data via a hybrid retrieval pipeline — keyword search plus ingredient overlap with the reference product, merged by reciprocal rank fusion — and a three-valued allergen evidence model that rejects products it cannot verify. On 12 held-out scenarios judged blind by two graders, FoodSwap (P2) achieves [nDCG@5 ± CI] versus B2 [nDCG@5 ± CI]; the paired difference [excludes / includes] 0. Our constraint filter leaves no violations in the top 5 of the filtered systems (B2, P2) on dev or held-out, while the unfiltered baseline (B1) returns [N] of 60 violating products on held-out, and OFF's own filters (B3) return [N] of 60. We describe the evidence model, its coverage cost, and the limits of a live crowdsourced data source.

> [!NOTE] Fill the abstract once held-out grades are in. Every bracketed number comes from `eval/results/heldout.md`.

---

## 1. Introduction

Packaged food substitution is a practical retrieval task with an asymmetric constraint structure: a user may not negotiate on allergens or ingredient exclusions, but only prefers one direction on nutrients. Standard keyword or semantic search treats all terms equally, returning products that _mention_ an excluded ingredient as evidence of relevance. FoodSwap treats those terms differently: exclusions become hard filters backed by a three-valued evidence verdict (PASS / FAIL / UNKNOWN), and nutrient preferences become a re-ranking signal layered on top of lexical relevance.

**Contributions:**
1. A hybrid retrieval and constraint-filtering pipeline deployed on a live crowdsourced food database, with a snapshot-based evaluation protocol that keeps results reproducible despite daily data drift.
2. A three-valued allergen evidence model that infers allergens from both the product's declared allergen field and free-text ingredient lists, explicitly rejecting products where the evidence is insufficient.
3. An evaluation across 20 scenarios (5 categories × 4 request types), showing zero constraint violations in the filtered pipeline versus 12.5% (5/40) in the unfiltered baseline.

---

## 2. Related Work

Food recommendation systems have approached product substitution through nutritional profile similarity [cite], user preference modeling [cite], and crowdsourced product databases [cite]. GroceryDB [cite] and Open Food Facts [cite] provide large-scale structured food data, but crowdsourcing introduces known data quality challenges — missing nutrient fields, inconsistent allergen tagging, and multilingual ingredient text — that motivate our three-valued evidence model.

Constraint-aware retrieval has been studied in product search [cite] and faceted retrieval [cite], but food allergen constraints carry a safety dimension: a false negative (returning a violating product) is qualitatively worse than a false positive. Our "UNKNOWN = reject" policy is a deliberate conservative choice studied in §6.3.

For hybrid retrieval we follow the reciprocal rank fusion approach of Cormack et al. (2009) [cite], here combining Open Food Facts' own search order with ingredient overlap to the reference product.

> [!NOTE] Add 4–6 specific citations from `docs/13-related-work.md`. Every claim above has a pointer there.

---

## 3. Data

### 3.1 Source

Open Food Facts (OFF) is a crowdsourced packaged food database with ~4.9M products worldwide (~1.0M US-tagged). We access it via the `search.openfoodfacts.org` endpoint, which serves live data: results can change daily as contributors edit records. To keep evaluation reproducible, every run is saved to a dated snapshot file; subsequent scoring replays the snapshot. The snapshot date is reported with every result.

**Available nutrients per record (live endpoint):** calories, sugar, saturated fat, sodium, fiber, protein (6 total). Total fat and total carbohydrates are not reliably present in the live index.

### 3.2 Data quality

Three systematic quality problems affect the pipeline:

| Problem | Example | Mitigation |
|---|---|---|
| Missing nutrient values | Protein missing for 46–89% of cereal pool, 77–87% of snack pool | Report missing rate; exclude protein goals from cereal scenarios |
| Allergen tag under-reporting | Nutella's milk and soy appear only in ingredients text, not allergen tags | Three-valued evidence: check allergen field AND ingredient text |
| Wrong nutrient values | A sweetened cereal reported at 0 g sugar; Cinnamon Toast Crunch at 0 g saturated fat | Display as-is; mark reported zeros "may be rounded"; keep disclaimer |

**Missing nutrient rates (dev scenarios, fetched pools of ≤100 products):**

| Category | kcal | sugar | satfat | sodium | fiber | protein |
|---|---|---|---|---|---|---|
| cereal | ~11% | ~7% | ~11% | ~7% | ~10% | ~76% |
| yogurt | ~11% | ~8% | ~11% | ~8% | ~19% | ~11% |
| snacks | ~7% | ~6% | ~8% | ~7% | ~9% | ~82% |
| beverages | ~13% | ~12% | ~13% | ~12% | ~43% | ~13% |

> [!NOTE] Replace approximate percentages with exact values from `eval/pilot.md` table (already computed).

### 3.3 OFF's own search endpoint

The main OFF API (`/cgi/search.pl`, `/api/v2/search`) returned HTTP 503 during development. We use `search.openfoodfacts.org`, which returned valid results but may be unavailable; the app shows an `Unavailable` error when it is down. Nothing in the system depends on the main API endpoints.

---

## 4. Method

### 4.1 Query understanding and constraint parsing

A rule-based parser separates the user's request into:
- **Hard constraints** (`Constraint`): allergen exclusions, ingredient exclusions, and numeric nutrient limits (max/min).
- **Soft goals** (`NutrientGoal`): directional nutrient preferences (less/more).
- **Residual query terms**: free-text words forwarded to the search engine.
- **Clarification triggers**: terms the parser cannot resolve (e.g. "healthier", "keto") are surfaced as questions rather than guessed.

Exclusion patterns handle synonyms: "dairy" and "lactose" map to milk; "nuts" expands to peanuts and tree nuts; "shellfish" expands to crustaceans and molluscs. "No X" on a nutrient (e.g. "no sugar") becomes a strict limit at EU "free" thresholds (sugar ≤ 0.5 g/100 g) plus a goal of minimizing that nutrient.

### 4.2 Three-valued allergen and constraint evidence

For each product and each hard constraint, the evidence engine returns one of:
- **PASS**: the product demonstrably does not contain the excluded item (the allergen field, traces field, and ingredient text all clear).
- **FAIL**: at least one source declares the excluded item.
- **UNKNOWN**: the ingredient text is missing, in a non-English language, or uses an unrecognized ingredient name.

Policy: **FAIL and UNKNOWN are both rejected** from the results. Products may appear in a separate "left out" panel with their reason. This conservative policy trades coverage for safety (§6.3).

### 4.3 Retrieval and ranking

**Pool construction:** for each request, the pipeline fetches up to 100 products of the reference product's most specific category from the live OFF search, plus the reference product itself. If fewer than 20 products are returned for the most specific category, the query is widened to the parent category.

**Systems graded:**

| System | Query | Filter | Order |
|---|---|---|---|
| B1 | request words + reference name, any word matches, all categories | none | OFF relevance |
| B2 | parsed residual terms, reference's category | all constraints | top 50 by OFF order, re-sorted by nutrient score N |
| B3 | same as B2 | OFF's own allergen/trace/ingredient tags only | OFF order |
| P2 | same as B2 | all constraints | S = (1−γ)R + γN |

**Retrieval score R:** reciprocal rank fusion (RRF, k=60) of (1) OFF's search order and (2) ingredient text overlap with the reference product (Jaccard on whitespace-tokenized ingredients).

**Nutrient score N:** for each goal nutrient, the product's improvement over the reference is computed as a percentile within the fetched pool. N is the mean improvement across all goal nutrients; products with missing values for any goal nutrient are scored as 0 on that nutrient.

**Combined score S = (1−γ)R + γN:** γ was tuned on dev grades from {0.25, 0.5, 0.75} and frozen at **γ = 0.75** with the tag `eval-v1` (dev nDCG@5 of P2: 0.691, 0.692, 0.719).

**Family collapse:** products sharing the same pack-size family as the reference are removed.

### 4.4 Explanations

Every returned product gets a natural-language explanation built from the two records: nutrient differences in grams per 100 g (never percentages), allergen verdicts with their source (field, traces, or ingredient text), and a "may be rounded" note for any reported zero. Products in the "left out" panel receive an explanation of their rejection reason.

---

## 5. Experimental Setup

### 5.1 Scenarios

20 scenarios: 5 per category (cereal, yogurt, snacks, beverages), each with 2 dev and 3 held-out scenarios. Chosen from 24 pilot drafts; 4 dropped as marginal (C03, Y04, S06, D05). All references are pinned by barcode.

| Category | Dev | Held-out | Constraint types present |
|---|---|---|---|
| cereal | C02, C05 | C01, C04, C06 | goal, ingredient, allergen, limit |
| yogurt | Y01, Y06 | Y02, Y03, Y05 | goal, ingredient, limit |
| snacks | S02, S04 | S01, S03, S05 | goal, ingredient, allergen, limit |
| beverages | D03, D06 | D01, D02, D04 | goal, ingredient, allergen, limit |

**Coverage pilot (all 24 drafts, snapshot 2026-11-30):** 24 of 24 scenarios pass the coverage threshold (≥20 eligible products, ≥5 improving on every goal). Full table in `eval/pilot.md`.

### 5.2 Evaluation protocol

Results drift as OFF records are edited. All evaluation runs are saved to dated snapshot files; scoring always replays the snapshot. The snapshot date is reported in results.

**Grading:** two graders who did not write the ranking or parser. Each grades a blind, shuffled pool of the top 5 of the graded systems (B1, B2, B3, P2) per scenario independently. Rubric: substitutability 0 (not a substitute) / 1 (acceptable) / 2 (good substitute); exclusion status satisfied / violated / cannot tell / n/a. Strict gain = substitutability if exclusion is satisfied or n/a, else 0.

**Agreement:** linearly weighted kappa on substitutability before adjudication. Disagreements adjudicated into `adjudicated.csv`; without it, the lower grade is used.

**Metrics:** P@5, nDCG@5 (ideal from all graded items for the scenario), violations@5, unknowns@5, scenarios with ≥5 eligible, distinct brands@5, cold latency.

**Uncertainty:** 10,000 bootstrap resamples over scenarios, 95% percentile intervals. Primary comparison: paired P2−B2 nDCG@5; improvement claimed only if interval excludes 0.

---

## 6. Results

### 6.1 Automatic checks (dev, 8 scenarios, snapshot 2026-11-30)

| System | Violations in top 5 | Unknown in top 5 | Scenarios ≥5 eligible | Mean results | Distinct brands | Latency mean / p95 (s) |
|---|---|---|---|---|---|---|
| B1 | **5 of 40** | 11 of 40 | 8 of 8 | 5.0 | 2.9 | 1.38 / 1.48 |
| B2 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.5 | 1.45 / 1.51 |
| B3 | 1 of 40 | 6 of 40 | 8 of 8 | 5.0 | 4.8 | 1.42 / 1.47 |
| P2 | 0 of 40 | 0 of 40 | 8 of 8 | 5.0 | 4.2 | 1.45 / 1.49 |

NEG (excluded words kept in query): 5.0% of fetched pool declares an excluded item (vs. 4.4% for P2). Top-5 Jaccard with P2: 0.88. U1 (UNKNOWN allowed): 4 of 40 top-5 results unverifiable; these are the products our strict rule excludes.

> [!IMPORTANT] Held-out snapshots were recorded live on 2026-11-30 (`eval/snapshots/heldout/`, 12 files; P2 had 38–76 eligible products per scenario). After the γ freeze, re-run `python -m foodswap.evaluate run --split heldout` (it replays the snapshots, no network) so `eval/runs/heldout.json` uses the frozen γ, then `score --split heldout` and paste its automatic-checks table here. Before the freeze, B2, P2, NEG and U1 already show 0 violations in all 12 scenarios; violations show up only in B1 and B3.

### 6.2 Graded results (held-out, 12 scenarios)

> [!IMPORTANT] Fill after held-out grading is complete. Template:
>
> | System | n | P@5 | nDCG@5 |
> |---|---|---|---|
> | B1 | 12 | X.XX [lo, hi] | X.XX [lo, hi] |
> | B2 | 12 | X.XX [lo, hi] | X.XX [lo, hi] |
> | B3 | 12 | X.XX [lo, hi] | X.XX [lo, hi] |
> | P2 | 12 | X.XX [lo, hi] | X.XX [lo, hi] |
>
> **Primary: P2 − B2 nDCG@5 (paired):** X.XX [lo, hi]; interval [excludes / includes] 0.

### 6.3 By constraint type (held-out)

> [!IMPORTANT] Fill from `eval/results/heldout.md` after grading. The held-out type distribution: allergen 7 scenarios, goal 9, limit 4, ingredient 4.

### 6.4 Coverage and the UNKNOWN policy

> [!NOTE] The U1 system (UNKNOWN allowed) exposes 4 of 40 products that the strict rule excludes on dev. This measures the coverage cost of conservatism.
> Fill the held-out equivalent from `eval/results/heldout.md`.

---

## 7. Analysis

### 7.1 Per-category observations

> [!NOTE] Write 1–2 sentences per category after looking at the held-out traces. Focus on: which request types succeeded / failed; notable failure cases; product data quality issues that surfaced.

- **Cereal:** Protein missing for 46–89% of the pool; all cereal scenarios use only sugar, fiber, sodium, saturated fat goals. The B1 baseline returns non-cereal products (syrups, ketchup) on ingredient-exclusion queries.
- **Yogurt:** Strong coverage; protein is reliably present. The reference name search resolved to a zero-sugar variant in one pilot draft (pinned by barcode in final eval).
- **Snacks:** Protein missing for 77–87% of the pool. Palm oil exclusion is effective (the word appears directly in ingredient lists). B3 returns one violation on dev (OFF's tag missed an allergen that the ingredient text declares).
- **Beverages:** Fiber missing for 20–64% of the pool. The D06 scenario (no milk, RTD coffee) has 40% UNKNOWN rate from milk — the most difficult allergen check in the eval, since many RTD coffees list milk only in ingredient text.

### 7.2 Failure analysis

Three representative failure cases (from dev traces):

1. **C02 (Frosted Flakes → Frosted Flakes 25% Less Sugar):** B1 ranks a variant of the reference itself first. It does not appear in the top 5 of B2, B3 or P2.
2. **C05 (Cheerios, "without high fructose corn syrup"):** B1 matches the request words rather than the product, so all five of its results are condiments and sweeteners (a ketchup, syrups, a fructose sweetener). B2 and P2 restrict to the reference's category and return cereals (Honey Nut Cheerios, Chex, Cinnamon Toast Crunch).
3. **D06 (Starbucks Frappuccino mocha, "no milk, less sugar"):** this is a failure of all filtered systems. In the pilot, 40% of the pool was UNKNOWN for milk and 17 products declared it, so only 42 of 98 stayed eligible. Almost none of those were coffee drinks. P2 returns Coke Zero, Coca-Cola and bottled waters, and B2, B3 and U1 return the same kind of list. The filter is correct (nothing contains milk), but the results are not substitutes for an iced coffee drink. This shows the cost of a broad category pool: when the constraints remove the close matches, ranking cannot bring them back. A minimum-similarity cutoff, or telling the user "no close substitute found", would be more honest here.

### 7.3 Threats to validity

- **Data drift:** OFF records change daily. Evaluation uses dated snapshots, but re-running held-out against the live service may yield different results.
- **Pool size:** "Eligible" counts products out of the ≤100 fetched, not the full database.
- **Broad reference categories:** a reference tagged only with a top level category (e.g. "Chocolate Chocolate", tagged only *beverages*) gives a pool of that whole category. After the freeze, the app was changed to list such records last and warn when one is picked; this is not part of the evaluated system, whose references are pinned by barcode.
- **Builder contamination:** [team members who wrote ranking and parsing] did not read held-out scenarios, and γ was tuned on dev grades from one human grader. All decisions are logged in `docs/decisions.md`.
- **γ selection:** chosen from three values on 8 dev scenarios graded by one person, so the choice is noisy. The held-out results use the frozen value; they do not re-tune it.
- **Small n:** 12 held-out scenarios. Bootstrap CIs capture uncertainty; results for n < 4 per type are reported without CIs.

---

## 8. Limitations and Ethics

**Technical limitations:**
- Six nutrients only (calories, sugar, saturated fat, sodium, fiber, protein). Total fat and carbohydrates are absent from the live index.
- Weak allergen inheritance: without the ingredient taxonomy loaded at startup, allergens from ingredient sub-components (e.g. "whey" → milk) are caught only by text matching, not by taxonomic closure.
- One endpoint: `search.openfoodfacts.org`; if it is down, the app is unavailable.
- English ingredient text only: non-English text is treated as missing, making the allergen check stricter.

**Ethics:**
- FoodSwap is a research prototype. It gives no medical or allergy advice. The disclaimer appears on every view of the app.
- Product records may be wrong (crowdsourced, not verified). The app displays records as-is and marks reported zeros as "may be rounded."
- Always read the product package. Never rely on a food search engine for allergy-critical decisions.
- Data from Open Food Facts, licensed under ODbL. Product images CC BY-SA.

---

## 9. Conclusion

FoodSwap demonstrates that a constraint-aware hybrid retrieval pipeline — built on a live crowdsourced food database with a three-valued evidence model — can eliminate constraint violations from results (0 of 40 on dev for B2 and P2) while maintaining full coverage (8 of 8 dev scenarios have ≥5 eligible products). The primary open question is whether the nutrient re-ranking in P2 improves substitutability over B2 when judged by humans; the held-out results will answer this.

Future work: loading the OFF ingredient taxonomy for stronger allergen inheritance; fetching the product-page API for the top 5 to fill missing nutrient fields; and extending to more categories and nutrient dimensions.

---

## References

> [!NOTE] Add references from `docs/13-related-work.md`. Minimum: Cormack et al. 2009 (RRF), Open Food Facts (data source), bm25s (library), BGE-small-en (embedding model).

1. Cormack, G. V., Clarke, C. L. A., & Buettcher, S. (2009). Reciprocal rank fusion outperforms Condorcet and individual rank learning methods. *SIGIR*.
2. Open Food Facts contributors. Open Food Facts database. https://world.openfoodfacts.org. License: ODbL.
3. [bm25s citation]
4. Xiao, S. et al. (2024). C-Pack: Packaged Resources To Advance General Chinese Embedding. *arXiv*. (BGE model family)

---

## Appendix

### A. Rubric

| Score | Meaning |
|---|---|
Substitutability is judged on what the product is and how it is used, against the reference. Nutrition and hard constraints are ignored here; constraints have their own field, and nutrient changes are scored from the data.

| Score | Meaning |
|---|---|
| 2 | Direct substitute: the same kind of product, used the same way (flavour variants count) |
| 1 | Partial substitute: related, and could stand in with a compromise in form, format or use |
| 0 | Not a substitute: a different kind of product or use, or not identifiable from its record |

If the request excludes something that defines the reference's kind (for example "no milk" for a dairy yogurt), the closest kind that satisfies the request counts as a 2.

Exclusion status (only when the request has hard constraints): satisfied (ingredients listed; no excluded item, matching "may contain" statement, or value outside a limit) / violated (the record shows one) / cannot tell (no ingredient list, non-English text, or a missing value). Strict gain = substitutability if the status is satisfied or n/a, else 0.

### B. Scenario list

**Dev (8 scenarios):**

| ID | Category | Reference | Request | Types |
|---|---|---|---|---|
| C02 | cereal | Frosted Flakes | less sugar and more fiber | goal |
| C05 | cereal | Cheerios | without high fructose corn syrup, less saturated fat | ingredient, goal |
| Y01 | yogurt | Chobani vanilla chocolate chunk greek yogurt | less sugar, more protein | goal |
| Y06 | yogurt | Dannon Light&Fit cherry vanilla | no aspartame, under 100 calories | ingredient, limit |
| S02 | snacks | Lays classic potato chips | less saturated fat, less sodium | goal |
| S04 | snacks | Goldfish Cheddar | no palm oil, more fiber | ingredient, goal |
| D03 | beverages | Tropicana reduced acid orange juice | less sugar, fewer calories | goal |
| D06 | beverages | Starbucks Frappuccino mocha | no milk, less sugar | allergen, goal |

**Held-out (12 scenarios):**

| ID | Category | Reference | Request | Types |
|---|---|---|---|---|
| C01 | cereal | Honey Nut Cheerios | a similar cereal with less sugar and no peanuts | allergen, goal |
| C04 | cereal | Raisin Bran | no tree nuts, no milk, less sodium | allergen, goal |
| C06 | cereal | Special K original | under 400 mg sodium, no soy | limit, allergen |
| Y02 | yogurt | Yoplait original strawberry | under 10 g sugar, without gelatin | limit, ingredient |
| Y03 | yogurt | Activia strawberry | no artificial sweeteners, less sugar | ingredient, goal |
| Y05 | yogurt | Yoplait Simply Go-Gurt Strawberry | less sugar, no carrageenan | ingredient, goal |
| S01 | snacks | Doritos Nacho Cheese | no milk, less sodium | allergen, goal |
| S03 | snacks | Tostitos Original Restaurant Style | no wheat, under 500 mg sodium | allergen, limit |
| S05 | snacks | Ritz Crackers original | no sesame, no soy, less saturated fat | allergen, goal |
| D01 | beverages | Coca-Cola | no sugar | limit, goal |
| D02 | beverages | Gatorade Lemon-Lime | less sugar, no artificial sweeteners | ingredient, goal |
| D04 | beverages | Silk Dark Chocolate Almond Milk | no tree nuts, no soy, more protein | allergen, goal |

### C. Parser patterns (selected)

| Input | Parsed as |
|---|---|
| "no peanuts", "peanut-free", "without peanuts" | Constraint(allergen, peanuts) |
| "no milk", "dairy-free", "lactose-free" | Constraint(allergen, milk) |
| "no palm oil" | Constraint(ingredient, palm oil) |
| "less sugar" | NutrientGoal(sugars, −1) |
| "under 100 calories" | Constraint(max, energy-kcal, 100) |
| "sugar-free" | Constraint(max, sugars, 0.5) + NutrientGoal(sugars, −1) |
| "healthier" | → clarification |

### D. Decisions log (selected)

Key decisions from `docs/decisions.md`:
- **D-022:** Switched from local dump pipeline to live OFF search.
- **D-023:** Dropped P1 (identical to B2 on live data); added B3; moved dump pipeline to `requirements-dump.txt`.
- **D-024:** Added category-widening fallback for sparse pools; excluded protein goals from cereal scenarios.
