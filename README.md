# foodswap

Find a substitute for a packaged food: pick the product you buy, say what every result **must** meet (no peanuts, vegan, at most 5 g sugar) and what it **should** meet (less sugar, more protein), and get similar products from Open Food Facts that meet them, each explained from its record.

## Setup

```
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m foodswap.data fetch
python -m pytest
```

`fetch` downloads the frozen data copy everyone uses (about 410 MB, [release data-v1](https://github.com/sahil-gidwani/foodswap/releases/tag/data-v1)): 349,308 cleaned US products, the search indexes, an embedding for every product, the taxonomies and the embedding model. It checks every file against [data-snapshot.json](data-snapshot.json); the app and the evaluation refuse to start on anything else, so every laptop, the demo and the evaluation see exactly the same products. `python -m foodswap.data verify` checks an installed copy again.

## Use it

```
streamlit run app
```

Search for a product you buy, set your needs in the sidebar (allergens, a diet, ingredients to avoid, nutrition compared with yours, exact limits), and get similar products that meet them, each with how it compares with yours and why it was chosen. The same from the command line:

```
python -m foodswap.recommend 0016000170032 --must allergen:peanuts:absent \
    --should nutrient:sugars:less --should nutrient:proteins:more
```

## Evaluate it

Six pretend shoppers turn real products into 132 requests (12 practice, 120 final). Four methods answer each one: ours, the most similar products, the best numbers, and a plain store search. Claude reads every product's full record and marks it. Out of each top 5, ours gives 3.11 good swaps on average, against 2.49, 2.23 and 1.05 for the other three ([docs/evaluation.md](docs/evaluation.md), full tables in [eval/results_final.md](eval/results_final.md)).

To run it, put your Anthropic API key in a file named `.env` (git ignores it): `ANTHROPIC_API_KEY=sk-ant-...`. Then:

```
python -m foodswap.evaluate run practice     # the four methods answer the 12 practice questions
python -m foodswap.evaluate mark practice    # Claude marks them; shows the cost and asks first (about $1)
python -m foodswap.evaluate score practice   # eval/results_practice.md
python -m foodswap.evaluate lock             # freeze everything before the final run
python -m foodswap.evaluate run final        # then mark final (about $11) and score final
```

Every answer Claude gives is saved in `eval/answers/`, so scoring again is free and nothing is asked twice.

## Rebuild the data from Open Food Facts

Only to check or change how the frozen copy was made:

```
python -m foodswap.data download        # the 8 GB dump and the taxonomies
python -m foodswap.data build           # the cleaned product table (about 1.5 minutes)
python -m foodswap.search build         # search indexes and embeddings (about 18 minutes)
python -m foodswap.data pack v2         # a new archive and data-snapshot.json, to upload as release data-v2
```

## The code

| File | What it does |
|---|---|
| `app/streamlit_app.py` | The Streamlit app; its theme is in `app/.streamlit/config.toml` |
| `foodswap/data.py` | Downloads the dump, builds the cleaned product table, packs, fetches and verifies the frozen data copy |
| `foodswap/allergens.py` | The allergen check: FAIL, PASS or UNKNOWN for 11 allergens |
| `foodswap/search.py` | Keyword search (BM25) and meaning search (embeddings), merged by rank (RRF) |
| `foodswap/schema.py` | The shared types: a verdict, a requirement row, a nutrient goal |
| `foodswap/constraints.py` | What each requirement row checks; musts and shoulds |
| `foodswap/rank.py` | The score S = αR + βC + γN, one record per product, and the variety step (MMR) |
| `foodswap/recommend.py` | The whole pipeline for one request, and its command line |
| `foodswap/explain.py` | The explanation lines, each filled from the two records |
| `foodswap/shoppers.py`, `systems.py`, `judge.py`, `evaluate.py` | The evaluation: the shoppers' questions, the four methods, Claude's marking, and running, scoring and locking |
| `tests/` | Offline tests on small hand-made data; no data copy needed |
| `eval/` | The questions, each method's lists, Claude's saved answers and the results |

## Docs

- [docs/data.md](docs/data.md): Open Food Facts, the frozen data copy, cleaning, product families and the allergen check
- [docs/method.md](docs/method.md): requirements, search, ranking and the explanations
- [docs/evaluation.md](docs/evaluation.md): how the evaluation works, and its results
- [docs/report.pdf](docs/report.pdf): the final report (ACL format; LaTeX source in [docs/report/](docs/report/))
- [docs/proposal.pdf](docs/proposal.pdf): the original proposal

Contains data from Open Food Facts, available under the Open Database License (ODbL). The embedding model is BAAI/bge-small-en-v1.5 (MIT licence).
