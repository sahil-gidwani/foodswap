"""Evaluation: snapshot the live results once, then grade and score offline (PLAN.md section 5).

    python -m foodswap.evaluate run    --split dev        # live the first time, then replays the snapshots
    python -m foodswap.evaluate sheets --split dev        # blind grading sheet + hidden key
    python -m foodswap.evaluate score  --split dev        # writes eval/results/dev.md
    python -m foodswap.evaluate tune   --split dev        # picks gamma from {0.25, 0.5, 0.75} on dev grades

Files, all under eval/:
    scenarios/{split}.jsonl          id, category, reference_code, request, types, expect
    snapshots/{split}/{id}.json      every Open Food Facts response the run used, with its date
    runs/{split}.json                top 5 of every system for every scenario, with automatic checks
    sheets/{split}/sheet.csv         pooled top 5 of the graded systems, shuffled, system hidden
    sheets/{split}/key.csv           which systems returned each item; graders must not open it
    grades/{split}/{grader}.csv      a filled copy of sheet.csv per grader
    grades/{split}/adjudicated.csv   optional: item, substitutability, exclusion after adjudication
    results/{split}.md               the report

Rubric: substitutability 0, 1 or 2; exclusion "satisfied", "violated", "cannot tell", or "n/a" when the
request excludes nothing. The strict gain of an item is its substitutability if its exclusion is
satisfied (or n/a), else 0. An item is relevant if its strict gain is at least 1.
"""

import argparse
import csv
import json
import random
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from foodswap import off
from foodswap.constraints import check
from foodswap.pipeline import GRADED, SYSTEMS, Engine

EVAL_DIR = Path("eval")
K = 5
RUN_SYSTEMS = ["B1", "B2", "B3", "P2", "NEG", "U1"]
GAMMAS = [0.25, 0.5, 0.75]
# Dev tuning variants: P2 at every gamma other than its own (the frozen default in SystemConfig).
TUNING = {f"P2g{int(g * 100)}": replace(SYSTEMS["P2"], name=f"P2g{int(g * 100)}", gamma=g)
          for g in GAMMAS if g != SYSTEMS["P2"].gamma}
BOOTSTRAP = 10_000
MIN_N_FOR_CI = 4
EXCLUSION_OK = {"satisfied", "n/a"}
SHEET_FIELDS = ["item", "scenario", "request", "reference", "reference_url", "product", "brand", "url",
                "ingredients", "substitutability", "exclusion", "notes"]


# ---------- metrics (pure functions, tested in tests/test_evaluate.py) ----------

def strict_gain(substitutability, exclusion):
    return int(substitutability) if exclusion in EXCLUSION_OK else 0


def precision_at_k(gains, k=K):
    """Share of the k slots holding a relevant item (gain >= 1); empty slots count as not relevant."""
    return sum(1 for g in list(gains)[:k] if g >= 1) / k


def dcg(gains, k=K):
    return sum((2 ** g - 1) / np.log2(i + 2) for i, g in enumerate(list(gains)[:k]))


def ndcg_at_k(gains, pool_gains, k=K):
    """DCG of the ranking over the ideal DCG of every graded item for the scenario (0 if none is relevant)."""
    ideal = dcg(sorted(pool_gains, reverse=True), k)
    return dcg(gains, k) / ideal if ideal > 0 else 0.0


def weighted_kappa(a, b, categories=(0, 1, 2), weights="linear"):
    """Cohen's kappa with linear (or quadratic) disagreement weights; weights=None gives plain kappa."""
    index = {c: i for i, c in enumerate(categories)}
    n = len(categories)
    observed = np.zeros((n, n))
    for x, y in zip(a, b):
        observed[index[x], index[y]] += 1
    total = observed.sum()
    if total == 0:
        return float("nan")
    observed /= total
    expected = np.outer(observed.sum(axis=1), observed.sum(axis=0))
    i, j = np.indices((n, n))
    if weights == "linear":
        w = np.abs(i - j) / (n - 1)
    elif weights == "quadratic":
        w = ((i - j) / (n - 1)) ** 2
    else:
        w = (i != j).astype(float)
    disagreement_expected = (w * expected).sum()
    if disagreement_expected == 0:
        return 1.0
    return 1 - (w * observed).sum() / disagreement_expected


