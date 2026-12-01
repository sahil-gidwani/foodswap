# foodswap

A constraint-aware packaged food substitution engine using hybrid lexical-semantic search, nutrition-aware ranking, and Open Food Facts.

## Setup

```
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m foodswap.data download
python -m foodswap.data build
python -m foodswap.search build
python -m pytest
```

`download` fetches about 8 GB into `data/` (git-ignored) and checks that the dump is complete. `build` turns it into `data/corpus/products.parquet` (the cleaned US products) and `sample.parquet` (18K products for quick development) in about a minute, including the allergen verdicts. `foodswap.search build` builds the search indexes (about 18 minutes; add `--sample` for a one-minute build over the sample). Try it: `python -m foodswap.search query "crunchy oat cereal" --exclude peanuts`.

Full pipeline (parse the request, apply hard constraints, search, rank by S = αR + βC + γN, diversify with MMR, explain):

```
python -m foodswap.parse "a similar cereal with less sugar and no peanuts"
python -m foodswap.recommend <barcode> "a similar cereal with less sugar and no peanuts" --sample
streamlit run app.py                      # the web app; FOODSWAP_CORPUS=sample for the 18K sample
```

What is left to do: [TODO.md](TODO.md).

## Project

- Proposal: [docs/proposal.pdf](docs/proposal.pdf)
- Plan and design: [docs/](docs/README.md)

Contains data from Open Food Facts, available under the Open Database License.
