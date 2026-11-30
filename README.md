# foodswap

A constraint-aware packaged food substitution engine: pick a product, say what you want ("less sugar, no peanuts"), and get substitutes that pass every requirement, ranked by relevance and nutrient improvement. Products come live from Open Food Facts.

## Run it

Python 3.12 or newer.

```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest
streamlit run app.py
```

The app needs internet access to `search.openfoodfacts.org`. If the service is down, the app shows an error; the evaluation and the tests run offline from saved snapshots.

## Evaluate

```
python -m foodswap.pilot                          # coverage pilot -> eval/pilot.md
python -m foodswap.evaluate run    --split dev    # live once, saved to eval/snapshots/dev/, replayed after
python -m foodswap.evaluate sheets --split dev    # blind grading sheet -> eval/sheets/dev/sheet.csv
python -m foodswap.evaluate score  --split dev    # -> eval/results/dev.md
python -m foodswap.evaluate tune   --split dev    # gamma from {0.25, 0.5, 0.75} on dev grades
```

Graders fill a copy of `sheet.csv` each and save it as `eval/grades/{split}/{name}.csv`. The protocol is in [PLAN.md](PLAN.md) section 5.

## Limitations

- Results come from the live service and drift as records are edited; the evaluation uses dated snapshots.
- Six nutrients only (calories, sugar, saturated fat, sodium, fiber, protein). Protein is missing for most cereals and many snacks.
- Only English ingredient lists are read; anything else counts as missing, so the product is left out.
- Allergens are caught through the record's allergen and "may contain" fields and the ingredient text; the ingredient taxonomy is not loaded.
- "Eligible" counts are out of up to 100 products fetched from the reference's category, not the whole database.
- Some products are tagged only with a broad category such as "beverages". The product picker lists them last and warns when one is picked, since substitutes would come from that whole category.
- FoodSwap compares records. It does not certify food or allergen safety; always read the package label.

## Old dump pipeline

`foodswap/data.py` and `foodswap/search.py` built a local corpus from the 8 GB Open Food Facts dump. They are no longer used by the app and need `pip install -r requirements-dump.txt`.

## Project

- Plan and status: [PLAN.md](PLAN.md)
- Proposal: [docs/proposal.pdf](docs/proposal.pdf)
- Design docs and decisions: [docs/](docs/README.md)

Contains data from Open Food Facts, available under the Open Database License.
