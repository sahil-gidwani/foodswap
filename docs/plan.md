# FoodSwap evaluation plan

**Who this is for:** the two people marking the results (called Alex and Sam in the examples), and the team building FoodSwap. Parts 1–5 are for everyone. The appendix is for the build team only; markers can skip it.

---

## Part 1. What FoodSwap does

FoodSwap helps someone find a **swap** for a packaged food they already buy.

The person:

1. **picks a product** they buy, for example a peanut butter granola;
2. **ticks allergens to avoid**, for example peanuts;
3. **chooses what to improve**, for example less sugar.

FoodSwap then suggests **five products** that:

- are **similar** to the one they picked;
- **don't declare** the ticked allergen;
- are **better** on the nutrient they chose.

---

## Part 2. What we are testing

FoodSwap has to **find** similar products among about 350,000. There are three ways it can search:

| Version | How it finds similar products | Everyday comparison |
|---|---|---|
| **Keyword search** (called BM25) | Looks for products that share **words** with the original: "granola", "oats", "honey" | Searching a shop's website by typing words |
| **Meaning search** | Looks for products that **mean** something similar, even with different words: it knows "muesli" is close to "granola" | Asking a shop assistant "what's like this?" |
| **Combined search** (called RRF) | Runs both searches and merges the two lists. Products that appear high in **both** lists go first. | Asking both and trusting the items they agree on |

Everything else is identical in all three versions: the same allergen check, the same way of choosing the final five.

**The question we want to answer:**

> Which search finds better swaps: keyword search, meaning search, or the combined search?

A computer can't judge whether a product is a good swap. **That is the job of the two markers.**

---

## Part 3. The test

### 3.1 The 12 questions

A **question** is one product plus what the person wants. A computer program chose 12 questions at random, each with a **different** product:

| Kind of question | Example | How many |
|---|---|---|
| Just healthier | Cheerios; less sugar | 4 |
| One allergen to avoid | Peanut Butter Granola; avoid peanuts; less sugar | 4 |
| Several allergens to avoid | Milk Chocolate Bar; avoid milk and soy; less sugar | 4 |

The program only chose questions where at least five possible swaps exist, and it picked them at random so nobody could choose easy ones.

**The 12 questions come from 12 different food categories** (for example granola, breakfast cereal, yogurt, crackers, chips, cookies, chocolate, nut butters, bread, cheese, soda and snack bars), one question per category. This keeps the test varied, so the result doesn't depend on one kind of food. Allergen questions are given to categories where products commonly contain allergens (cookies: wheat and eggs; chocolate: milk and soy; granola: peanuts and tree nuts). If a category can't produce a valid question, another category is used instead; only as a last resort may one category have two questions. Any replacement is reported. With one question per category, the results show how the versions do across many kinds of food, not how they do for any single category.

### 3.2 The suggestions

Each of the three versions suggests **5 products** for each question:

**12 questions × 3 versions × 5 suggestions = 180 suggestions.**

The versions often suggest the same product for the same question. Each product is marked only once per question, so you will mark about **120–150 products** in total.

### 3.3 What you will NOT be told

- **Which version suggested which product.** This is hidden in a separate file until all marking is finished.
- **The other marker's marks.** You each get your own sheet, in a different random order.

This keeps the test fair. Please don't try to guess which version suggested a product; it doesn't matter for your mark.

---

## Part 4. Your job as a marker

### 4.1 What you will see

Your sheet has one row per product to mark:

| Row | Original product | What the person wants | Suggested product | Its category | Its ingredients | **Your mark** | Note (optional) |
|---|---|---|---|---|---|---|---|
| 17 | Peanut Butter Granola (Brand A), granola | avoid peanuts; less sugar | Honey Oat Granola (Brand B) | granola | oats, honey, sugar, almonds… | | |

You fill in **one column: your mark**. The note column is optional.

### 4.2 The one question you answer

> **Would someone who buys the original product be happy to use this instead, in the same way?**

