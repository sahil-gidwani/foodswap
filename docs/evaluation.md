# Evaluation

Does FoodSwap find better substitutes than the simple ways people search today? Four methods answer the same 120 requests on the same frozen data, every product is marked the same way, and everything is fixed before the final run. Code: `foodswap/shoppers.py` (questions), `foodswap/systems.py` (methods), `foodswap/judge.py` (Claude's marking), `foodswap/evaluate.py` (running, scoring, the lock). Full results: [eval/results_final.md](../eval/results_final.md).

## Questions

Six pretend shoppers turn real products into requests by fixed rules and a fixed seed, so nobody picks the questions. 132 questions, each about a different popular product, across 106 categories: 12 practice, 120 final (`eval/questions.jsonl`).

| Shopper | Requests | Example |
|---|---|---|
| Health fan | Less sugar, salt or saturated fat, or more fiber or protein, where the product is worse than its category's middle (shoulds) | Kerrygold butter: less sodium |
| Allergy parent | No 1–2 allergens, half the time one the product contains (musts); about the same sugar (should) | String cheese: no milk |
| Clean-label shopper | None of the additives they avoid that the product contains (musts) | Sweet Baby Ray's sauce: no high fructose corn syrup |
| Plant-based eater | Vegan (must), more protein (should) | Lactaid cottage cheese: vegan |
| Label reader | Number targets from the category's spread (musts) | Linguine: sugar at most 2 g |
| Brand switcher | Nothing, or about the same sugar and saturated fat | Applegate chicken nuggets |

Impossible requests are kept: when nothing qualifies, the right answer is to say so.

## Methods

Each answers every question with a top 5. The first three look in the product's category, apply the same musts, never return the product itself and keep one record per product; only the order differs.

| Method | Order |
|---|---|
| **Ours** | Products meeting every should first; within that S = 0.2 R + 0.2 C + 0.6 N; then MMR ([method.md](method.md)) |
| Most similar | Cosine similarity of the embeddings to your product |
| Best numbers | Improvement on the requested nutrients (percentile within the category); with no nutrient, the most popular |
| Store search | BM25 on the request written as words plus the product's name; no category, no checks |

## Marking

- **The numbers are checked by the computer**: number musts and every should, from the records.
- **Claude Sonnet 5.5 reads every product** in any method's top 5, with the request, the shopper's product and the product's full record (all ingredients, allergens, "may contain", nutrition), without knowing which method found it. It answers: a real swap? (2 yes, 1 partly, 0 no), and does the record break a must? (yes with a quote, no, can't tell, n/a).
- **Trick items with known answers** are mixed in: another record of the shopper's own product (a real swap), a product from an unrelated aisle (not a swap), and a product that breaks the first must (breaks a must). They are reported, never used to stop a run.
- **Head-to-head**: Claude, playing the shopper, picks between our list and each other method's, asked twice with the lists swapped. The same pick both times is a win or a loss; anything else, or two identical lists, is a tie.

A **good swap** is a product Claude marks as a real swap (2), whose record breaks no must by Claude's reading or by the numbers, and that meets every should. Each method's score on a question is good swaps out of 5, averaged over the 120 final questions with a 95% bootstrap interval. Ours is compared with each method question by question; a difference counts as real only if its interval leaves out zero and its Holm-corrected sign-flip p-value is below 0.05.

**The lock.** `python -m foodswap.evaluate lock` records checksums of the data copy, the questions, the marking instructions and model, and the code of the methods, the checks and the scoring (`eval/lock.json`). `run final` and `mark final` refuse to start if any of them changed. Every answer is saved per product in `eval/answers/`, so scoring again is free and an answered request is never asked again.

## Results

Final run: 3,014 answers (2,304 product marks, 710 head-to-heads), $11.10; practice: 277 answers, $0.99.

**Good swaps out of 5**