def bootstrap_ci(values, n=BOOTSTRAP, seed=0, level=0.95):
    """Mean of per-scenario values and a percentile bootstrap CI, resampling scenarios."""
    values = np.asarray(values, dtype=float)
    if len(values) == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = values[rng.integers(0, len(values), size=(n, len(values)))].mean(axis=1)
    tail = (1 - level) / 2 * 100
    return float(values.mean()), float(np.percentile(means, tail)), float(np.percentile(means, 100 - tail))


def paired_ci(a, b, **kwargs):
    """Bootstrap CI of the mean per-scenario difference a - b (same scenarios resampled for both)."""
    return bootstrap_ci(np.asarray(a, dtype=float) - np.asarray(b, dtype=float), **kwargs)


def item_status(reason):
    """The automatic check of one returned product: satisfied, unknown or violated."""
    if reason is None:
        return "satisfied"
    return "unknown" if reason.startswith("unknown") else "violated"


# ---------- files ----------

def load_scenarios(split):
    path = EVAL_DIR / "scenarios" / f"{split}.jsonl"
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def systems_for(split):
    return RUN_SYSTEMS + (list(TUNING) if split == "dev" else [])


def graded_for(split):
    return GRADED + (list(TUNING) if split == "dev" else [])


def config_of(name):
    return TUNING.get(name) or SYSTEMS[name]


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


# ---------- run ----------

def cold_latency(scenario, systems):
    """Seconds per system against the live service with the in-memory cache cleared, as a first request
    in the app would see it. Results are discarded; the recorded run supplies the results."""
    seconds = {}
    for name in systems:
        off._fetch.cache_clear()
        start = time.time()
        Engine(off.LIVE).recommend(scenario["reference_code"], scenario["request"], config_of(name), k=K)
        seconds[name] = time.time() - start
    return seconds


def run_scenario(scenario, snapshot_path, refresh=False, systems=None):
    """Every system's top 5 for one scenario, from the snapshot if it exists, else live (and saved)."""
    systems = systems or RUN_SYSTEMS
    live = refresh or not snapshot_path.exists()
    if live:
        source = off.Recorder()
        seconds = {}
    else:
        with open(snapshot_path, encoding="utf-8") as f:
            snapshot = json.load(f)
        source = off.Replay(snapshot)
        seconds = snapshot.get("seconds", {})
    engine = Engine(source)
    out = {}
    if live:
        seconds = cold_latency(scenario, systems)
    for name in systems:
        rec = engine.recommend(scenario["reference_code"], scenario["request"], config_of(name), k=K)
        verdicts = check(rec.results, rec.request) if len(rec.results) else None
        reasons = [] if verdicts is None else [r if isinstance(r, str) else None for r in verdicts.reason]
        excluded = rec.excluded.reason.str.split(":").str[0].str.split(" ").str[0].value_counts().to_dict()
        out[name] = {
            "codes": list(rec.results.code),
            "names": list(rec.results.name),
            "brands": list(rec.results.brand),
            "eligible": int(rec.eligible),
            "fetched": int(rec.fetched),
            "widened": bool(rec.widened),
            "seconds": seconds.get(name),
            "excluded": {str(k): int(v) for k, v in excluded.items()},
            "status": [item_status(r) for r in reasons],
            "reasons": reasons,
        }
    if live:
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        off.save_snapshot(source, snapshot_path, scenario=scenario["id"], reference_code=scenario["reference_code"],
                          request=scenario["request"], seconds=seconds)
    with open(snapshot_path, encoding="utf-8") as f:
        date = json.load(f)["date"]
    return {"scenario": scenario["id"], "snapshot_date": date, "live": live, "systems": out}


def run(split, refresh=False):
    runs = []
    for scenario in load_scenarios(split):
        path = EVAL_DIR / "snapshots" / split / f"{scenario['id']}.json"
        result = run_scenario(scenario, path, refresh, systems_for(split))
        print(f"{scenario['id']}: {'live, saved' if result['live'] else 'replayed'} "
              f"(P2 {result['systems']['P2']['eligible']} eligible of {result['systems']['P2']['fetched']})")
        runs.append(result)
    out = EVAL_DIR / "runs" / f"{split}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}")
    return runs


def load_runs(split):
    return json.loads((EVAL_DIR / "runs" / f"{split}.json").read_text(encoding="utf-8"))


