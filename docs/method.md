# Method

How FoodSwap answers a request: the rows, what each one checks, the steps from your product to explained results, search, and the explanation lines. The data and the allergen check are in [data.md](data.md); how well it works is in [evaluation.md](evaluation.md).

Code: `foodswap/schema.py` (types), `constraints.py` (row checks), `recommend.py` (the pipeline), `search.py`, `rank.py` and `explain.py`.

Example used throughout: Cheerios (`0016000170032`, 5.1 g sugar and 13 g protein per 100 g), with no peanuts as a must and less sugar and more protein as shoulds.

## A request

A request is your product plus rows (`schema.Requirement`). Each row says what, how, and whether it is a must or a should.

| Kind | What can be picked | Ways of asking (`how`) |
|---|---|---|
| `allergen` | The 11 of the allergen check | `absent` |
| `ingredient` | The 2,000 most common ingredient tags, each in at least 5 products, named from the ingredient and additive taxonomies (`constraints.ingredient_vocabulary()`) | `absent`, `present` |
| `diet` | `vegan`, `vegetarian` | `yes` |
| `nutrient` | The 12 nutrients at least half the products report (`constraints.NUTRIENT_NAMES`) | `less`, `same` or `more` than your product, optionally `by`, such as 0.25 for at least 25%; `at_most`, `about` or `at_least` an `amount` per 100 g or 100 ml, in grams (kcal for energy) |

- **Must** (`must=True`): every result meets it. **Should** (`must=False`): removes nothing; results that meet more shoulds come first.
- There is no free-text box: everything that can be asked is something the data can check.
- `recommend.merge()` drops repeated rows; a row asked both as a must and as a should stays a must.
- On the command line a row is `kind:target:how[:amount]`: `python -m foodswap.recommend 0016000170032 --must allergen:peanuts:absent --should nutrient:sugars:less --should nutrient:proteins:more` (also `--category`, `-k`).

## What each row checks

Each product gets PASS, FAIL or UNKNOWN for each row (`constraints.verdicts_for()`). UNKNOWN never counts as meeting a row, must or should.

| Row | PASS | FAIL | UNKNOWN |
|---|---|---|---|
| Allergen | The allergen check's PASS ([data.md](data.md#the-allergen-check)) | Its FAIL | Its UNKNOWN |
| Ingredient, not in it | Not found, and the list is usable | Found | Not found, list not usable |
| Ingredient, in it | Found | Not found, and the list is usable | Not found, list not usable |
| Diet | Open Food Facts' ingredient analysis says vegan (vegetarian), and no animal allergen is declared | The analysis says non-vegan (non-vegetarian) | The analysis is unclear, or an animal allergen is declared |
| Nutrient | The value compares as asked (next section) | It doesn't | The product doesn't report it |

A list is usable when the allergen check could PASS on it (`ingredients_check` is `ok`).

**Ingredients** are found by tag or in the text (`ingredient_verdicts()`). Tags include every parent group, so "palm oil and fat" finds every palm oil filed under it. The text is searched, as whole words and with free-from claims removed, for the tag's name, its shown name, other names labels use (`ALSO_CALLED`) and US spellings: "flavouring" is also "flavoring", "colour" also "color" (`ingredient_words()`, `text_hits()`).

