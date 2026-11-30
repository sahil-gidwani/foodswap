"""The one entry point the app uses: Engine.recommend().

Live version: every search goes to Open Food Facts' search service (see off.py); nothing is
stored on disk. Candidates are the products in the reference's most specific category (widened
one level at a time if too few come back), so "eligible" counts are out of that fetched pool,
not out of the whole database.

Engine(source=path) replays a snapshot file instead of calling the service (see off.Replay).
"""

import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from foodswap import off
from foodswap.allergens import ALLERGENS
from foodswap.constraints import INGREDIENTS, check
from foodswap.explain import explain
from foodswap.parse import STOPWORDS, parse
from foodswap.rank import family_key, order
from foodswap.schema import Recommendation, SystemConfig

SYSTEMS = {
    "B1": SystemConfig("B1", query="raw", dense=False, reference=False, filters=False, nutrition="none"),
    "B2": SystemConfig("B2", dense=False, reference=False, nutrition="sort"),
    # Open Food Facts' own search: the same query and category as B2, with the exclusions the service
    # can filter itself (allergen, trace and ingredient tags), in its own order. Nothing else checked.
    "B3": SystemConfig("B3", query="off_filters", dense=False, reference=False, filters=False, nutrition="none"),
    # P1 is identical to B2 on live data (no embedding list); kept for the record, not graded (D-022).
    "P1": SystemConfig("P1", reference=False, nutrition="sort"),
    "P2": SystemConfig("P2"),
    "NEG": SystemConfig("NEG", query="keep_negated"),
    "U1": SystemConfig("U1", unknown_ok=True),
}
GRADED = ["B1", "B2", "B3", "P2"]

NUTRIENTS = off.NUTRIENTS
POOL_SIZE = 100
MIN_POOL = 20
OFF_PRODUCT_URL = "https://world.openfoodfacts.org/product/"
UNCHECKED = {
    "B1": "Not checked against your requirements (keyword baseline)",
    "B3": "Not checked against your requirements (Open Food Facts filters only)",
}


def service_exclusions(request):
    """(field, tag) pairs Open Food Facts can filter out itself, for the B3 baseline."""
    pairs = []
    for c in request.hard:
        if c.kind == "allergen":
            pairs += [(field, tag) for tag in ALLERGENS[c.target]["tags"] for field in ("allergens", "traces")]
        elif c.kind == "ingredient":
            pairs += [("ingredients_tags", tag) for tag in INGREDIENTS[c.target]["tags"]]
    return list(dict.fromkeys(pairs))


class Engine:
    stub = False

    def __init__(self, source=None):
        """source: None or "live" for the live service, a snapshot path to replay, or an off source object."""
        if source is None or source == "live":
            source = off.LIVE
        elif isinstance(source, (str, Path)):
            source = off.Replay(source)
        self.source = source

    def find_reference(self, text: str, n: int = 20) -> pd.DataFrame:
        """US products matching a name, or the product with that barcode."""
        text = text.strip()
        if not text:
            return off.to_frame(())
        if text.isdigit():
            product = off.by_code(text, source=self.source)
            return off.to_frame(()) if product is None else product.to_frame().T.reset_index(drop=True)
        # Many name matches are bare records; list complete, much scanned ones first.
        matches = off.search(text, page_size=50, source=self.source)
        complete = (matches.category != "") & matches[NUTRIENTS].notna().sum(axis=1).ge(4)
        matches = matches.assign(complete=complete, order=range(len(matches)))
        matches = matches.sort_values(["complete", "scans", "order"], ascending=[False, False, True])
        return matches.drop(columns=["complete", "order"]).head(n).reset_index(drop=True)

    def candidates(self, reference, request, config):
        """The pool to choose from, and whether it had to widen past the reference's own category."""
        if config.query == "raw":
            text = " ".join(w for w in f"{request.raw} {reference['name']}".lower().split() if w not in STOPWORDS)
            return off.search(text, page_size=POOL_SIZE, any_word=True, source=self.source), False
        words = list(request.residual_terms)
        if config.query == "keep_negated":
            words += list(request.negated_terms)
        exclude = service_exclusions(request) if config.query == "off_filters" else ()
        levels = list(reversed(reference["categories"]))[:3] or [""]
        for depth, category in enumerate(levels):
            tags = [category] if category else []
            pool = off.search(" ".join(words), tags, POOL_SIZE, exclude=exclude, source=self.source)
            if len(pool) < MIN_POOL and words:
                pool = off.search("", tags, POOL_SIZE, exclude=exclude, source=self.source)
            if len(pool) >= MIN_POOL or depth == len(levels) - 1:
                return pool, depth > 0
        return pool, False

    def gather(self, reference_code: str, text: str, system="P2"):
        """The reference, the parsed request, and the fetched pool without the reference's own family.

        system: a name in SYSTEMS, or a SystemConfig (the evaluation tunes gamma this way).
        """
        config = SYSTEMS[system] if isinstance(system, str) else system
        reference = off.by_code(reference_code, source=self.source)
        if reference is None:
            raise off.Unavailable(f"Product {reference_code} was not found on Open Food Facts.")
        request = parse(text)
        pool, widened = self.candidates(reference, request, config)
        own_family = family_key(reference["name"], reference["brand"])
        keep = np.array([family_key(n, b) != own_family for n, b in zip(pool.name, pool.brand)], dtype=bool)
        pool = pool[(pool.code != reference_code).to_numpy(dtype=bool) & keep].reset_index(drop=True)
        return config, reference, request, pool, widened

    def recommend(self, reference_code: str, text: str, system="P2", k: int = 5) -> Recommendation:
        start = time.time()
        config, reference, request, pool, widened = self.gather(reference_code, text, system)

        if config.filters:
            verdicts = check(pool, request, unknown_ok=config.unknown_ok)
        else:
            verdicts = pd.DataFrame({"eligible": True, "reason": None}, index=pool.index)
        eligible = pool[verdicts.eligible]
        excluded = pool.loc[~verdicts.eligible, ["code", "name"]].assign(reason=verdicts.reason[~verdicts.eligible])

        results = order(eligible, reference, request, config, k)
        if config.filters:
            results["explanation"] = [explain(row, reference, request) for _, row in results.iterrows()]
        else:
            # Unfiltered systems checked nothing, so their explanations must not mention the requirements.
            unchecked = replace(request, hard=())
            note = UNCHECKED.get(config.name, UNCHECKED["B1"])
            results["explanation"] = [explain(row, reference, unchecked) + [note] for _, row in results.iterrows()]
        results["url"] = OFF_PRODUCT_URL + results.code
        results = results.reset_index(names="idx")

        return Recommendation(
            request=request,
            reference=reference,
            results=results,
            excluded=excluded.reset_index(names="idx"),
            eligible=len(eligible),
            widened=widened,
            seconds=time.time() - start,
            fetched=len(pool),
        )
