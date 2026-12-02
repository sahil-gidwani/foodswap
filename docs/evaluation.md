# Evaluation

Does FoodSwap find better substitutes than the simple ways people search today? Four methods answer the same 120 requests on the same frozen data, and every product they suggest is graded the same way. Code: `foodswap/shoppers.py` (requests), `foodswap/systems.py` (methods), `foodswap/judge.py` (Claude's grading), `foodswap/evaluate.py` (running, scoring, the lock). Every table in full: [eval/results_final.md](../eval/results_final.md).

## How it works

**1. The test.** Six pretend shoppers turn real, popular products into requests by fixed rules and a fixed random seed, so nobody picks the questions: 132 requests about 132 different products in 106 categories, 12 for practice and 120 for the final run (`eval/questions.jsonl`). Requests that nothing can meet are kept; the right answer is then to say so.

| Shopper | Asks for | Example |
|---|---|---|
| Health fan | Less sugar, salt or saturated fat, or more fiber or protein, where the product is worse than its category's middle (shoulds) | Kerrygold butter: less sodium |
| Allergy parent | No 1–2 allergens, half the time one the product contains (musts); about the same sugar (should) | String cheese: no milk |
| Clean-label shopper | None of the additives they avoid that the product contains (musts) | Sweet Baby Ray's sauce: no high fructose corn syrup |
| Plant-based eater | Vegan (must), more protein (should) | Lactaid cottage cheese: vegan |
| Label reader | Number limits from the category's spread (musts) | Linguine: sugar at most 2 g |
| Brand switcher | Nothing, or about the same sugar and saturated fat | Applegate chicken nuggets |

**2. The contestants.** Four methods each pick a top 5 for every request. The first three look only in the product's category, apply the same musts, never return the product itself and show one record per product; only the order differs.

| Method | How it orders |
|---|---|
| **Ours** | Products meeting every should first, then the score S = 0.2 R + 0.2 C + 0.6 N, then variety (MMR); see [method.md](method.md) |
| Most similar | Closest to your product (embedding similarity) |
| Best numbers | Biggest improvement on the asked-for nutrients (percentile within the category); with no nutrient asked, the most popular |
| Store search | Keyword search (BM25) for the request in words plus your product's name, with no category and no filters, like a shop's search box |

**3. The grading.** A suggested product is a **good swap** only if all three hold:

1. **A real substitute.** Claude Sonnet 5.5 reads the shopper's product, the request and the suggestion's full record (ingredients, allergens, "may contain", nutrition) without knowing which method suggested it, and answers yes, partly or no. Only yes counts.
2. **Breaks no must.** FoodSwap's own checks pass every must on the record, and Claude doesn't say it breaks one or that the record can't tell.
3. **Meets every should,** checked from the record.

A method's score is its good swaps out of 5, averaged over the 120 final requests.

## Results

Final run: 3,014 Claude answers ($11.10); practice run: 277 ($0.99).

**Score: good swaps out of 5**

| Method | Good swaps | Likely range |
|---|---|---|
| **Ours** | **3.11** | 2.76 to 3.44 |
| Most similar | 2.49 | 2.13 to 2.84 |
| Best numbers | 2.23 | 1.87 to 2.58 |
| Store search | 1.05 | 0.76 to 1.37 |

The likely range is where the score would very likely land on a different set of 120 requests.

**Scoreboard: ours against each method, request by request**

| Against | Ours better | Same | Ours worse |
|---|---|---|---|
| Most similar | 50 | 46 | 24 |
| Best numbers | 51 | 64 | 5 |
| Store search | 81 | 23 | 16 |

All three leads are real: leads this large are very unlikely to be luck ([how this is tested](#the-statistics)).

**What else stands out**

- **Store search ignores the musts:** 242 of its 600 suggestions don't pass FoodSwap's own must checks, and Claude, reading the records, says 114 break one. The other three methods pass every check by design; Claude flags 3 of ours, 4 of most similar's and 3 of best numbers'.
- **The 3 of ours Claude flags** are stricter readings than our rules: two vegan products whose labels say "may contain milk" (cross-contact doesn't make a product non-vegan) and a chip with sugar in its ingredients but 0.0 g on its label (the number decides).
- **The blend beats both single-signal extremes.** Most similar (similarity only) finds the most real substitutes (4.12 of 5 against our 3.49) but meets the shoulds least often (3.08 against our 4.53). Best numbers (nutrition only) meets more shoulds (3.87) but finds the fewest real substitutes (2.82). Ours is strong on both, so it has the most good swaps.
- **By shopper:** ours leads most for the allergy parent (3.70 against 1.85 for most similar). Most similar edges ahead for the clean-label shopper (3.75 against 3.35) and the label reader (3.75 against 3.40): both set only musts, so the closest product that passes is all they need.
- **Whole lists:** asked which top 5 they would rather get, Claude playing the shopper preferred ours to each method, but only narrowly to most similar (51 wins, 25 ties, 44 losses).

## Trusting the grading

- **Why an AI grader.** No labeled data exists for food substitutes under dietary needs; the nearest, Amazon's Shopping Queries Dataset (ESCI), covers general shopping. Each judgment means reading two full records (ingredients, allergens, "may contain", nutrition), which is too slow by hand at this scale. LLM graders are an accepted stand-in for human judges (Thomas et al., SIGIR 2024), and the trick items check this one.
- **Trick items** with known answers are mixed in without Claude knowing: another record of the shopper's own product (a real substitute), a product from an unrelated aisle (not one) and a product that breaks the first must. Claude was right on 221 of 223 (48 of 48, 119 of 120, 54 of 55). They are reported, never used to stop a run.
- **The lock.** `python -m foodswap.evaluate lock` records checksums of the data copy, the requests, the grading instructions and model, and the code of the methods, the checks and the scoring (`eval/lock.json`). `run final` and `mark final` refuse to start if any of them changed.
- **Saved answers.** Every Claude answer is saved per product in `eval/answers/`, so scoring again is free and nothing is asked twice.

## Caveats

- No ground-truth labels exist for this task, and one run of four methods on 120 requests already took 3,014 judgments. Tuning the ranking weights would multiply that for every setting tried, and tuning against the same AI grader used for testing would be circular. So the grading budget went to one blind, locked evaluation, and the weights are a reasoned default rather than tuned ([method.md](method.md)).
- The must checks were tightened after an earlier run on these same requests found gaps: flour whose grain isn't named passing "no gluten", other names for high fructose corn syrup, palm oil and artificial flavors, and records that declare milk passing "vegan" ([data.md](data.md), [method.md](method.md)). This run shows those gaps are closed, not that no similar ones remain.
- Claude is the only grader, and its marks can be wrong; the trick items measure how often on known answers.
- The requests come from popular products with complete records, so rarer products with patchy records are under-represented.

## The statistics

The exact methods behind "likely range" and "real", with every number in [eval/results_final.md](../eval/results_final.md):

- **Likely range:** a 95% bootstrap interval. The 120 requests are re-drawn with replacement 10,000 times, and the middle 95% of the resulting averages is kept.
- **A real lead:** for each request, ours minus theirs in good swaps. A lead counts as real only if the 95% bootstrap interval of the mean difference leaves out zero and a paired sign-flip test, corrected with Holm's method for the three comparisons, gives p below 0.05. Mean differences: +0.62 (+0.28 to +0.96) against most similar, +0.88 (+0.63 to +1.14) against best numbers and +2.06 (+1.62 to +2.49) against store search; corrected p = 0.001, below 0.001 and below 0.001.
- **Whole lists (head-to-head):** Claude, playing the shopper, picks between our top 5 and the other method's, asked twice with the two lists in swapped order. The same pick both times is a win or a loss; anything else, or two identical lists, is a tie.
- **In the presentation:** the most common equivalents, from the same per-request results ([eval/results_final.csv](../eval/results_final.csv)): each method's share of good swaps with a 95% t confidence interval (ours 62%, 55 to 69), and a paired t-test for each comparison. Ours is ahead of most similar by 12.3 points (95% CI +5.5 to +19.2), best numbers by 17.7 (+12.6 to +22.8) and store search by 41.2 (+32.3 to +50.0), each p < 0.001 and below 0.01 after a Bonferroni correction for three comparisons. By kind of need (20 requests each, against the best other method for that kind): allergens +37 points (p < 0.001) and nutrition preferences +10 (p = 0.014; 0.085 after a Bonferroni correction for six kinds); the other four are not significant.

## Run it

```
python -m foodswap.evaluate run practice      # the four methods on the 12 practice questions
python -m foodswap.evaluate mark practice     # Claude marks them; shows the cost and asks first
python -m foodswap.evaluate score practice    # eval/results_practice.md
python -m foodswap.evaluate lock              # freeze everything before the final run
python -m foodswap.evaluate run final         # then mark final and score final
```

The API key goes in `.env` as `ANTHROPIC_API_KEY=...` (git ignores it). Tests: `python -m pytest tests/test_evaluate.py tests/test_judge.py tests/test_systems.py tests/test_shoppers.py`.
