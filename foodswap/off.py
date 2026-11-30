"""Live product data from Open Food Facts' search service (search.openfoodfacts.org).

Nothing is stored on disk. Responses are kept in memory for an hour so repeated searches don't
hit the service again.

For evaluation, every call can go through a source other than the live service: a Recorder
fetches live and keeps every response, and a Replay answers only from a saved snapshot file
(see save_snapshot and Replay), so results can be recomputed without the network.

The search index has no full nutrition table. Per 100 g (or 100 ml) values for energy, sugars,
saturated fat, salt, protein and fiber come from each record's Nutri-Score data, so total fat
and carbohydrates are not available.
"""

import datetime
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


class SnapshotMiss(Unavailable):
    """A replayed snapshot has no response for this request (the code asked for something new)."""


class Live:
    """The live search service, with the one hour in-memory cache."""

    def fetch(self, query, page_size, sort_by):
        return _fetch(query, page_size, sort_by, _bucket())


class Recorder:
    """Fetches from another source and keeps every response, in call order, for save_snapshot."""

    def __init__(self, inner=None):
        self.inner = inner or LIVE
        self.calls = {}

    def fetch(self, query, page_size, sort_by):
        # A repeated request gets the first response, so replaying the snapshot gives exactly these results.
        key = _key(query, page_size, sort_by)
        if key not in self.calls:
            self.calls[key] = self.inner.fetch(query, page_size, sort_by)
        return self.calls[key]


class Replay:
    """Answers only from a snapshot written by save_snapshot; never touches the network."""

    def __init__(self, path_or_snapshot):
        if isinstance(path_or_snapshot, dict):
            snapshot = path_or_snapshot
        else:
            with open(path_or_snapshot, encoding="utf-8") as f:
                snapshot = json.load(f)
        self.date = snapshot.get("date")
        self.calls = {_key(c["query"], c["page_size"], c["sort_by"]): tuple(c["hits"]) for c in snapshot["calls"]}

    def fetch(self, query, page_size, sort_by):
        try:
            return self.calls[_key(query, page_size, sort_by)]
        except KeyError:
            raise SnapshotMiss(f"The snapshot has no response for {query!r} (page size {page_size}).") from None


def _key(query, page_size, sort_by):
    return query, int(page_size), sort_by or None


def save_snapshot(recorder, path, **extra):
    """Write every response the recorder saw, with today's date, as JSON."""
    snapshot = {
        "date": datetime.date.today().isoformat(),
        **extra,
        "calls": [{"query": q, "page_size": n, "sort_by": s, "hits": list(hits)}
                  for (q, n, s), hits in recorder.calls.items()],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)
    return snapshot


LIVE = Live()


def search(text="", categories=(), page_size=100, popular=False, any_word=False, exclude=(), source=None):
    """US products matching free text and/or category tags, as a DataFrame with COLUMNS.

    Free text words must all match, unless any_word (plain keyword search, ranked by relevance).
    exclude: extra (field, tag) pairs the service itself filters out, such as ("allergens", "en:milk");
    only the B3 baseline uses them.
    """
    words = (" OR " if any_word else " ").join(re.findall(r"[a-z0-9]+", text.lower()))
    if any_word and words:
        words = f"({words})"
    filters = [f'categories:"{c}"' for c in categories] + [f'countries:"{COUNTRY}"']
    filters += [f'NOT {field}:"{tag}"' for field, tag in exclude]
    query = " ".join(part for part in [words, " AND ".join(filters)] if part)
    hits = (source or LIVE).fetch(query, page_size, "-unique_scans_n" if popular or not words else None)
    return to_frame(hits)


def by_code(code, source=None):
    frame = to_frame((source or LIVE).fetch(f'code:"{re.sub(r"[^0-9]", "", code)}"', 1, None))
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
