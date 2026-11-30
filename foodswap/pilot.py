"""Coverage pilot (instructor point 1): do enough eligible, improving products remain for each draft?

    python -m foodswap.pilot                      # eval/scenarios/drafts.jsonl, live
    python -m foodswap.pilot --replay             # reuse eval/pilot/snapshots/ instead of the network

For each draft scenario: the reference it resolves to, the fetched pool, the eligible count, the
UNKNOWN rate per requested allergen, the missing rate per nutrient, and how many eligible products
beat the reference on each goal (and on all goals at once). Writes eval/pilot.md with a PASS or
FAIL line:

    PASS  >= 75% of drafts have >= 20 eligible and >= 5 improving on every goal,
          and every category has >= 3 passing drafts.
"""

import argparse
import json
from pathlib import Path

import pandas as pd

from foodswap import off
from foodswap.allergens import check as allergen_check
from foodswap.constraints import check
from foodswap.pipeline import NUTRIENTS, Engine
from foodswap.schema import Verdict

DRAFTS = Path("eval/scenarios/drafts.jsonl")
OUT_DIR = Path("eval/pilot")
REPORT = Path("eval/pilot.md")
MIN_ELIGIBLE = 20
MIN_IMPROVING = 5
SHARE_PASSING = 0.75
PER_CATEGORY = 3
SHORT = {"energy_kcal": "kcal", "sugars": "sugar", "saturated_fat": "satfat", "sodium": "sodium", "fiber": "fiber",
         "proteins": "protein"}


def improving(eligible, reference, goal):
    """Eligible products strictly better than the reference on one goal (missing values never count)."""
    ref = reference[goal.nutrient]
    values = pd.to_numeric(eligible[goal.nutrient])
    if pd.isna(ref):
        return pd.Series(False, index=eligible.index)
    return (values - ref) * goal.direction > 0


def pilot_one(draft, engine):
    code = draft.get("reference_code")
    if not code:
        matches = engine.find_reference(draft["reference_query"], n=1)
        if matches.empty:
            return {**draft, "error": "no US product matches the reference query"}
        code = matches.code.iloc[0]
    config, reference, request, pool, widened = engine.gather(code, draft["request"], "P2")
    verdicts = check(pool, request)
    eligible = pool[verdicts.eligible]
    per_goal = {g.nutrient: int(improving(eligible, reference, g).sum()) for g in request.goals}
    if request.goals:
        all_goals = pd.concat([improving(eligible, reference, g) for g in request.goals], axis=1).all(axis=1)
        n_improving = int(all_goals.sum())
    else:
        n_improving = len(eligible)  # nothing to improve: every eligible product counts
    unknown = {}
    for c in request.hard:
        if c.kind == "allergen":
            verdict = [allergen_check(p, c.target, {})[0] for p in pool.to_dict("records")]
            unknown[c.target] = sum(v == Verdict.UNKNOWN for v in verdict) / max(len(pool), 1)
    missing = {n: float(pool[n].isna().mean()) if len(pool) else 1.0 for n in NUTRIENTS}
    return {
        **draft, "reference_code": code, "reference_name": reference["name"], "category_tag": reference["category"],
        "fetched": len(pool), "eligible": len(eligible), "widened": widened, "improving": n_improving,
        "per_goal": per_goal, "unknown": unknown, "missing": missing,
        "passes": len(eligible) >= MIN_ELIGIBLE and n_improving >= MIN_IMPROVING,
    }