# ---------- sheets ----------

def has_exclusion(request_text):
    from foodswap.parse import parse
    return any(c.kind in ("allergen", "ingredient") for c in parse(request_text).hard)


def sheets(split):
    scenarios = {s["id"]: s for s in load_scenarios(split)}
    rows, key = [], []
    for result in load_runs(split):
        scenario = scenarios[result["scenario"]]
        snapshot = off.Replay(EVAL_DIR / "snapshots" / split / f"{scenario['id']}.json")
        reference = off.by_code(scenario["reference_code"], source=snapshot)
        found = {}
        for name in graded_for(split):
            for rank, code in enumerate(result["systems"][name]["codes"], start=1):
                found.setdefault(code, []).append(f"{name}:{rank}")
        products = {}
        for call in snapshot.calls.values():
            for row in off.to_frame(call).to_dict("records"):
                products.setdefault(row["code"], row)
        codes = sorted(found)
        random.Random(f"{split}/{scenario['id']}").shuffle(codes)
        exclusion = "" if has_exclusion(scenario["request"]) else "n/a"
        for n, code in enumerate(codes, start=1):
            item = f"{scenario['id']}-{n:02d}"
            p = products[code]
            rows.append({
                "item": item, "scenario": scenario["id"], "request": scenario["request"],
                "reference": f"{reference['name']} ({reference['brand'] or 'no brand'})",
                "reference_url": f"https://world.openfoodfacts.org/product/{reference['code']}",
                "product": p["name"], "brand": p["brand"],
                "url": f"https://world.openfoodfacts.org/product/{code}",
                "ingredients": p["ingredients_text"] or "(no English ingredient list)",
                "substitutability": "", "exclusion": exclusion, "notes": "",
            })
            key.append({"item": item, "scenario": scenario["id"], "code": code, "systems": ";".join(found[code])})
    write_csv(EVAL_DIR / "sheets" / split / "sheet.csv", rows, SHEET_FIELDS)
    write_csv(EVAL_DIR / "sheets" / split / "key.csv", key, ["item", "scenario", "code", "systems"])
    print(f"wrote {len(rows)} items to eval/sheets/{split}/sheet.csv (and the hidden key.csv)")


# ---------- score ----------

def load_grades(split, only=None):
    """{grader: {item: (substitutability, exclusion)}} from eval/grades/{split}/, adjudicated.csv excluded."""
    folder = EVAL_DIR / "grades" / split
    grades = {}
    for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
        if path.stem == "adjudicated" or (only and path.stem not in only):
            continue
        grades[path.stem] = {r["item"]: (int(r["substitutability"]), r["exclusion"].strip().lower())
                             for r in read_csv(path) if r["substitutability"].strip()}
    return grades


def final_grades(split, grades):
    """Adjudicated grades if present; else agreement, with the lower grade (and worse exclusion) on disagreement."""
    path = EVAL_DIR / "grades" / split / "adjudicated.csv"
    if path.exists():
        return {r["item"]: (int(r["substitutability"]), r["exclusion"].strip().lower()) for r in read_csv(path)}, True
    order = ["violated", "cannot tell", "satisfied", "n/a"]
    merged = {}
    for item in set.intersection(*(set(g) for g in grades.values())) if grades else ():
        subs = [g[item][0] for g in grades.values()]
        excl = [g[item][1] for g in grades.values()]
        merged[item] = (min(subs), min(excl, key=lambda e: order.index(e) if e in order else 0))
    return merged, False


def gains_by_scenario(split, grades):
    """{scenario: {code: strict gain}} for every graded item."""
    out = {}
    for row in read_csv(EVAL_DIR / "sheets" / split / "key.csv"):
        if row["item"] in grades:
            out.setdefault(row["scenario"], {})[row["code"]] = strict_gain(*grades[row["item"]])
    return out


def per_scenario(runs, gains, system):
    """Per-scenario P@5 and nDCG@5 for one system, in run order; scenarios without grades are skipped."""
    p, n, ids = [], [], []
    for result in runs:
        pool = gains.get(result["scenario"])
        if not pool:
            continue
        codes = result["systems"][system]["codes"]
        missing = [c for c in codes if c not in pool]
        if missing:
            raise SystemExit(f"{result['scenario']}/{system}: {len(missing)} results are not graded. "
                             "Rerun `sheets` and grade the new items.")
        g = [pool[c] for c in codes]
        p.append(precision_at_k(g))
        n.append(ndcg_at_k(g, pool.values()))
        ids.append(result["scenario"])
    return ids, np.array(p), np.array(n)


