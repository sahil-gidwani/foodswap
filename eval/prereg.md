# Pre-registration (frozen with the eval-v1 tag)

Fill in the two blanks, commit, then `git tag eval-v1`. Nothing below changes after the tag.

## Frozen before held out results exist

- **γ:** 0.75 (from `python -m foodswap.evaluate tune --split dev --grader mrunalini`; ties go to 0.5). Dev nDCG@5 of P2: 0.662 at γ = 0.25, 0.662 at 0.5, 0.697 at 0.75. Set as the default in `SystemConfig.gamma`.
- **Dev grades:** one grader, 140 items (`eval/grades/dev/mrunalini.csv`). The grades were drafted by Claude (an AI assistant) from the records shown on the sheet, judging product kind only as the rubric says, then reviewed and corrected by Mrunalini (5 changes). They are not independent human grades. Held-out grading does not use this process: two human graders grade alone.
- **Code:** the commit tagged `eval-v1`. The parser, constraints, ranking and explanations do not change after it.
- **Scenarios:** `eval/scenarios/heldout.jsonl`, 12 scenarios (3 per category), committed with the tag.
- **Systems graded:** B1, B2, B3, P2. Automatic only: NEG, U1. P1 not run (identical to B2, D-023).

## Primary comparison

**P2 − B2, nDCG@5, paired over held out scenarios.** 95% bootstrap interval with 10,000 resamples. An improvement is claimed only if the interval excludes 0.

## Secondary (reported, no claims)

- P@5 and nDCG@5 for every graded system, with 95% bootstrap intervals.
- The same by constraint type (allergen, ingredient, limit, goal), with n shown; intervals only where n ≥ 4.
- Violations and unknowns in the top 5, scenarios with ≥5 eligible, distinct brands, cold latency.
- NEG: share of the pool declaring an excluded item, and top 5 overlap with P2. U1: unknowns reaching the top 5.

## Grading

- Two graders who did not write the ranking or the parser. Each grades `eval/sheets/heldout/sheet.csv` alone, without opening `key.csv`.
- Rubric: substitutability 0/1/2; exclusion status satisfied / violated / cannot tell (n/a when the request excludes nothing). Strict gain counts only items whose exclusion is satisfied.
- Linearly weighted kappa on substitutability is computed before adjudication. Disagreements are then adjudicated into `eval/grades/heldout/adjudicated.csv`.