| Mark | Meaning | Examples (original → suggestion) |
|---|---|---|
| **2** | **Yes, without hesitation.** The same kind of product, used the same way, and close in style: similar texture and similar type of flavour. A different brand is fine. | crunchy granola → another crunchy granola · plain cornflakes → another plain flaked cereal · strawberry cup yogurt → raspberry cup yogurt · cheddar crackers → another cheese cracker |
| **1** | **Acceptable, but a compromise.** Either the same broad kind but noticeably different in style (texture, or type of flavour such as plain vs chocolate), or a related product in a different form or use. | crunchy granola → soft muesli · plain granola → chocolate granola · granola → granola bar · cold cereal → porridge oats · cup yogurt → drinking yogurt · soda → flavoured sparkling water |
| **0** | **No.** A different kind of food or use, or you can't tell what it is. | granola → rice cakes · cereal → cookies · yogurt → dessert pudding · a record with a name that makes no sense |

**Keep 2 strict.** All suggestions come from the same food category as the original, so most will look roughly right. Give 2 only when you would swap without a second thought. If you hesitate, it is a 1. This matters: if almost everything gets a 2, the test can't tell the versions apart.

**When the avoided allergen is what the product is made of:** if the person wants a yogurt without milk, a **plant-based yogurt** (soy, oat, coconut) of the same style counts as **2**. It's the closest real swap.

### 4.3 What to ignore

Judge **only** "is it the same kind of product, used the same way?". Ignore:

| Ignore | Why |
|---|---|
| **Sugar, protein and other nutrition** | The computer checks this from the data |
| **Allergens** | The computer checks this from the data |
| Price, taste, brand you like or dislike | We have no data on these, and they differ between people |
| Pack size | Pack size doesn't change what the product is |
| Which version you think suggested it | It doesn't matter for your mark |

### 4.4 When you are unsure

- **Between two marks:** choose the one you could explain to someone, and write a short note ("bar or granola? chose 1").
- **The record is confusing**, not in English, or you can't tell what the product is: mark **0** and write a note.
- **Never leave a row empty.**
- Use **only the information on the sheet**. Don't look products up online, so both markers judge from the same information.
- The same product may appear under different questions. Mark it separately each time, against that question's original product.

### 4.5 Rules

1. **Mark alone.** Don't discuss marks with the other marker until both of you have handed in your sheets.
2. **Don't look** at the hidden file or the other marker's sheet.
3. **Don't change your marks** after handing in your sheet. Differences are settled together in the next step (Part 5).
4. **Take a short break about every 30 minutes.** Marking while tired makes marks less consistent.

### 4.6 Time

| Step | Who | Time |
|---|---|---|
| Practice: mark one practice question together, agree on what 2, 1 and 0 look like, write one example of each at the top of your sheet | Both | ~10 min |
| Practice check (below) | Both | ~5 min |
| Mark your sheet | Each alone | ~45–60 min |
| Settle differences (Part 5) | Both together | ~15 min |

**Practice check.** After the practice question, count the marks. **If almost everything got a 2**, the marks are too generous: mark a second practice question, look harder for differences in style, texture and use, and write stricter examples for 2 and 1 at the top of your sheets. Start the real marking only when the practice marks use all three values.

The practice questions are never scored.

---

## Part 5. After marking

### 5.1 Step by step

1. **Hand in your sheet.** Both sheets are collected.
2. **Agreement is counted.** A program counts how often you gave the same mark, before you talk. This number shows how consistent the marking is, and it goes in the report as it is. Some disagreement is normal.
3. **Settle the differences together.** For each product where your marks differ, look at it again and agree on one mark. If you still can't agree, the **lower** mark is used. **You still don't know which version suggested each product at this point.**
4. **Final marks.** Each product now has one final mark. This is the "answer key".
5. **Reveal.** Only now is the hidden file opened, showing which version suggested what.
6. **Scoring.** A program uses the final marks to score each version (Part 6).

### 5.2 Worked example: Alex and Sam on one question

*(The products and marks here are made up, to show the steps.)*

**Question 9:** Peanut Butter Granola; avoid peanuts; less sugar.

The three versions suggested 15 products, but only **8 different ones**. Alex and Sam each see these 8, in a different order, with no versions shown.

**Their marks, made alone:**

| Product | Alex | Sam | Same? |
|---|---|---|---|
| Honey Oat Granola | 2 | 2 | ✓ |
| Almond Granola | 2 | 2 | ✓ |
| Coconut Granola | 2 | 2 | ✓ |
| Crunchy Oat Muesli | 2 | 1 | ✗ |
| Oat Granola Bar | 1 | 1 | ✓ |
| Plain Rolled Oats | 1 | 0 | ✗ |
| Trail Mix Bar | 0 | 1 | ✗ |
| Rice Cakes | 0 | 0 | ✓ |

