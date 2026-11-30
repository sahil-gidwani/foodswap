"""Live product data from Open Food Facts' search service (search.openfoodfacts.org).

Nothing is stored on disk. Responses are kept in memory for an hour so repeated searches don't
hit the service again.

The search index has no full nutrition table. Per 100 g (or 100 ml) values for energy, sugars,
saturated fat, salt, protein and fiber come from each record's Nutri-Score data, so total fat
and carbohydrates are not available.
"""

import functools
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

SEARCH_URL = "https://search.openfoodfacts.org/search"
USER_AGENT = "FoodSwap/0.1 (university course project)"
COUNTRY = "en:united-states"
CACHE_SECONDS = 3600
FIELDS = [
    "code", "product_name", "product_name_en", "brands", "categories", "countries", "allergens", "traces",
    "ingredients_tags", "ingredients_text_en", "ingredients_n", "unknown_ingredients_n",
    "nutriscore_data", "unique_scans_n", "lang",
]
NUTRIENTS = ["energy_kcal", "sugars", "saturated_fat", "sodium", "fiber", "proteins"]
COLUMNS = ["code", "name", "brand", "category", "categories", "allergen_tags", "trace_tags", "ingredient_tags",
           "ingredients_text", "ingredients_n", "unknown_ingredients_n", "basis", "scans", *NUTRIENTS]


class Unavailable(Exception):
    """The search service could not be reached or refused the request."""


def search(text="", categories=(), page_size=100, popular=False, any_word=False):
    """US products matching free text and/or category tags, as a DataFrame with COLUMNS.

    Free text words must all match, unless any_word (plain keyword search, ranked by relevance).
    """
    words = (" OR " if any_word else " ").join(re.findall(r"[a-z0-9]+", text.lower()))
    if any_word and words:
        words = f"({words})"
    filters = [f'categories:"{c}"' for c in categories] + [f'countries:"{COUNTRY}"']
    query = " ".join(part for part in [words, " AND ".join(filters)] if part)
    hits = _fetch(query, page_size, "-unique_scans_n" if popular or not words else None, _bucket())
    return to_frame(hits)


def by_code(code):
    frame = to_frame(_fetch(f'code:"{re.sub(r"[^0-9]", "", code)}"', 1, None, _bucket()))
    return None if frame.empty else frame.iloc[0]


def _bucket():
    """Changes once an hour, so cached responses expire."""
    return int(time.time() // CACHE_SECONDS)


@functools.lru_cache(maxsize=512)
def _fetch(query, page_size, sort_by, bucket):
    params = {"q": query, "page_size": page_size, "fields": ",".join(FIELDS)}
    if sort_by:
        params["sort_by"] = sort_by
    request = urllib.request.Request(f"{SEARCH_URL}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return tuple(json.loads(response.read())["hits"])
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as error:
        raise Unavailable(f"Open Food Facts search is not responding ({error}).") from error


def to_frame(hits):
    rows = [_row(hit) for hit in hits]
    rows = [r for r in rows if r["name"]]
    frame = pd.DataFrame(rows, columns=COLUMNS)
    return frame.drop_duplicates("code").reset_index(drop=True)


def _row(hit):
    categories = [c for c in hit.get("categories") or [] if c.startswith("en:")]
    nutrients = _nutrients(hit.get("nutriscore_data") or {})
    brands = hit.get("brands") or []
    brand = brands[0].split(":", 1)[-1] if isinstance(brands, list) and brands else ""
    return {
        "code": str(hit.get("code", "")),
        "name": (hit.get("product_name_en") or hit.get("product_name") or "").strip(),
        "brand": brand.strip(),
        # Open Food Facts lists categories from general to specific.
        "category": categories[-1] if categories else "",
        "categories": categories,
        "allergen_tags": list(hit.get("allergens") or []),
        "trace_tags": list(hit.get("traces") or []),
        "ingredient_tags": list(hit.get("ingredients_tags") or []),
        # Only English text is matched against allergen words; other languages count as missing.
        "ingredients_text": hit.get("ingredients_text_en") or None,
        "ingredients_n": hit.get("ingredients_n"),
        "unknown_ingredients_n": hit.get("unknown_ingredients_n"),
        "basis": "ml" if "en:beverages" in categories else "g",
        "scans": hit.get("unique_scans_n") or 0,
        **nutrients,
    }


def _nutrients(nutriscore):
    values = {}
    for part in (nutriscore.get("components") or {}).values():
        for component in part:
            values[component.get("id")] = component.get("value")

    def number(key):
        value = values.get(key)
        return float(value) if isinstance(value, (int, float)) else np.nan

    return {
        "energy_kcal": number("energy") / 4.184,  # Nutri-Score reports energy in kJ
        "sugars": number("sugars"),
        "saturated_fat": number("saturated_fat"),
        "sodium": number("salt") / 2.5,
        "fiber": number("fiber"),
        "proteins": number("proteins"),
    }
