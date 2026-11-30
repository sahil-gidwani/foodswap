"""Help the app's product picker avoid references with a broad Open Food Facts category.

Some records are tagged only with a top level category, such as "beverages". Picking one makes the
substitute pool that whole category (sodas and water for a chocolate drink). These helpers flag such
records and list them after specific ones. App only: the evaluation pins references by barcode and
never imports this module, so results frozen at eval-v1 are unaffected.
"""

import pandas as pd

# Top level Open Food Facts categories: too broad to give a useful substitute pool on their own.
BROAD = {
    "", "en:foods", "en:beverages", "en:beverages-and-beverages-preparations",
    "en:snacks", "en:sweet-snacks", "en:salty-snacks", "en:plant-based-foods-and-beverages",
    "en:plant-based-foods", "en:dairies", "en:desserts", "en:confectioneries",
}


def is_broad(category, categories) -> bool:
    """True if the record's most specific category is a top level one, or it has at most one tag."""
    return (category or "") in BROAD or len(list(categories or [])) <= 1


def order_references(matches: pd.DataFrame) -> pd.DataFrame:
    """Specific records first, broad ones after, each group keeping its order."""
    if matches.empty:
        return matches
    broad = [is_broad(c, cs) for c, cs in zip(matches.category, matches.categories)]
    return (matches.assign(_broad=broad, _order=range(len(matches)))
            .sort_values(["_broad", "_order"]).drop(columns=["_broad", "_order"])
            .reset_index(drop=True))