**Agreement:** 5 of 8 the same.

**Settling the 3 differences** (still without knowing the versions):

- **Crunchy Oat Muesli:** Sam thought muesli is usually soft, so a compromise. Alex pointed out the ingredients and name show this one is crunchy oat clusters, the same texture and use as the granola. They agree on **2**.
- **Plain Rolled Oats:** Alex said "still oats". Sam said "it needs cooking, so it's not a granola swap". They can't agree, so the lower mark is used: **0**.
- **Trail Mix Bar:** on a second look, both agree it's a snack, not a breakfast granola: **0**.

**Final marks:** Honey Oat Granola 2 · Almond Granola 2 · Coconut Granola 2 · Crunchy Oat Muesli 2 · Oat Granola Bar 1 · Plain Rolled Oats 0 · Trail Mix Bar 0 · Rice Cakes 0.

---

## Part 6. How the results are calculated

*Markers don't need to do any of this; a program does it. It is here so you know what your marks are used for.*

### 6.1 Matching marks to versions

After the reveal, each version's five suggestions get their final marks. The same product always has the same final mark, whichever version suggested it.

The table below repeats products on purpose. It shows each version's own five suggestions, so a product suggested by two or three versions appears in each of their columns, with the same mark. The marking sheet showed each product only once: these 15 entries are the 8 products Alex and Sam marked in Part 5.2.

For the example question, using neutral labels X, Y and Z:

| Position | Version X | Mark | Version Y | Mark | Version Z | Mark |
|---|---|---|---|---|---|---|
| 1 | Oat Granola Bar | 1 | Crunchy Oat Muesli | 2 | Honey Oat Granola | 2 |
| 2 | Honey Oat Granola | 2 | Honey Oat Granola | 2 | Almond Granola | 2 |
| 3 | Rice Cakes | 0 | Coconut Granola | 2 | Crunchy Oat Muesli | 2 |
| 4 | Almond Granola | 2 | Trail Mix Bar | 0 | Coconut Granola | 2 |
| 5 | Plain Rolled Oats | 0 | Almond Granola | 2 | Oat Granola Bar | 1 |

### 6.2 The three scores

| Score | Question it answers | How it is worked out |
|---|---|---|
| **P@5** ("precision at 5") | How many of the five are good swaps? | Number of products marked 2, divided by 5 |
| **MRR** ("mean reciprocal rank") | How soon does the first good swap appear? | 1 divided by the position of the first product marked 2. First place = 1, second = 0.5, third = 0.33 |
| **nDCG@5** (the main score) | Are the good swaps near the top? | Each mark is multiplied by a weight for its position (1st: 1.00, 2nd: 0.63, 3rd: 0.50, 4th: 0.43, 5th: 0.39) and added up. The total is divided by the best possible total, so the score is between 0 and 1. |

**For the example question:**

The best possible total uses the best marks available for this question (four 2s and one 1) in the best order: 2×1.00 + 2×0.63 + 2×0.50 + 2×0.43 + 1×0.39 = **5.51**.

| | Version X | Version Y | Version Z |
|---|---|---|---|
| nDCG@5 | (1×1.00 + 2×0.63 + 0 + 2×0.43 + 0) ÷ 5.51 = **0.57** | (2×1.00 + 2×0.63 + 2×0.50 + 0 + 2×0.39) ÷ 5.51 = **0.91** | (2×1.00 + 2×0.63 + 2×0.50 + 2×0.43 + 1×0.39) ÷ 5.51 = **1.00** |
| P@5 | 2 ÷ 5 = **0.40** | 4 ÷ 5 = **0.80** | 4 ÷ 5 = **0.80** |
| MRR | first 2 at position 2 → **0.50** | position 1 → **1.00** | position 1 → **1.00** |

### 6.3 Across all 12 questions

The program then:

1. **averages** each score over the 12 questions, for each version;
2. gives a **likely range** for each average (because 12 questions is a small number);
3. compares the combined search with each single search: **how many questions it won, lost or tied**, and **how likely the difference is to be luck**;
4. shows the results **for each kind of question** separately;
5. repeats everything using **only Alex's marks** and **only Sam's marks**, to check the conclusion doesn't depend on one marker.

### 6.4 Measures that don't use the marks

The program also compares the versions on things it can measure from the data. These matter most if the marks turn out very similar for all three versions.