def fmt(mean, lo=None, hi=None):
    if lo is None or np.isnan(lo):
        return f"{mean:.3f}"
    return f"{mean:.3f} [{lo:.3f}, {hi:.3f}]"


def automatic_table(runs, systems):
    lines = ["| System | Violations in top 5 | Unknown in top 5 | Scenarios with ≥5 eligible | Mean results | "
             "Distinct brands in top 5 | Latency mean / p95 (s, live) |", "|---|---|---|---|---|---|---|"]
    for name in systems:
        rows = [r["systems"][name] for r in runs]
        returned = sum(len(r["codes"]) for r in rows)
        violated = sum(r["status"].count("violated") for r in rows)
        unknown = sum(r["status"].count("unknown") for r in rows)
        enough = sum(r["eligible"] >= K for r in rows)
        brands = np.mean([len(set(b for b in r["brands"] if b)) for r in rows]) if rows else 0
        secs = [r["seconds"] for r in rows if r["seconds"] is not None]
        latency = f"{np.mean(secs):.2f} / {np.percentile(secs, 95):.2f}" if secs else "n/a"
        lines.append(f"| {name} | {violated} of {returned} | {unknown} of {returned} | {enough} of {len(rows)} | "
                     f"{returned / max(len(rows), 1):.1f} | {brands:.1f} | {latency} |")
    return lines


def checks_section(runs):
    """NEG and U1: the two automatic checks."""
    lines = ["## NEG and U1 (automatic checks)", ""]
    neg_fail, p2_fail, overlap = [], [], []
    u1_unknown, u1_total = 0, 0
    for r in runs:
        s = r["systems"]
        for name, bucket in (("NEG", neg_fail), ("P2", p2_fail)):
            fails = s[name]["excluded"].get("fails", 0) + s[name]["excluded"].get("contains", 0)
            bucket.append(fails / s[name]["fetched"] if s[name]["fetched"] else 0)
        a, b = set(s["NEG"]["codes"]), set(s["P2"]["codes"])
        overlap.append(len(a & b) / len(a | b) if a | b else 1.0)
        u1_unknown += s["U1"]["status"].count("unknown")
        u1_total += len(s["U1"]["codes"])
    lines += [
        f"* **NEG** (excluded words kept in the query): {np.mean(neg_fail):.1%} of the fetched pool declares an "
        f"excluded item, against {np.mean(p2_fail):.1%} for P2. Top 5 overlap with P2 (Jaccard): "
        f"{np.mean(overlap):.2f}. Filters still run, so NEG shows how much the query wording pulls in "
        "products that then have to be removed.",
        f"* **U1** (UNKNOWN allowed): {u1_unknown} of {u1_total} top 5 results could not be checked against "
        "at least one requirement. Under the strict rule these are left out; this is the exposure the rule prevents.",
        "",
    ]
    return lines