def run(drafts_path=DRAFTS, replay=False):
    drafts = [json.loads(line) for line in drafts_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    snapshots = OUT_DIR / "snapshots"
    snapshots.mkdir(parents=True, exist_ok=True)
    rows = []
    for draft in drafts:
        path = snapshots / f"{draft['id']}.json"
        if replay and path.exists():
            source = off.Replay(path)
        else:
            source = off.Recorder()
        try:
            row = pilot_one(draft, Engine(source))
        except off.Unavailable as error:
            row = {**draft, "error": str(error)}
        if isinstance(source, off.Recorder) and source.calls:
            off.save_snapshot(source, path, draft=draft)
        print(f"{draft['id']}: " + (row.get("error") or
              f"{row['eligible']} eligible of {row['fetched']}, {row['improving']} improving"
              + (" PASS" if row["passes"] else " fail")))
        rows.append(row)
    (OUT_DIR / "pilot.json").write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")
    REPORT.write_text(report(rows), encoding="utf-8")
    print(f"wrote {REPORT}")
    return rows


def pct(x):
    return f"{x:.0%}"


def report(rows):
    ok = [r for r in rows if "error" not in r]
    passing = [r for r in ok if r["passes"]]
    categories = sorted({r["category"] for r in rows})
    per_category = {c: sum(r["passes"] for r in ok if r["category"] == c) for c in categories}
    share = len(passing) / len(rows) if rows else 0
    verdict = share >= SHARE_PASSING and all(n >= PER_CATEGORY for n in per_category.values())
    dates = sorted({json.loads((OUT_DIR / "snapshots" / f"{r['id']}.json").read_text(encoding="utf-8"))["date"]
                    for r in rows if (OUT_DIR / "snapshots" / f"{r['id']}.json").exists()})

    lines = [
        "# Coverage pilot", "",
        f"**{'PASS' if verdict else 'FAIL'}**: {len(passing)} of {len(rows)} drafts ({pct(share)}) have "
        f"≥{MIN_ELIGIBLE} eligible and ≥{MIN_IMPROVING} improving on every goal (needed: {pct(SHARE_PASSING)}). "
        "Passing drafts per category: " + ", ".join(f"{c} {n}" for c, n in per_category.items())
        + f" (needed: {PER_CATEGORY} each).", "",
        f"Live Open Food Facts data, snapshot date {', '.join(dates) or 'n/a'}; snapshots in `eval/pilot/snapshots/`. "
        "Rerun with `python -m foodswap.pilot`, or `--replay` to recompute from the snapshots.", "",
        "Eligible counts are out of the fetched pool (up to 100 products of the reference's most specific "
        "category, widened if fewer than 20 come back). Improving means strictly better than the reference on "
        "every goal; a draft without goals counts every eligible product.", "",
        "| Draft | Reference | Request | Fetched | Eligible | Improving (per goal) | UNKNOWN rate | Pass |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "error" in r:
            lines.append(f"| {r['id']} | {r['reference_query']} | {r['request']} | | | | | error: {r['error']} |")
            continue
        goals = ", ".join(f"{SHORT[n]} {v}" for n, v in r["per_goal"].items())
        unknown = ", ".join(f"{a.replace('_', ' ')} {pct(v)}" for a, v in r["unknown"].items()) or "–"
        wide = " (widened)" if r["widened"] else ""
        lines.append(f"| {r['id']} | {r['reference_name']} `{r['reference_code']}` | {r['request']} | "
                     f"{r['fetched']}{wide} | {r['eligible']} | {r['improving']}" + (f" ({goals})" if goals else "")
                     + f" | {unknown} | {'yes' if r['passes'] else '**no**'} |")
    lines += ["", "## Missing nutrient values in the fetched pools", "",
              "| Draft | " + " | ".join(SHORT[n] for n in NUTRIENTS) + " |", "|---|" + "---|" * len(NUTRIENTS)]
    for r in ok:
        lines.append(f"| {r['id']} | " + " | ".join(pct(r["missing"][n]) for n in NUTRIENTS) + " |")
    failing = [r for r in ok if not r["passes"]]
    if failing:
        lines += ["", "## Drafts that fail, and the fallback", "",
                  "Per PLAN.md T3: switch the reference product first, then the category, then drop that constraint "
                  "type and note it.", ""]
        for r in failing:
            why = []
            if r["eligible"] < MIN_ELIGIBLE:
                why.append(f"only {r['eligible']} eligible")
            if r["improving"] < MIN_IMPROVING:
                why.append(f"only {r['improving']} improving")
            lines.append(f"* **{r['id']}** ({r['request']}): {', '.join(why)}.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--drafts", type=Path, default=DRAFTS)
    parser.add_argument("--replay", action="store_true", help="use saved pilot snapshots instead of the network")
    args = parser.parse_args()
    run(args.drafts, args.replay)


if __name__ == "__main__":
    main()
