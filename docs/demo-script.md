# FoodSwap demo script (T11)

About 5 minutes. One person drives the app, one person talks. Rehearse 3 times, and record one full run as the backup video.

## Before the demo

- `streamlit run app.py` and load each scenario below once, so OFF's responses are cached in memory for 1 hour.
- Keep a terminal open in the repo with the venv active, for the offline fallback at the end of this page.
- Have `eval/results/heldout.md` (or the slide with its table) ready for the results part.

## 1. The problem (30 s)

"Labels are hard to compare. You want something like the cereal you buy, but with less sugar and nothing your kid is allergic to. Search engines match words, not requirements. FoodSwap takes a product and a plain-English request, returns only products whose records pass every hard requirement, and ranks them by how similar they are and how much they improve."

## 2. Main flow (2 min)

1. **Pick a product:** type `Honey Nut Cheerios` and choose the General Mills record.
2. **Say what you want:** `less sugar, no peanuts`.
3. **Compare substitutes.** Point out:
   - the line "*N of M fetched … pass every requirement*" (live check on 2026-11-30: 76 of 95);
   - the top pick's nutrient tiles: differences are in grams per 100 g, never percentages;
   - **Why this rank:** the explanation is built only from the two records;
   - **Left out:** products are grouped by reason. *Unknown* means the record can't be checked, so the product is left out instead of guessed.
   - the disclaimer at the bottom.

## 3. Why the filter matters (1 min)

1. New product: `Cheerios` (barcode `0016000275263`). Request: `without high fructose corn syrup, less saturated fat`.
2. Turn on **Compare with keyword search (B1)**.
3. "Keyword search matches the words of the request: a ketchup, syrups and a fructose sweetener. FoodSwap stays in the cereal category and checks the ingredient list: Honey Nut Cheerios, Chex, Cinnamon Toast Crunch."

## 4. It asks instead of guessing (30 s)

Request: `something healthier and vegan`. The app shows a clarification note, because "healthier" and "vegan" aren't things it can check against the record.

## 5. Results (1 min, from the slide)

- Automatic checks: B2 and P2 return 0 violations and 0 unknowns in the top 5 on dev and held-out. B1 and B3 (OFF's own filters) do not.
- Graded held-out: P@5 and nDCG@5 with 95% bootstrap intervals; the primary result is P2 − B2 and whether its interval excludes 0. **Say exactly what `eval/results/heldout.md` says; don't round it into a claim.**
- One honest failure: D06, Frappuccino with "no milk". Every result passes the filter, but they are sodas and water, not coffee drinks.

## If OFF is down: offline fallback

The app itself needs the live service. Run a scenario from its saved snapshot in the terminal:

```
.\.venv\Scripts\python.exe -c "from foodswap.pipeline import Engine, SYSTEMS; e = Engine(source='eval/snapshots/dev/C05.json'); [print(s, list(e.recommend('0016000275263', 'without high fructose corn syrup, less saturated fat', SYSTEMS[s], k=5).results.name)) for s in ('B1', 'P2')]"
```

Expected output: B1 lists the condiments and P2 lists the cereals (checked on 2026-11-30). If time allows, play the recorded backup video instead.

## Rehearsal log

| # | Date | Time taken | What went wrong |
|---|---|---|---|
| 1 | | | |
| 2 | | | |
| 3 | | | |
| Backup video recorded | | | |