| Measure | Question it answers |
|---|---|
| **Healthier** | What share of each version's suggestions actually improve the chosen nutrient compared with the original (e.g. less sugar)? |
| **Overlap** | How many of the five suggestions do two versions share, on average? If the lists are nearly identical, the choice of search makes little difference. |
| **Allergen safety** | Does any version suggest a product that declares an excluded allergen? Expected: none. |

### 6.5 If the versions all score about the same

Possible, because all suggestions come from the same food category. The stricter 2 (Part 4.2) and the practice check (Part 4.6) make it less likely. If it still happens, the report says so plainly: within a category, the choice of search made little difference to swap quality, and the versions are then compared on the measures in 6.4. This is a valid result, not a failure.

---

## Part 7. Words used in this document

| Word | Meaning |
|---|---|
| **Original product** | The product the person already buys and wants a swap for |
| **Suggestion** | A product a version proposes as a swap |
| **Version** | One of the three ways of searching: keyword, meaning, combined |
| **BM25** | The keyword search method |
| **Meaning search** | Search by similar meaning, using a small AI model that turns product descriptions into numbers |
| **RRF** | Reciprocal Rank Fusion: the method that merges the keyword and meaning lists |
| **Mark** | Your 2, 1 or 0 for one suggested product |
| **Final mark** | The single mark agreed for a product after settling differences |
| **Answer key** | All the final marks together |
| **Agreement** | How often the two markers gave the same mark before talking |
| **PASS / FAIL / UNKNOWN** | The computer's allergen result for a product: allergen not declared / allergen declared / can't tell from the record |

---

## Appendix: for the build team

Markers can stop here.

### A.1 Data

The whole Open Food Facts dataset is downloaded once and used offline. The live API is too slow (10 requests a minute) and its data changes daily.

```
python -m foodswap.data download     # ~8 GB, once
python -m foodswap.data build        # ~1 min → 349,308 US products with allergen verdicts
python -m foodswap.search build      # ~18 min → keyword indexes and meaning-search vectors
```

One person builds; the others copy `data/corpus/` and the indexes. The report states the snapshot date.

### A.2 Allergen check

Each product gets PASS, FAIL or UNKNOWN for each of 11 allergens. About 28% are UNKNOWN per allergen, almost always because the ingredient list is missing or unreadable. Two fixes:

1. **Family borrowing.** Pack sizes of one product (same brand, same name without the size, same nutrition) share a recipe. If any size FAILs, all sizes FAIL. A size with no ingredient list takes PASS from a size that PASSes. A size with its own list keeps its own verdict.
2. **Truncation detector.** An ingredient list with an unclosed bracket, or that stops mid-word, gets UNKNOWN instead of PASS.

No other data source is used. A product with no usable ingredient list stays UNKNOWN: it is not suggested when that allergen is excluded, and the app shows it as "can't verify" with the reason. PASS means "not declared in the record", not "safe".

### A.3 How each version makes its five suggestions

1. **Search words** from the original product: name, category name, first 20 ingredient words.
2. **Filter:** PASS for every excluded allergen, same comparison category, not another pack size of the original.
3. **Search** inside the filtered products: keyword (BM25) top 200, meaning top 200, or both merged with RRF (each product gets 1 ÷ (60 + its position) from each list) top 200.
4. **Score** each of the 200, each part scaled 0–1 among them:

   ```
   Score = α·R + β·C + γ·N,  with α = β = γ = ⅓,  i.e. Score = ⅓ (R + C + N)
   R = search score from step 3
   C = similarity to the original product (meaning-search vectors)
   N = nutrient improvement (best among the candidates = 1, worst = 0, missing = 0; two nutrients averaged)
   ```

   Weights are fixed before testing and never tuned on the 12 questions. C uses the meaning-search vectors in all three versions, so the comparison is about which search finds the candidates.
5. **Top 5:** sort by score, one pack size per product.

Only step 3 differs between the versions.

### A.4 Scripts