def score(split, graders=None):
    runs = load_runs(split)
    scenarios = {s["id"]: s for s in load_scenarios(split)}
    dates = sorted({r["snapshot_date"] for r in runs})
    lines = [f"# FoodSwap evaluation: {split}", "",
             f"{len(runs)} scenarios. Snapshot dates: {', '.join(dates)}. "
             f"Bootstrap: {BOOTSTRAP:,} resamples over scenarios, 95% percentile intervals.", "",
             "## Automatic checks (no grades needed)", "", *automatic_table(runs, systems_for(split)), "",
             "Violations: a returned product whose record fails a requirement. Unknown: a returned product whose "
             "record can't be checked. Filtered systems (B2, P2, NEG) must show 0 for both; U1 must show 0 violations.",
             "", *checks_section(runs)]

    grades = load_grades(split, graders)
    if not grades:
        lines += ["## Graded results", "", "No grades yet in eval/grades/" + split + "/.", ""]
    else:
        names = sorted(grades)
        if len(names) >= 2:
            a, b = grades[names[0]], grades[names[1]]
            both = sorted(set(a) & set(b))
            kappa = weighted_kappa([a[i][0] for i in both], [b[i][0] for i in both])
            agree = np.mean([a[i][1] == b[i][1] for i in both]) if both else float("nan")
            lines += ["## Agreement (before adjudication)", "",
                      f"Graders {names[0]} and {names[1]}, {len(both)} items in common. "
                      f"Linearly weighted kappa on substitutability: **{kappa:.3f}**. "
                      f"Exact agreement on exclusion status: {agree:.1%}.", ""]
        final, adjudicated = final_grades(split, grades)
        gains = gains_by_scenario(split, final)
        lines += ["## Graded results", "",
                  ("Final grades: adjudicated." if adjudicated else
                   "Final grades: **not adjudicated**; where graders disagree the lower grade is used."), ""]
        lines += ["| System | n | P@5 | nDCG@5 |", "|---|---|---|---|"]
        per = {}
        for name in graded_for(split):
            ids, p, n = per_scenario(runs, gains, name)
            per[name] = (ids, p, n)
            lines.append(f"| {name} | {len(ids)} | {fmt(*bootstrap_ci(p))} | {fmt(*bootstrap_ci(n))} |")
        ids, _, p2 = per["P2"]
        _, _, b2 = per["B2"]
        diff = paired_ci(p2, b2)
        verdict = "excludes 0" if diff[1] > 0 or diff[2] < 0 else "includes 0: no improvement is claimed"
        lines += ["", f"**Primary comparison, P2 − B2 nDCG@5 (paired):** {fmt(*diff)}; the interval {verdict}.", ""]

        lines += ["## By constraint type", "",
                  f"Each scenario counts under every type it has. CIs only where n ≥ {MIN_N_FOR_CI}.", "",
                  "| Type | n | " + " | ".join(f"{s} nDCG@5" for s in GRADED) + " | P2 − B2 |",
                  "|---|---|" + "---|" * (len(GRADED) + 1)]
        types = sorted({t for s in scenarios.values() for t in s.get("types", [])})
        for t in types:
            keep = [i for i, sid in enumerate(ids) if t in scenarios[sid].get("types", [])]
            if not keep:
                continue
            ci = len(keep) >= MIN_N_FOR_CI
            cells = []
            for name in GRADED:
                values = per[name][2][keep]
                cells.append(fmt(*bootstrap_ci(values)) if ci else fmt(values.mean()))
            d = p2[keep] - b2[keep]
            cells.append(fmt(*bootstrap_ci(d)) if ci else fmt(d.mean()))
            lines.append(f"| {t} | {len(keep)} | " + " | ".join(cells) + " |")
        lines.append("")

    out = EVAL_DIR / "results" / f"{split}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out}")
    return "\n".join(lines)


def tune(split="dev", grader=None):
    """nDCG@5 of P2 at each gamma on dev grades; the best wins, ties go to 0.5."""
    grades = load_grades(split, [grader] if grader else None)
    if not grades:
        raise SystemExit(f"No grades in eval/grades/{split}/.")
    name = grader or sorted(grades)[0]
    gains = gains_by_scenario(split, grades[name])
    runs = load_runs(split)
    scores = {}
    for g in GAMMAS:
        system = "P2" if g == SYSTEMS["P2"].gamma else f"P2g{int(g * 100)}"
        scores[g] = per_scenario(runs, gains, system)[2].mean()
        print(f"gamma {g}: nDCG@5 {scores[g]:.3f}")
    best = max(GAMMAS, key=lambda g: (round(scores[g], 6), g == 0.5))
    print(f"best gamma: {best} (grader {name})")
    return best, scores


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["run", "sheets", "score", "tune"])
    parser.add_argument("--split", default="dev", choices=["dev", "heldout"])
    parser.add_argument("--refresh", action="store_true", help="run live again and overwrite the snapshots")
    parser.add_argument("--graders", nargs="*", help="score: which grade files to use (default all)")
    parser.add_argument("--grader", help="tune: whose dev grades to use")
    args = parser.parse_args()
    if args.command == "run":
        run(args.split, args.refresh)
    elif args.command == "sheets":
        sheets(args.split)
    elif args.command == "score":
        score(args.split, args.graders)
    else:
        tune(args.split, args.grader)


if __name__ == "__main__":
    main()
