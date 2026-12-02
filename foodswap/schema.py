"""Types shared by the requirement checks, the ranker and the app."""

from dataclasses import dataclass
from enum import IntEnum


class Verdict(IntEnum):
    FAIL = 0
    PASS = 1
    UNKNOWN = 2  # the record doesn't have enough information to decide


@dataclass(frozen=True)
class Requirement:
    """One row of a request: what, how, and whether every result must meet it or should.

    kind    "allergen", "ingredient", "diet" or "nutrient"
    target  "peanuts", "en:palm-oil", "vegan", "sugars"
    how     allergen: "absent"; ingredient: "absent" or "present"; diet: "yes";
            nutrient: "less", "same" or "more" than your product, or "at_most", "about" or "at_least" an amount
    amount  for "at_most", "about" and "at_least": per 100 g or 100 ml, in grams (kcal for energy)
    by      for "less" and "more": the smallest change that counts, 0.25 for "at least 25%"; 0 for any clear change
    must    True: every result meets it; False: results that meet it come first, the rest follow with the miss shown
    label   the name shown for the target, e.g. "palm oil" (empty: worked out from the target)
    """

    kind: str
    target: str
    how: str
    amount: float | None = None
    by: float = 0.0
    must: bool = True
    label: str = ""


@dataclass(frozen=True)
class NutrientGoal:
    nutrient: str  # "sugars"
    direction: int  # -1 for less, +1 for more
