"""Types shared by the request parser, the constraint checks and the ranker."""

from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd


class Verdict(IntEnum):
    FAIL = 0
    PASS = 1
    UNKNOWN = 2  # the record doesn't have enough information to decide


@dataclass(frozen=True)
class Constraint:
    kind: str  # "allergen", "ingredient", "max" or "min"
    target: str  # "peanuts", "en:gelatin", "sugars"
    value: float | None = None  # grams per 100 g or 100 ml, for "max" and "min"


@dataclass(frozen=True)
class NutrientGoal:
    nutrient: str  # "sugars"
    direction: int  # -1 for less, +1 for more


@dataclass(frozen=True)
class ParsedRequest:
    raw: str
    type_terms: tuple[str, ...] = ()  # "cereal"
    type_category: str | None = None  # category the type terms resolve to, e.g. "en:breakfast-cereals"
    residual_terms: tuple[str, ...] = ()  # other words that stay in the search query
    hard: tuple[Constraint, ...] = ()
    goals: tuple[NutrientGoal, ...] = ()
    negated_terms: tuple[str, ...] = ()  # excluded words; never searched for
    clarifications: tuple[str, ...] = ()  # questions to show the user


@dataclass(frozen=True)
class SystemConfig:
    name: str
    query: str = "parsed"  # "parsed", "raw" (B1), "off_filters" (B3) or "keep_negated" (NEG)
    keyword: bool = True
    dense: bool = True
    reference: bool = True  # third RRF list: embedding similarity to the reference product
    filters: bool = True  # type filter and hard constraints
    unknown_ok: bool = False  # U1 check only; the app never sets it
    nutrition: str = "score"  # "none", "sort" or "score"
    gamma: float = 0.75  # weight of N in S = (1 - gamma) R + gamma N; frozen at eval-v1 (dev tuning, 2026-11-30)


@dataclass
class Recommendation:
    request: ParsedRequest
    reference: "pd.Series"
    results: "pd.DataFrame"  # top k: idx code name brand category basis R N S explanation url family_size
    excluded: "pd.DataFrame"  # idx code name reason, from the top candidates before filtering
    eligible: int  # products passing every filter
    widened: bool  # the type filter fell back to the sample category
    seconds: float
    fetched: int = 0  # live data only: size of the pool the eligible count is out of
