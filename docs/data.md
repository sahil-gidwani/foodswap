# Data

FoodSwap runs on one frozen, cleaned copy of the US products in Open Food Facts. This page covers the source, the frozen copy, the taxonomies, the cleaning, product families, comparison categories and the allergen check. How a request uses the data is in [method.md](method.md); how well it works is in [evaluation.md](evaluation.md).

Code: `foodswap/data.py` (download, cleaning, families, the frozen copy) and `foodswap/allergens.py` (the allergen check).

## Source

| | |
|---|---|
| Source | [Open Food Facts](https://world.openfoodfacts.org): volunteers type in what product labels say |
| Licence | Open Database License (ODbL); single entries under the Database Contents License. Users must credit Open Food Facts (the README and the app do), and a derived database made public, such as a public release of the frozen copy, must stay under the ODbL. |
| Dump | Hugging Face dataset `openfoodfacts/product-database`, file `food.parquet`: Parquet, 111 columns, 8.05 GB |
| Pinned revision | `781426f0f34f14f32f277546a80d5dd431e61185` (SHA-256 `8a23517a8eb7…`), downloaded 2026-11-14 |
| Rows | 4,912,822 products, 1,002,000 of them sold in the US |

`data.download()` fetches the newest revision and writes it to `data/raw/REVISION`. `data.write_manifest()` writes `data/raw/MANIFEST.json` (revision, SHA-256, row counts, date) and stops if the dump has under 4.8 million rows or under 950,000 US rows, because past exports were cut short. The dump is not part of the frozen copy; only a rebuild needs it.

The records are crowd-sourced, so they can be incomplete, wrong or vandalized. Real cases:

| Problem | Example | Handled by |
|---|---|---|
| Allergen list misses an allergen | Fairlife ultra-filtered milk (`0811620020169`) has an empty allergen list. Aunt Jemima Complete pancake & waffle mix (`0030000052907`) lists only gluten, though nonfat dry milk is an ingredient. | The allergen check also reads the ingredients |
| Allergen list over-reports | Nature's Path Mesa Sunrise (`0058449779018`) lists tree nuts, peanuts and soy; its label only says "may contain" | Accepted: leaving a product out is the safe error |
| Wrong language | Crownfield Special Flakes (`20621483`), the most-scanned "US breakfast cereal", is in Italian | The English step |
| Vandalism | A Cheerios record (`0016000275287`) named "My Bff", main language Latin | The English step |
| Wrong but possible values | "Toasted Whole Grain Oat Cereal" by Cheerios (`0016000435094`): one 39 g serving's 2 g sugar and 5 g protein entered as per 100 g | Not caught (Known limitations) |

## The frozen data copy

```
python -m foodswap.data fetch     # download release data-v1, check it, install it into data/
python -m foodswap.data verify    # check the installed copy again
```

`data-snapshot.json`, committed with the code, names the archive (`foodswap-data-v1.tar.gz` in GitHub release `data-v1`, 410 MB) and lists every file with its size and SHA-256. `data.fetch()` downloads the archive to `data/download/`, checks its SHA-256, unpacks it into `data/`, writes `data/SNAPSHOT.json` (`{"version": "v1"}`), checks every file (`data.verify()`) and deletes the archive. `verify` prints `data is the frozen copy v1: 35 files, every checksum matches`. `Recommender.load()`, which the app and the evaluation use, first runs `data.snapshot_problem()` (the version stamp and every file's size); on any other data it refuses to run and says to run `fetch`.

| Part | Under `data/` | Size |
|---|---|---|
| The cleaned products: 349,308 rows, 98 columns | `corpus/products.parquet` | 61 MB |
| Build summary: step counts, families, allergen verdict counts, nutrient list, the dump's SHA-256 | `corpus/build.json` | 2 KB |
| Keyword (BM25) indexes for the name, category and ingredient fields | `index/products/bm25_*/` | 89 MB |
| Embeddings, 384 numbers per product as float16, and the index build summary | `index/products/dense.npy`, `build.json` | 268 MB |
| The five taxonomies | `raw/taxonomies/*.json` | 11 MB |
| The embedding model, BAAI/bge-small-en-v1.5 at revision `5c38ec7c405ec4b4…` | `model/bge-small-en-v1.5/` | 134 MB |

That is 35 files, 564 MB unpacked. `data-snapshot.json` also records the dump's revision and SHA-256, the model's revision and the code commit the copy was built with.

**Why one copy.** The dump and the taxonomies change daily, and embeddings computed on different hardware differ slightly, so rebuilding on each laptop would not give identical data. With one copy, every laptop, the demo and the evaluation see the same products, verdicts and embeddings. It is also a 410 MB download instead of 8 GB plus an 18-minute embedding run.

**A new copy** is made only when the data, or the way it is made, changes:

```
python -m foodswap.data download    # the dump and the five taxonomies; skips files already there
python -m foodswap.data build       # data/corpus/
python -m foodswap.search build     # data/index/: keyword indexes (12 s), embeddings (about 18 min on an Apple M4)
python -m foodswap.data pack v2     # dist/foodswap-data-v2.tar.gz and a new data-snapshot.json
```

`data.pack(version)` copies the pinned model from the Hugging Face cache into `data/model/` if it isn't there, checksums every file of the copy, writes the archive and `data-snapshot.json`, and stamps `data/SNAPSHOT.json`. The archive is then uploaded as release `data-v2` and `data-snapshot.json` committed; `fetch` then installs v2 on every laptop.

## Taxonomies

Open Food Facts' taxonomies (`data/raw/taxonomies/`, from `static.openfoodfacts.org`) map what volunteers type, in any language, to canonical IDs such as `en:breakfast-cereals`, linked by "is a kind of". A node can have several parents (Breakfast cereals sits under Breakfasts and under Cereals and their products), so code that climbs the hierarchy follows every path (`allergens.ancestors()`, `data.category_depths()`).

| Taxonomy | Nodes | Used for |
|---|---|---|
| Categories | 14,946 | Keeping known category tags; each product's most specific and comparison category; English category names for search and display |
| Ingredients | 6,846 | Keeping known ingredient tags; allergens inherited through parents; names of the ingredients people can pick |
| Allergens | 27 | Keeping known allergen and "may contain" tags |
| Labels | 3,083 | Keeping known label tags. No check reads labels, so a gluten-free label never overrides an ingredient. |
| Additives | 764 | Names for E-numbers among the ingredients people can pick: `en:e428` is "gelatine (E428)" |

Facts the allergen check relies on:

- Only 76 ingredient nodes declare an allergen. Every other ingredient inherits it from a parent: `en:whey` → `en:dairy` (milk); `en:skimmed-milk-powder` → `en:milk-powder` → `en:dairy` (milk).
- Oats carry no gluten, coconut is filed under fruit, and soya oil carries soy.
- The allergen taxonomy has no wheat node, only `en:gluten`; tree nuts are `en:nuts`, separate from `en:peanuts`; molluscs are separate from crustaceans. Wheat is found through `en:wheat` in the ingredient taxonomy.

## Cleaning

`data.build()` turns the dump into `data/corpus/products.parquet`; `data.read_us_products()` does the first steps in DuckDB. Each step removes records. The counts are in `corpus/build.json`.

| Step | Rule | Left | Removed |
|---|---|---|---|
| 1. US | Sold in the US and not marked obsolete (no US product is) | 1,002,000 | |
| 2. English | Main language English, with a name in English or the main language | 960,992 | 41,008 |
| 3. Has a category | At least one category tag the taxonomy knows | 367,436 | 593,556 |
| 4. No data errors | No Open Food Facts data-quality error tag | 349,527 | 17,909 |
| 5. Plausible nutrition | No headline value below 0, above 105 g per 100 g or above 900 kcal per 100 g | **349,308** | 219 |

- **English:** the allergen check reads English ingredient lists, keyword search stems English words and the embedding model knows English. 96% of US products pass. This step also drops the Italian and vandalized records above.
- **Has a category:** without one there is no "same kind of product". It is the largest loss, 62% of English-named US products: 525,560 have no category and 67,996 only tags the taxonomy doesn't know, such as `en:undefined`. 83% of them came in through other apps such as MacroFactor and Yuka.
- **Data errors:** mostly calories that don't match fat, carbohydrates and protein (7,791), nutrients adding up to over 105 g per 100 g (3,582) and energy over 3,800 kJ per 100 g (1,294). The flags are strict: Post grape-nuts (`0884912004710`) goes for a kcal/kJ mismatch.
- **Plausible nutrition:** checks the eight headline nutrients (`data.LABEL_NUTRIENTS`: calories, fat, saturated fat, carbohydrates, sugars, fiber, protein, sodium). 105 g allows for label rounding (corn syrup shows 103 g carbohydrate) and is Open Food Facts' own threshold; 900 kcal is pure fat. Removed, for example: Kraft Parmesan & Romano (600 g fat), Goldhen eggs (7,000 kcal), McCormick chili seasoning (741 g carbohydrate). An impossible value in any other nutrient is erased instead (271 products, mostly water or added sugars).

## What is cleaned inside each product

- **Tags** (categories, ingredients, allergens, "may contain", labels) are kept only if their taxonomy knows them, so `en:Corn` in an allergen list is dropped.
- **Text** (name, generic name, ingredient list): the English entry, else the main-language entry. **Brand:** the first brand listed, trimmed; 36% of products have none.
- **Nutrients:** every nutrient that at least 1% of products report, found from the data on each build: 54 of 186 names, listed in `build.json`. Left out: scores and estimates (Nutri-Score points, NOVA, fruit and vegetable estimates), energy in kJ, salt (sodium × 2.5 to within 0.01 g in 99% of records, and US labels use sodium) and 123 rare names (64 appear once, such as `vitimin-c`).
- **Per 100 g or 100 ml:** every value is per 100 of the product's `basis`, and masses are in grams (sodium 0.487 is 487 mg). The basis is the package's unit when it is g or ml; otherwise products in `en:beverages` are ml and the rest g. 300,815 products are per 100 g and 48,493 per 100 ml. Products are only ever compared on the same basis.
- **Scores:** Nutri-Score keeps only grades a to e; NOVA is kept as is. Both are computed by Open Food Facts.
- **Missing stays missing:** a blank is never filled in.

The 12 nutrients people can pick are those reported for at least half the products (`constraints.NUTRIENT_NAMES`): calories, protein and fat (95%), carbohydrates (94%), sodium (93%), sugars (92%), saturated fat (87%), fiber (80%), cholesterol, iron and calcium (66–68%) and trans fat (64%). Next come vitamin C (48%) and vitamin A (47%); added sugars is reported for 20%.

`products.parquet` has one row per product, sorted by barcode; the row number is the product's ID in the search indexes. Its 98 columns:

| Group | Columns |
|---|---|
| Identity | `code` (barcode), `name`, `brand`, `generic_name`, `scans` (unique scans, a popularity signal), `last_modified_t` |
| Kind | `category` (the deepest), `comparison_category`, `categories` (all) |
| Ingredients | `ingredients_text` (present for 88%), `ingredient_tags`, `ingredients_n`, `unknown_ingredients_n` |
| Allergens and claims | `allergen_tags`, `trace_tags` ("may contain"), `label_tags`, `analysis_tags` (vegan, vegetarian and palm oil status) |
| Nutrition | 54 nutrient columns and `basis` (g or ml) |
| Scores and grouping | `nutriscore_grade`, `nova_group`, `family_id` |
| Allergen check | `ingredients_check`, and `allergen_<name>`, `allergen_<name>_sources` for each of the 11 allergens |

## Product families and the same-product rule

**Families** (`data.family_ids()`) are one product sold in several pack sizes: the same brand, the same name once pack sizes are removed, and the same eight headline numbers to one decimal. Names are compared as sets of singular words (`data.name_words()`), so case, word order and plurals don't matter: Quaker's "Chewy Granola Bars, Chocolate Chip" (`0030000311752`) and "Chewy Chocolate Chip Granola Bar" (`03050808`) are one family. Pack-size words such as "18 oz" and "family size" are removed (`data.SIZE_WORDS`). Flavours keep their own words, so they stay apart. Vitamins are not compared, since two people entering one product often record different ones. Unbranded records are never grouped: 76 different unbranded "Extra Virgin Olive Oil" records would otherwise become one product.

The 349,308 products form 336,624 families. 10,267 families have two members; the largest has 21 (a zinc supplement with no nutrition numbers). Cheerios (`0016000170032`) is one family of 7 barcodes.

**The same-product rule** (`data.identity()`, `data.same_product()`) catches one product entered twice with different numbers or a slightly different name, which families miss. Two records are one product when both have a brand and a name, and:

- the brands match, or every word of one record's brand is in the other's name or brand ("Cheerios" by Cheerios and "Cheerios" by General Mills); and
- the names match as word sets; or one name's words include the other's and the ingredient tags are identical ("Cheerios Cereal" and "Cheerios"); or the names have as many words, are at least 80% alike in spelling and have identical headline numbers ("Cherrios").

Another brand's copy, such as a store's "Toasted Oats", stays a different product, and "Honey Nut Cheerios" stays apart from Cheerios because its ingredients differ. The rule runs at request time, not in the build (see [method.md](method.md#the-pipeline)). Across the corpus it finds 25 records of Cheerios outside its family. It misses records under another name; treating "same brand and same ingredients" as one product would catch those, but would also merge a product with its light version.

## Comparison categories

A product's comparison category is the default place to look for its substitutes (`data.comparison_categories()`): its most specific category that holds at least 30 distinct families (`MIN_CATEGORY_FAMILIES`). Most specific means deepest, measured along the longest path to the top (`data.category_depths()`). If none of a product's categories reaches 30, the one with the most families is used (69 products). The `category` column is simply the deepest category. For Cheerios the comparison category is Extruded cereals (479 products), not Breakfast cereals (3,403).

Why 30: a smaller group leaves too few products once the musts remove some, and "lower than most" means little among five; a broader one mixes kinds, such as cookies with cereal. The exact number barely matters: the share of products whose comparison category is their most specific category is 98.3% with a minimum of 10, 96.3% with 30 and 92.1% with 100.

## The allergen check

`allergens.py` gives every product a verdict for each of 11 allergens (`allergens.ALLERGENS`): the FDA's nine major allergens (milk, eggs, fish, crustaceans, tree nuts, peanuts, wheat, soybeans, sesame), plus gluten and molluscs. A record's own allergen list isn't enough (Fairlife and Aunt Jemima above), and many lists are empty only because nobody filled them in.

| Verdict | Meaning | As a must |
|---|---|---|
| FAIL (0) | Something in the record mentions the allergen | Left out, with the evidence |
| PASS (1) | Nothing mentions it, and the ingredient list is good enough to trust | Allowed |
| UNKNOWN (2) | Nothing mentions it, but the record can't show it is absent | Left out |

PASS means "not declared in this record", never "safe". Evidence beats missing data: a product with no ingredient list but peanuts in its allergen list is FAIL.

**Evidence** (`allergens.check()`). Any one source is enough for FAIL:

| Source | Field | What counts |
|---|---|---|
| Allergen list | `allergen_tags` | The allergen's tags: `en:peanuts`; for wheat, `en:gluten` |
| "May contain" list | `trace_tags` | The same tags. Only 5,802 products have any. |
| Ingredients, through the taxonomy | `ingredient_tags` | An ingredient that carries the allergen through any chain of parents (`ingredient_allergens()`): 1,382 ingredients do. For wheat, any ingredient under `en:wheat`. |
| Ingredient text | `ingredients_text` | The allergen's words (`mentions()`) |

Text matching: the text is lower-cased. Free-from claims ("gluten-free", "peanut free facility") become a placeholder word (`FREE_FROM`), so they never match and "gluten free flour" never reads as plain "flour". Exceptions are removed next: coconut milk, cocoa butter, peanut butter and cream of tartar for milk; water chestnut, soy nut and corn nut for tree nuts; oyster mushroom for molluscs. Then words match whole, plurals included (`phrases()`): "egg" matches "eggs" but not "eggplant", and "nut" doesn't match "coconut", "nutmeg" or "doughnut". A word ending in `*` also matches run-together words: `soy*` finds "soybeanoil", `milk*` finds "milkpowder".

**When a PASS is allowed** (`ingredients_problem()`, stored as `ingredients_check`). Only `ok` can give PASS; the others give UNKNOWN when no source mentions the allergen.

| `ingredients_check` | Meaning | Products |
|---|---|---|
| `ok` | English ingredient list, parsed, at least 80% of its ingredients recognized (`MIN_RECOGNIZED`) | 245,620 |
| `low_recognition` | Under 80% recognized | 61,908 |
| `no_ingredients` | No English ingredient list | 41,704 |
| `not_parsed` | Open Food Facts couldn't split the list | 76 |

The 80% is a safety setting, not a tuned one: an unrecognized ingredient could be the allergen under a name we don't know.

**Flour** (wheat and gluten). On US labels, flour with no grain named is wheat flour, but Open Food Facts files plain flour as generic.

- *Plain flour:* phrases such as "enriched flour", "bleached flour" and "all purpose flour" are wheat words (`WHEAT_WORDS`), and "flour" listed as its own ingredient ("flour, sugar, eggs") matches too (`PLAIN_FLOUR`).
- *Unnamed flour* (`unnamed_flour()`): a flour whose own ingredient names no source (no grain, nut, seed, bean or root from `FLOUR_SOURCES`) turns a PASS into UNKNOWN, with the reason "a flour whose grain isn't named". "Unbleached-unbromated flour" and "wholegrain flour" are unnamed; "brown rice flour", "almond flour" and "gluten-free all purpose flour" are named. This rule runs on every check, in `allergens.verdicts()`, rather than in the build, because the data copy is frozen. It moves 310 products from PASS to UNKNOWN for wheat and 301 for gluten.

**Name rule.** When the ingredient list is good enough and mentions nothing, but the product's name mentions the allergen, the verdict is UNKNOWN with the reason "name". It catches lists cut off part-way: Reese's Miniature Cups are recorded as just "milk chocolate [sugar". It is not FAIL, because names also mention allergens that aren't there ("Circus Peanuts" candy). It reads only the `name` field.

**Deliberately conservative choices.** Each can wrongly leave a product out, but none can wrongly let one in:

- "May contain" counts as FAIL, and an allergen list that over-reports is accepted.
- A gluten tag counts as possible wheat, since it doesn't say which grain.
- The word "nut" counts as tree nuts, and so do pine, shea and kola nuts. Coconut doesn't: Open Food Facts files it as a fruit.
- Soya oil counts as soy, following the taxonomy, although US law exempts highly refined oils.

**Stored** by the build (`add_verdicts()`): `ingredients_check`; `allergen_<name>` (0 FAIL, 1 PASS, 2 UNKNOWN); and `allergen_<name>_sources`, the sources a FAIL rests on (such as `allergen list+ingredient+ingredient text`) or `name`. Computing them once makes each check a column lookup and gives the app, the evaluation and every compared method the same verdicts. Every check reads them through `allergens.verdicts()`, which adds the unnamed-flour rule; `check()` recomputes the exact evidence for one product.

**Results** over the 349,308 products, with the unnamed-flour rule:

| Allergen | FAIL | PASS | UNKNOWN | UNKNOWN by the name rule |
|---|---|---|---|---|
| milk | 102,537 | 153,077 | 93,694 (27%) | 1,569 |
| eggs | 31,430 | 216,112 | 101,766 (29%) | 484 |
| fish | 6,129 | 240,773 | 102,406 (29%) | 370 |
| crustaceans | 2,985 | 243,356 | 102,967 (29%) | 107 |
| molluscs | 1,055 | 244,721 | 103,532 (30%) | 83 |
| tree nuts | 25,823 | 222,870 | 100,615 (29%) | 654 |
| peanuts | 16,286 | 231,163 | 101,859 (29%) | 120 |
| wheat | 76,100 | 174,859 | 98,349 (28%) | 69 |
| gluten | 77,150 | 174,040 | 98,118 (28%) | 99 |
| soybeans | 88,715 | 163,908 | 96,685 (28%) | 23 |
| sesame | 9,138 | 237,591 | 102,579 (29%) | 7 |

## Known limitations

| Limitation | Size or example |
|---|---|
| No usable category | 62% of English-named US products are excluded |
| Strict error flags | 17,909 products dropped, some for small slips (Post grape-nuts) |
| Broad categories | 30,762 products have nothing more specific than Snacks, so they compare within all snacks, and a precisely categorized snack never meets them |
| No English ingredient list | 12% of products. They stay, but can never PASS an allergen check or a "not in it" row. |
| Allergens that can't be verified | 27–30% of products are UNKNOWN for each allergen: the price of never treating missing data as absent |
| Records that are simply wrong | `0842586108677` is named just "Jif", has "Peanut Butter Spread" in its brand field, is filed under pure peanut butters and lists "Sugar, palm oil, salt, molasses". The name rule reads only the name, so it passes "no peanuts". |
| Misspellings | "maly syrup" (malt syrup) passes "no gluten" (`0688267070495`); catching it would need fuzzy matching |
| Other languages | A few ingredient lists in another language got through the English step |
| "May contain" statements | Voluntary on US labels, so their absence proves nothing |
| Wrong but possible values, and one product under two names | `0016000435094`, "Toasted Whole Grain Oat Cereal" by Cheerios, is Cheerios with per-serving numbers entered as per 100 g. Cleaning keeps it (the values are possible), and neither families nor the same-product rule catch it (the name differs), so it is offered as a Cheerios substitute. |
| Unbranded products never grouped | 36% of products; their duplicates stay separate |
| Grams or millilitres | A rule, not a fact from the data |
| Added sugars | Reported for 20%, so it can't be picked |