| Method | Good swaps | 95% interval | Real swaps | Meets the shoulds | Breaks a must (numbers / Claude) |
|---|---|---|---|---|---|
| **Ours** | **3.11** | 2.76 to 3.44 | 3.49 | 4.53 | 0 / 3 |
| Most similar | 2.49 | 2.13 to 2.84 | 4.12 | 3.08 | 0 / 4 |
| Best numbers | 2.23 | 1.87 to 2.58 | 2.82 | 3.87 | 0 / 3 |
| Store search | 1.05 | 0.76 to 1.37 | 3.10 | 3.13 | 242 / 114 |

**Ours against each method**, question by question: all three differences are real.

| Against | Difference | 95% interval | Ours better / same / worse | Corrected p |
|---|---|---|---|---|
| Most similar | +0.62 | +0.28 to +0.96 | 50 / 46 / 24 | 0.001 |
| Best numbers | +0.88 | +0.63 to +1.14 | 51 / 64 / 5 | < 0.001 |
| Store search | +2.06 | +1.62 to +2.49 | 81 / 23 / 16 | < 0.001 |

**Which list would the shopper rather get?**

| Against | Ours wins | Ties | Ours loses |
|---|---|---|---|
| Most similar | 51 | 25 | 44 |
| Best numbers | 58 | 27 | 35 |
| Store search | 92 | 7 | 21 |

**By shopper** (good swaps out of 5):

| Shopper | Ours | Most similar | Best numbers | Store search |
|---|---|---|---|---|
| Health fan | 2.50 | 1.80 | 2.00 | 1.50 |
| Allergy parent | 3.70 | 1.85 | 1.35 | 0.90 |
| Clean-label shopper | 3.35 | 3.75 | 2.80 | 0.35 |
| Plant-based eater | 2.10 | 0.80 | 1.95 | 0.05 |
| Label reader | 3.40 | 3.75 | 2.95 | 1.10 |
| Brand switcher | 3.60 | 3.00 | 2.30 | 2.40 |

**Trick items**: Claude was right on 221 of 223 (48 of 48 own-product records, 119 of 120 unrelated products, 54 of 55 must-breakers).

## Reading the results

- Ours beats every other method on good swaps. Most similar finds more real swaps, since closeness is all it looks at, but it meets the shoulds far less often; Best numbers meets shoulds but often isn't the same kind of food; Store search ignores the musts (242 of its 600 results break one by the numbers).
- As a whole list, the shopper prefers ours to Most similar only narrowly (51 wins to 44 losses).
- Most similar does better for the clean-label shopper and the label reader. Both set only musts, so the closest product that passes is all they need.
- The 3 products in our lists that Claude says break a must are stricter readings than our rules: two vegan products whose labels say "may contain milk" (cross-contact doesn't make a product non-vegan) and a chip with sugar in its ingredients but 0.0 g on its label (the number decides).

## Caveats

- The must checks were tightened after an earlier run on these same questions found gaps: flour whose grain isn't named passing "no gluten", other names for high fructose corn syrup, palm oil and artificial flavors, and records that declare milk passing "vegan" ([data.md](data.md), [method.md](method.md)). This run shows those gaps are closed, not that no similar ones remain.
- Claude is the only reader of the records, and its marks can be wrong; the trick items measure how often on known answers.
- The questions come from popular products with complete records, so rarer products with patchy records are under-represented.

## Run it

```
python -m foodswap.evaluate run practice      # the four methods on the 12 practice questions
python -m foodswap.evaluate mark practice     # Claude marks them; shows the cost and asks first
python -m foodswap.evaluate score practice    # eval/results_practice.md
python -m foodswap.evaluate lock              # freeze everything before the final run
python -m foodswap.evaluate run final         # then mark final and score final
```

The API key goes in `.env` as `ANTHROPIC_API_KEY=...` (git ignores it). Tests: `python -m pytest tests/test_evaluate.py tests/test_judge.py tests/test_systems.py tests/test_shoppers.py`.