| Command | Output |
|---|---|
| `python -m foodswap.eval make-questions --seed 42` | `eval/questions.json` (12 questions + 2–3 practice questions). One question per food category, 12 categories; 4 questions of each kind, each kind in different categories; allergen questions only in categories where the chosen product contains the allergen. Questions with fewer than five possible swaps are replaced by another category (at most two questions per category, as a last resort); replacements are counted and reported. |
| `python -m foodswap.eval run-versions eval/questions.json` | `eval/runs/bm25.txt`, `meaning.txt`, `rrf.txt` (TREC run format) |
| `python -m foodswap.eval make-sheets` | `eval/sheet_alex.csv`, `eval/sheet_sam.csv` (different random orders, no versions), `eval/hidden_key.csv` |
| `python -m foodswap.eval agree` | Agreement (raw and weighted Cohen's κ) before discussion; list of differences; after settling, `eval/qrels.txt` |
| `python -m foodswap.eval score` | `eval/results/`: nDCG@5, P@5, MRR per version via `ir_measures`; 95% bootstrap ranges; paired randomization tests (RRF vs BM25, RRF vs meaning, Holm-corrected); won/lost/tied; per kind; per marker |
| `python -m foodswap.eval checks` | Checks with no marking (A.5) |

The code is frozen (git tag) before `run-versions` and not changed afterwards.

### A.5 Checks that need no marking

| Check | How |
|---|---|
| Plain search ignores "no peanuts" | Plain search, no filter, on text like "granola no peanuts" for each allergen question; count results that FAIL the allergen. Repeat with "no peanuts" deleted. Compare with the filtered versions (expected 0). |
| Allergen safety | Suggestions from any version that FAIL an excluded allergen |
| Healthier | Share of suggestions that improve the chosen nutrient vs the original, per version |
| Overlap | Average number of suggestions shared by each pair of versions per question |
| Coverage | Questions replaced for having fewer than five possible swaps |
| UNKNOWN | Products removed as UNKNOWN, before and after the allergen fixes |

### A.6 Order of work

| # | Task | Who | Needs |
|---|---|---|---|
| 1 | Download and build the data | DATA | — |
| 2 | Family borrowing and truncation detector, with tests | DATA | 1 |
| 3 | Search words, score, top 5; the three version settings | RANK, QUX | — |
| 4 | Question script; 12 questions + practice questions | EVAL | 1 |
| 5 | Practice run; fix bugs only; freeze the code | RANK | 2, 3, 4 |
| 6 | Run the versions; make the sheets and the hidden key | RANK | 5 |
| 7 | Marking (Parts 4–5) | Alex and Sam (DATA, EVAL) | 6 |
| 8 | Scoring and checks | RANK, QUX | 7 |
| 9 | Demo app | QUX | 3 |
| 10 | Report, video, demo | all | 8, 9 |

### A.7 Out of scope (future work in the report)

- Free-text requests and a request parser; numeric limits; a keywords box.
- Other baselines (keyword search + sort by sugar; Open Food Facts search; Yuka-style "same category, better Nutri-Score") and further ablations.
- Diversity step (MMR).
- Filling missing ingredient lists from USDA FoodData Central by barcode. Not implemented.
- Hand review of unknown ingredients, own ingredient parsing, OCR.
- People marking allergen compliance; a photo audit of PASS verdicts.
- Tuning the score weights; more questions; a third marker.

### A.8 Instructor feedback

> Good job! FoodSwap's separation of hard constraints from nutritional preferences is well-motivated, and the baseline and ablation plan is clear. Pilot the Open Food Facts sample early to confirm enough eligible alternatives remain after filtering, and adjust the sampled categories if coverage is too sparse. Report results by constraint type and include uncertainty estimates for the small held-out scenario set.

| Feedback | Answer |
|---|---|
| Separation of constraints and preferences | Allergens are a filter; nutrients are part of the score; separate controls in the app |
| Enough alternatives after filtering | The question script replaces questions with fewer than five possible swaps and reports how many |
| Report by constraint type | Three kinds of question, four each; results per kind |
| Uncertainty for the small set | Likely ranges, won/lost/tied, randomization tests, per-marker results |

### A.9 Decisions to log

| ID | Decision |
|---|---|
| D-022 | Structured input (original product, Exclude, Prefer) replaces the free-text request |
| D-023 | The evaluation compares three search versions (BM25, meaning, RRF) with the same filter and the same score |
| D-024 | Fixed equal score weights; no tuning set |
| D-025 | 12 script-made questions in three kinds; 180 suggestions; two markers mark blind and alone; differences settled before the versions are revealed |
| D-026 | Allergen fixes limited to family borrowing and the truncation detector; no USDA |
| D-027 | Pinned bulk data snapshot; no live API |
