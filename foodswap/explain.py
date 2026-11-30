"""Short explanations built only from the two records' values. No health claims."""

import pandas as pd

LABELS = {"energy_kcal": "Calories", "sugars": "Sugar", "saturated_fat": "Saturated fat", "sodium": "Sodium",
          "fiber": "Fiber", "proteins": "Protein"}
WATCH = ["sugars", "saturated_fat", "sodium"]  # flagged if much higher and the user didn't mention them


def amount(nutrient, value):
    if pd.isna(value):
        return "not reported"
    if value == 0:
        return "0 mg" if nutrient == "sodium" else "0 kcal" if nutrient == "energy_kcal" else "0 g"
    if nutrient == "sodium":
        return f"{value * 1000:.0f} mg"
    if nutrient == "energy_kcal":
        return f"{value:.0f} kcal"
    return f"{value:.1f} g" if value < 10 else f"{value:.0f} g"


def difference(nutrient, cand, ref):
    """The absolute difference per 100 g or 100 ml, like "30 g less", or None if it can't be stated.

    Absolute, not a percentage: a percentage of a rounded label value overstates precision
    ("100% less" from a label that rounds under 0.5 g down to 0).
    """
    if pd.isna(cand) or pd.isna(ref):
        return None
    gap = abs(cand - ref)
    shown = amount(nutrient, gap)
    if shown in ("0 g", "0.0 g", "0 mg", "0 kcal"):
        return None
    return f"{shown} {'more' if cand > ref else 'less'}"


def explain(cand: pd.Series, ref: pd.Series, request) -> list[str]:
    basis = f"per 100 {cand['basis']}"
    lines = []
    for goal in request.goals:
        n = goal.nutrient
        c, r = cand[n], ref[n]
        if pd.isna(c) and pd.isna(r):
            lines.append(f"{LABELS[n]}: not reported for either product")
            continue
        line = f"{LABELS[n]}: {amount(n, c)} vs {amount(n, r)} {basis}"
        change = difference(n, c, r)
        if change:
            line += f" ({change})"
        if c == 0:
            line += "; a reported 0 can mean a small amount rounded down on the label"
        lines.append(line)
    for c in request.hard:
        if c.kind == "allergen":
            lines.append(f"No {c.target.replace('_', ' ')} declared in this record (not a safety guarantee)")
        elif c.kind == "ingredient":
            lines.append(f"No {c.target} listed in the ingredients")
        else:
            limit = f"{'at most' if c.kind == 'max' else 'at least'} {amount(c.target, c.value)}"
            lines.append(f"{LABELS[c.target]}: {amount(c.target, cand[c.target])} {basis}, {limit} as asked")
    asked = {g.nutrient for g in request.goals} | {c.target for c in request.hard}
    for n in WATCH:
        c, r = cand[n], ref[n]
        if n not in asked and pd.notna(c) and pd.notna(r) and c > r * 1.5 and c - r > (0.1 if n == "sodium" else 2):
            lines.append(f"Note: {LABELS[n].lower()} is higher, {amount(n, c)} vs {amount(n, r)} {basis}")
    return lines