| Ingredient | Also called |
|---|---|
| High fructose corn syrup | glucose-fructose (Canada's name), high fructose corn (when a typo splits off "syrup"), HFCS |
| Palm oil and fat | palm oil, palm fat, palm fruit oil, palm kernel (its own taxonomy branch), palm olein, palmolein, palm stearin, palm shortening |
| Artificial flavouring | artificial flavor, artificially flavored, artificial and natural flavor, natural and artificial flavor (also with "&") |

Among products with a usable list, these names and the US spellings make "not in it" fail 657 more products for high fructose corn syrup, 6,341 for palm oil and fat and 1,335 for artificial flavouring. Lookalikes don't match: "glucose, fructose", "palm sugar", "hearts of palm".

**Diets** (`diet_verdicts()`). Open Food Facts' analysis reads only the ingredients. A record whose allergen list declares milk, eggs, fish, crustaceans or molluscs is UNKNOWN for vegan, whatever the analysis says (95 products the analysis calls vegan); fish, crustaceans or molluscs do the same for vegetarian (10). A "may contain" entry doesn't count: cross-contact doesn't make a product non-vegan.

## Less, about the same, more

**About the same** means within a band (`constraints.margin()`): the larger of 10% of the base value and what label rounding hides. The rounding margin is 5 kcal for calories, 5 mg for sodium and calcium, 2 mg for cholesterol, 0.5 mg for iron and 0.5 g for everything else. US labels print under 0.5 g of sugar per serving as 0 g, so 0.0 g and 0.3 g can be the same on the package.

The base is your product's value for `less`, `same` and `more`, and the amount for `about`, `at_most` and `at_least` (`constraints.meets()`):

| Way of asking | Value v meets base b when |
|---|---|
| `less` | v < b − band; with `by`, also v ≤ b × (1 − by) |
| `more` | v > b + band; with `by`, also v ≥ b × (1 + by) |
| `same`, `about` | v is within the band around b |
| `at_most`, `at_least` | v ≤ b, v ≥ b |

So less and more mean *clearly* less or more. For Cheerios' 5.13 g of sugar the band is 0.51 g: 4.8 g is about the same; 3.3 g is less (35% less) and also meets "at least 25% less"; 4.4 g is less, but only by 14%, so it misses "at least 25% less".

## Honesty rules

`Recommender.prepare()` checks every row that compares with your product before anything is ranked. Each change becomes a note in the results (`attrs["notes"]`); nothing changes silently.

| Situation | What happens | Note, for example |
|---|---|---|
| Nothing in the category is clearly less (or more) than your product, and some products report the nutrient | The row asks for about the same instead; "at least 25%" first falls back to "clearly" | Nothing in Extruded cereals has clearly less trans fat than Cheerios (0.0 g), so “less trans fat than yours” now asks for about the same instead. |
| Your product doesn't report the nutrient | The row is set aside | Diet Coke doesn't report sugar, so “less sugar than yours” can't be checked and was left out. Use an amount instead (at most, about or at least). |
| No product meets every must | The note names the must that rules out the most (FAIL plus UNKNOWN) | No product in Extruded cereals meets every must. “protein ≥ 40 g” rules out the most: 457 don't meet it and 13 can't be checked. Make it a should to see the closest products. |

Each comparing row also says where your product stands (`attrs["stands"]`): "21 of the 456 products in Extruded cereals that report sugar have clearly less sugar than Cheerios (5.1 g)". The results also count the products that meet every must (`attrs["eligible"]`) and those that also meet every should (`attrs["everything"]`), so the app can say when nothing meets every should. These rules matter because zeros are common: 20% of the products that report sugar report 0 g (24% of drinks), and 38% of those that report saturated fat report 0 g.

## The pipeline

`Recommender.recommend(code, rows, k=5, category=None)`: `prepare()` does steps 1 to 5 and `ranked()` steps 6 to 9.

1. **Where to look.** Your product's comparison category ([data.md](data.md#comparison-categories)), or one of its broader categories: its other category tags that hold more products, smallest first (`category_choices()`). A product is in a category when it carries the tag. Cheerios: Extruded cereals (479 products), then Breakfast cereals (3,403), Breakfasts (9,222) and so on.
2. **Leave out your own product** (`same_as()`): its family, and records in the category the same-product rule matches ([data.md](data.md#product-families-and-the-same-product-rule)). Only records whose name matches yours in the name search, or whose eight headline numbers equal yours, are compared. Cheerios: 9 records are left out and 470 products remain.
3. **Honesty rules**, as above.
4. **Checks** (`constraints.check()`): a verdict for every product and row. Eligible means PASS on every must; `missed` counts the shoulds that aren't PASS. Cheerios: 321 meet the must, 137 can't be verified and 12 contain peanuts.
5. **Relevance search.** The query is the category's English name plus your product's generic name: "Extruded cereals Toasted Whole Grain Oat Cereal". Keyword and meaning search are fused by RRF among the eligible products (`Request.fuse()`).
6. **Candidates** (`rank.candidate_set()`): the 200 eligible products with the highest R (R > 0 only) plus the 200 with the highest C (`rank.DEPTH`). Every candidate is then either a good match for the category or close to your product, so nothing wins on nutrients alone. Cheerios: 260 of the 321, 140 of them on both lists.
7. **Score and order** (`rank.score()`): fewest shoulds missed first, then highest S, then more scans, then barcode.
8. **One record per product.** `rank.collapse_families()` keeps the best member of each family (Cheerios: 260 to 248). `Recommender.collapse_duplicates()` keeps the first record of each product among the top 50, by the same-product rule (6 more: two Multi Grain Cheerios and four Quaker Life cereals).
9. **Variety** (`rank.mmr()`): the k results, picked from the top 50.
10. **Explain** each result (`explain.explain()`), and give up to 5 examples per reason of products a must left out, from the 50 most relevant in the category (`Recommender.why_not()`).

### The score

S = 0.2 R + 0.2 C + 0.6 N (`rank.Weights`, which must be non-negative and add up to 1). Each part runs from 0 to 1.

| Part | Question | Computed as |
|---|---|---|
| R, relevance | Is it the same kind of thing? | The fused search score from step 5, min-max scaled over the candidates |
| C, similarity | How close is it to your product? | The cosine of the two products' embeddings, min-max scaled over the candidates |
| N, nutrient gain | Is it better on what you asked? | For each `less` or `more` row, Δ = d × (P(product) − P(yours)), with d = −1 for less and +1 for more, and P the percentile among the category's products on the same basis (ties count half, `rank.percentiles()`). A product that doesn't report the nutrient gets Δ = −1. N = (mean Δ + 1) / 2. |

- Percentiles, not grams, because 5 g of sugar means something different in soda and in granola.
- With no `less` or `more` row, N is 0 for every product: there is no hidden idea of "healthier". Amount and "about the same" rows only filter (as musts) or group (as shoulds).
- `rank.nutrient_deltas()` on its own compares a missing value of yours with the category median; in the pipeline, step 3 has already set such rows aside.

Cheerios' first result, cereal toasted oat (Whole Grain): sugar 5.1 g → 3.3 g moves from the 7th to the 4th percentile (Δ = +0.027); protein 13 g → 10 g moves from the 96th to the 88th (Δ = −0.074); N = (−0.024 + 1) / 2 = 0.488. Cheerios is already low in sugar and high in protein for its category, so N stays near 0.5 here.

**Where the weights came from.** No labeled data exists for this task, so the weights are a reasoned default rather than tuned ([evaluation.md](evaluation.md#caveats)). The category, the musts and the shortlist already make every candidate the right kind of food and close to your product, so most of the score (γ = 0.6) goes to the improvement you asked for. The other 0.4 keeps fit to your product (R and C, equally) so nothing wins on nutrition alone. MMR's λ = 0.5 weighs score and variety equally. An early check on 12 practice requests of an earlier evaluation (Nov 30, 2026) picked these settings, but 12 requests are too few to count as tuning. The weights were frozen before the final run, and the evaluation compares the blend with the two single-signal extremes, most similar and best numbers.

### Shoulds first

Shoulds never decide which products become candidates; they only order them. A product that misses fewer shoulds always ranks above one that misses more, whatever their S.

Cheerios: of the 321 products that meet the must, none has both clearly less sugar and clearly more protein, 8 have only less sugar, 5 only more protein and 308 neither. Five extruded cereals have both, but none passes the must: four can't be verified and Magic Spoon "Peanut Butter" contains peanuts. So every result misses one should.

### Variety (MMR)

Maximal Marginal Relevance (`rank.mmr()`; Carbonell and Goldstein, 1998) picks results one at a time from the top 50 (`MMR_POOL`), starting with the first. Each next pick is the product with the highest

λ × S − (1 − λ) × (cosine to the closest result already picked) − 10 × (shoulds it misses), with λ = 0.5 (`MMR_LAMBDA`).

λ = 1 would keep the S order. The −10 per missed should outweighs any trade between S and cosine (both lie between −1 and 1), so the should groups stay in order. `redundancy` is each result's cosine to the closest earlier pick.

Cheerios: by S, Millville Crispy Oats (S 0.499) would be third, but its cosine to result 1 is 0.929, giving 0.5 × 0.499 − 0.5 × 0.929 = −0.215, against −0.198 for Three Wishes cocoa grain free cereal (S 0.408, cosine 0.804). Three Wishes goes third and Crispy Oats ends sixth. The top 5 (per 100 g):

| # | Product | Sugar | Protein | Misses | R | C | N | S |
|---|---|---|---|---|---|---|---|---|
| 1 | cereal toasted oat (Whole Grain) | 3.3 g | 10 g | more protein | 1.000 | 0.649 | 0.488 | 0.623 |
| 2 | Toasted Whole Grain Oat Cereal (Cheerios) | 2.0 g | 5.0 g | more protein | 0.859 | 0.956 | 0.334 | 0.563 |
| 3 | cocoa grain free cereal (Three Wishes) | 8.6 g | 23 g | less sugar | 0.395 | 0.183 | 0.488 | 0.408 |
| 4 | Purely O's Cereal (Cascadian Farm) | 2.6 g | 11 g | more protein | 0.436 | 0.413 | 0.492 | 0.465 |
| 5 | Toasted rice cereal, original (Kellogg's) | 11 g | 19 g | less sugar | 0.484 | 0.551 | 0.452 | 0.478 |

Result 2 is Cheerios itself (see Known limitations).

## Search

`foodswap/search.py`, class `Search`.

**Keyword search (BM25).** The `bm25s` library, Lucene's BM25 with k1 = 1.2 and b = 0.75. Text is lower-cased, English stop words are removed (among them "no" and "with"), and words are stemmed with the Snowball English stemmer. Each field has its own index, and the field scores are added with weights (`FIELD_WEIGHTS`):

| Field | Text | Weight |
|---|---|---|
| name | Name, generic name, brand | 1.0 |
| categories | English names of all the product's categories | 0.5 |
| ingredients | Ingredient list, HTML markup removed | 0.3 |

**Meaning search (embeddings).** The model is BAAI/bge-small-en-v1.5, pinned at revision `5c38ec7c…` and shipped in the frozen copy: 33 million parameters, 384 numbers per text, MIT licence. Each product is embedded once from "name. brand. category. Ingredients: the first 40 words of the list" (`dense_texts()`), such as "Cheerios. General Mills. Extruded cereals. Ingredients: Whole Grain Oats, Corn Starch, …". These average 60 tokens and the longest has 392, under the model's limit of 512, so nothing is cut. The vectors are normalized and stored as float16. A query gets the prefix the model expects, "Represent this sentence for searching relevant passages: "; products don't. The score is the dot product, which here is the cosine, computed exactly over every allowed product.

**Fusion (RRF, `rrf()`).** Each method contributes its top 1,000 allowed products (`FUSION_DEPTH`), and a product earns 1 / (60 + rank) from each list it is in. The keyword list holds only products with a positive score. Ranks are used because BM25 and cosine scores are on different scales; k = 60 is the value from Cormack, Clarke and Büttcher (2009). Both methods rank only the allowed products, so a short list means few products qualify, not that the top was cut before filtering.

| Where search is used | Text searched | How | Code |
|---|---|---|---|
| Finding your product | What you type | BM25 on the name field only; up to 20 matches, ties to the more-scanned product, then barcode. A barcode is looked up directly. | `Recommender.find()`, `Search.name_scores()` |
| Relevance R | The category's name plus your product's generic name | BM25 on all fields and embeddings, fused by RRF, among the products that meet every must | `Recommender.prepare()`, `Request.fuse()` |
| Store-search baseline in the evaluation | Your rows as words plus your product's name: "no peanuts, less sugar, more protein Cheerios" | BM25 on all fields, no category and no filters, like a shop's website. Your product's records are left out; the results are checked against the musts only to mark the ones that break them. | `Recommender.keyword_baseline()`, `systems.store_search()` |
| Command line | Anything | Both methods, fused by RRF; `--exclude` keeps only products that PASS each allergen, `--category` keeps one category | `python -m foodswap.search query "…" [--exclude peanuts] [--category TAG] [-k N]` |

Two smaller uses: the name search picks the records compared with your product in step 2, and relevance over the whole category picks the examples of left-out products.

**Why a must is never a search word.** Keyword search drops "no", so "no peanuts" searches for peanuts. The embedding model doesn't understand "no" either: the query "cereal no peanuts" is closer to the text "cereal with peanuts" (cosine 0.839) than to "cereal" (0.805). For Cheerios, the store-search baseline's top 5 includes a chocolate peanut butter bar, and 2 of the 5 can't be verified as peanut-free. So musts are filters (`constraints.check()`), applied before anything is ranked.

## Explanation lines

Every line is a fixed template filled from two records, the result's and yours (`explain.explain()`); nothing is generated. The lines come in a fixed order: musts, shoulds, then notes. Each line is a status and a text:

| Icon | Status | Means | Example |
|---|---|---|---|
| ✓ | `pass` | A row the product meets | No peanut declared (allergen tags and ingredient list checked) |
| ▲ | `better` | A `less` or `more` row it meets | Sugars: 3.3 g vs 5.1 g per 100 g (35% less than Cheerios) |
| ▼ | `worse` | A nutrient row it misses, or a value it doesn't report | Protein: 10 g vs 13 g per 100 g, not higher than Cheerios |
| ✗ | `fail` | An allergen, ingredient or diet should it misses; in the left-out list, any must it fails | Contains peanuts (allergen list, ingredient, ingredient text) |
| ? | `unknown` | A row that can't be checked, in the same places | Can't verify peanuts (no English ingredient list) |
| ℹ | `note` | A fact worth knowing | See below |

The allergen line names only the sources the record has: "traces" appears only when it has a "may contain" list. Ingredient and diet lines read "No palm oil and fat in the ingredient list" and "Vegan, according to Open Food Facts' ingredient analysis". A missed nutrient line says how it misses: "not lower than", "about the same as", "(14% less than Cheerios; you asked for at least 25%)", "above your limit of 8 g".

The notes:

- **Similarity:** "Very similar" when the result is closer to your product than at least 90% of the category's other products, "Similar" from 70%, otherwise "Loosely similar"; then how many ingredient tags the two share, parent groups such as "cereal" included: "Very similar to Cheerios: closer to it than 90% of Extruded cereals · shares 32 ingredients with Cheerios".
- **An unasked nutrient that got worse:** sugar, saturated fat or sodium at least 25 percentile points higher than yours within the category (`explain.WATCH`, `WORSE_BY`): "Note: sodium 603 mg vs 487 mg per 100 g, higher than Cheerios".
- **Pack sizes:** "Also sold in 4 other sizes", counting the other members of its family among the candidates.
- **Scores:** "Nutri-Score C · NOVA group 4, as computed by Open Food Facts".

Number rules (`constraints.shown()`, `explain.change()`, `explain.comparison()`): one decimal below 10, whole numbers from 10; sodium, cholesterol, calcium and iron in mg; energy in whole kcal. A percentage is of your product's value, rounded ("under 1%" below 1), and never of zero. Both bases are shown when one product is per 100 g and the other per 100 ml. A difference inside the band is called "about the same", never "less".

No health claims: the lines say what the records say. "No peanut declared" means the record declares none; nothing is called "safe" or "healthier", and Nutri-Score and NOVA appear only as Open Food Facts' own scores.

Two tests in `tests/test_explain.py` keep the lines honest:

- **Faithfulness:** 1,000 random pairs of records (sugar, protein, sodium, saturated fat, fiber and calories; per 100 g or 100 ml; some values missing, some zero) with random `less`, `same` or `more` rows, with or without "at least 25%". Each nutrient line is read back: every number must be the record's value under the rules above, on the right basis; every percentage must match the two values; ▲ or ✓ must appear exactly when the row check passes; "about the same" must be within the band; and a ▲ line never shows two equal numbers.
- **Banned wording:** no string in `explain.py`, `recommend.py`, `constraints.py` or the app, docstrings aside, may contain "safe", "healthy", "healthier" or "recommended".

No test can catch a wrong record: result 2's "61% less than Cheerios" is faithful to its record.

## Known limitations

| Limitation | Example |
|---|---|
| Candidates are chosen by R and C only, so products that meet every should can be missing from them | Cheerios in Breakfast cereals: 63 products meet the must and both shoulds, but only 1 of them is among the 364 candidates, so only the first result meets everything |
| Your product under another name is offered as a substitute | "Toasted Whole Grain Oat Cereal" by Cheerios (`0016000435094`) is Cheerios entered with per-serving numbers; it is result 2, with "61% less sugar" |
| Musts are only as good as the records | `0842586108677`, named "Jif", lists no peanuts and passes "no peanuts" ([data.md](data.md#known-limitations)) |
| The weights and λ are a reasoned default, not tuned | No labeled data exists to tune them on; the early check used only 12 practice requests |
| R depends on the generic name | Without one, the relevance query is only the category's name |
| Ingredient rows know only the tag, its names and `ALSO_CALLED` | Other names on labels are missed |
| Diet rows rely on Open Food Facts' analysis | An unclear analysis is UNKNOWN, which never meets the row |
| "Also sold in N other sizes" counts only sizes among the candidates | Lucky Charms has 11 barcodes; its line says "4 other sizes" |
