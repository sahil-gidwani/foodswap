"""The evaluation: four ways of finding substitutes, answered on the same questions and marked the same way.

    python -m foodswap.evaluate questions           # eval/questions.jsonl: 12 practice + 120 final questions
    python -m foodswap.evaluate run practice        # each method's top 5 for every practice question
    python -m foodswap.evaluate mark practice       # Claude marks them; shows the cost and asks first
    python -m foodswap.evaluate score practice      # eval/results_practice.md
    python -m foodswap.evaluate lock                # freeze questions, data, methods and marking before the final run
    python -m foodswap.evaluate run final           # then mark final, score final

The methods are in systems.py, the shoppers who write the questions in shoppers.py, and Claude's marking
in judge.py. Everything runs on the frozen data copy and is saved under eval/, Claude's answers included.

How a question is scored, for each method's top 5:
    a product is a GOOD SWAP when Claude says it is a real swap for yours (2 of 2), Claude reading its record
    finds no must broken, the numbers meet every number must, and the numbers meet every should.
    good swaps / 5 is the method's score on the question (missing places count as not good).
Head-to-head: Claude, playing the shopper, picks between our list and each other method's, twice with
the lists swapped; the same pick both times is a win or a loss, anything else a tie.
Trick items with known answers are mixed into Claude's marking and reported, never used to stop a run.
A difference between methods is called real only if its 95% interval leaves out zero and its p-value,
corrected for making three comparisons, is below 0.05.
"""

import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from foodswap import constraints, judge, shoppers
from foodswap.data import ROOT, SNAPSHOT, installed_version
from foodswap.recommend import COMPARES, Recommender
from foodswap.schema import Requirement
from foodswap.systems import METHODS, NAMES

EVAL = ROOT / "eval"
QUESTIONS = EVAL / "questions.jsonl"
LOCK = EVAL / "lock.json"
K = 5
SEED = 7
RIVALS = ["most_similar", "best_numbers", "store_search"]
# What the lock checks has not changed between the lock and the final run.
LOCKED_CODE = ["foodswap/systems.py", "foodswap/recommend.py", "foodswap/rank.py", "foodswap/constraints.py",
               "foodswap/allergens.py", "foodswap/data.py", "foodswap/search.py", "foodswap/explain.py",
               "foodswap/shoppers.py", "foodswap/evaluate.py"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:20]


def rows_of(question):
    return [Requirement(**row) for row in question["rows"]]


def load_questions(split):
    questions = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [q for q in questions if q["split"] == split]


# ---------------------------------------------------------------- the lock

def fingerprint():
    return {"data": sha(SNAPSHOT), "questions": sha(QUESTIONS), "marking": judge.prompts_fingerprint(),
            "code": {path: sha(ROOT / path) for path in LOCKED_CODE}}


def lock():
    """Freeze what the final run depends on. The final run refuses to start if any of it changes."""
    LOCK.write_text(json.dumps({"locked": time.strftime("%Y-%m-%d %H:%M"), **fingerprint()}, indent=1) + "\n",
                    encoding="utf-8")
    print(f"Locked eval/{LOCK.name}: data, questions, marking instructions and method code.")


def check_lock():
    if not LOCK.exists():
        sys.exit("Run `python -m foodswap.evaluate lock` before the final run.")
    locked, now = json.loads(LOCK.read_text(encoding="utf-8")), fingerprint()
    changed = [k for k in ["data", "questions", "marking"] if locked[k] != now[k]]
    changed += [path for path, value in now["code"].items() if locked["code"].get(path) != value]
    if changed:
        sys.exit(f"Changed since the lock: {', '.join(changed)}. Undo the change, or lock again and say so in the report.")


# ---------------------------------------------------------------- running the methods

def run(split):
    if split == "final":
        check_lock()
    rec = Recommender.load()
    runs = {}
    for q in load_questions(split):
        start = time.time()
        request = rec.prepare(q["code"], rows_of(q))
        prepared = time.time() - start
        lists, seconds = {}, {}
        for name, method in METHODS.items():
            start = time.time()
            lists[name] = method(rec, request, K)
            seconds[name] = round(prepared + time.time() - start, 3)
        runs[q["id"]] = {"lists": lists, "seconds": seconds, "notes": request.notes,
                         "eligible": int(request.eligible.sum()), "category_size": int(request.candidates.sum())}
        print(f"{q['id']}: {len(lists['ours'])} results, {runs[q['id']]['eligible']:,} eligible")
    out = EVAL / "runs" / f"{split}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"data": installed_version(), "questions": sha(QUESTIONS), "runs": runs}, indent=1),
                   encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)}")


# ---------------------------------------------------------------- what Claude is asked

def tricks(rec, q, request):
    """Products with a known answer, mixed into the marking: your own product under another record (a real
    swap), a product from an unrelated part of the shop (not a swap), and a product of the same kind that
    breaks the first allergen, ingredient or diet must (Claude should say it breaks a must)."""
    products, ref = rec.products, request.ref_index
    rng = random.Random(f"{SEED}-{q['id']}")
    found = {}
    same = [i for i in np.flatnonzero(rec.same_as(ref, rec.in_category(q["category"]))) if i != ref]
    if same:
        found["trick-same"] = max(same, key=lambda i: products.scans.iat[i])
    mine = set(request.reference.categories)
    popular = products.nlargest(3000, "scans")
    far = [i for i, cats in zip(popular.index, popular.categories) if not mine & set(cats)]
    if far:
        found["trick-far"] = rng.choice(far)
    musts = [r for r in request.rows if r.must and r.kind in ("allergen", "ingredient", "diet")]
    if musts:
        pool = np.flatnonzero(request.candidates)
        verdicts, _ = constraints.verdicts_for(products.iloc[pool], musts[0], request.reference)
        breaking = pool[verdicts == constraints.FAIL]
        if len(breaking):
            found["trick-must"] = max(breaking, key=lambda i: products.scans.iat[i])
    return found


def queue(rec, split):
    """Everything Claude is asked for this split: a mark for each product in any method's top 5 and for each
    trick item, and the head-to-heads (ours against each other method, both orders), in mixed order."""
    runs = json.loads((EVAL / "runs" / f"{split}.json").read_text(encoding="utf-8"))["runs"]
    items = []
    for q in load_questions(split):
        rows = rows_of(q)
        request = rec.prepare(q["code"], rows)
        records = {}

        def text(code):
            if code not in records:
                records[code] = judge.record(rec.products.iloc[rec.reference(code)], rec.category_name)
            return records[code]

        original = text(q["code"])
        lists = runs[q["id"]]["lists"]
        shown = dict.fromkeys(code for name in METHODS for code in lists[name])
        marks = [(code, "result") for code in shown]
        marks += [(rec.products.code.iat[i], role) for role, i in tricks(rec, q, request).items()]
        for code, role in marks:
            body = judge.mark_body(rows, original, text(code))
            items.append({"key": judge.key(body), "kind": "mark", "qid": q["id"], "code": code, "role": role,
                          "body": body})
        for rival in RIVALS:
            if lists["ours"] == lists[rival]:
                continue  # the same list twice is a tie; no need to ask
            for a, b in [("ours", rival), (rival, "ours")]:
                body = judge.duel_body(shoppers.SHOPPERS[q["shopper"]], rows, original,
                                       [text(c) for c in lists[a]], [text(c) for c in lists[b]])
                items.append({"key": judge.key(body), "kind": "duel", "qid": q["id"], "a": a, "b": b, "body": body})
    random.Random(SEED).shuffle(items)
    return items


def mark(split, yes=False):
    if split == "final":
        check_lock()
    rec = Recommender.load()
    judge.run(queue(rec, split), EVAL / "answers" / f"{split}.jsonl", yes=yes)


# ---------------------------------------------------------------- scoring

def bootstrap(values, n=10000):
    """95% interval of the mean, by resampling the questions."""
    values = np.asarray(values, float)
    if len(values) == 0:
        return float("nan"), float("nan")
    rng = np.random.default_rng(SEED)
    low, high = np.percentile(rng.choice(values, (n, len(values))).mean(1), [2.5, 97.5])
    return float(low), float(high)


def sign_flip_p(differences, n=10000):
    """Two-sided p-value of a paired difference: how often random sign flips give a mean at least as far from 0."""
    d = np.asarray(differences, float)
    if len(d) == 0 or not d.any():
        return 1.0
    rng = np.random.default_rng(SEED)
    flipped = np.abs((rng.choice([-1, 1], (n, len(d))) * d).mean(1))
    return float(((flipped >= abs(d.mean()) - 1e-12).sum() + 1) / (n + 1))


def holm(pvalues):
    """Holm's correction, for making several comparisons at once."""
    order = np.argsort(pvalues)
    adjusted, running = np.empty(len(pvalues)), 0.0
    for position, i in enumerate(order):
        running = max(running, min(1.0, pvalues[i] * (len(pvalues) - position)))
        adjusted[i] = running
    return adjusted


def scored_rows(rows, reference):
    """The rows a question is scored on: as the shopper asked them, minus rows nobody can check because the
    shopper's own product lacks the value."""
    return [r for r in rows if not (r.kind == "nutrient" and r.how in COMPARES
                                    and np.isnan(constraints.base_value(r, reference)))]


def product_marks(rec, q, code, marks):
    """Everything known about one product in one question's top 5."""
    reference = rec.products.iloc[rec.reference(q["code"])]
    rows = scored_rows(rows_of(q), reference)
    product = rec.products.iloc[rec.reference(code)]
    verdicts = [constraints.verdict(product, row, reference)[0] for row in rows]
    musts_ok = all(v == constraints.PASS for v, r in zip(verdicts, rows) if r.must)
    shoulds_ok = all(v == constraints.PASS for v, r in zip(verdicts, rows) if not r.must)
    answer = marks.get((q["id"], code))
    real = answer is not None and answer["swap"] == 2
    claude_ok = answer is not None and answer["must"] in ("no", "n/a")
    return {"marked": answer is not None, "real": real, "claude_must_ok": claude_ok, "musts_ok": musts_ok,
            "shoulds_ok": shoulds_ok, "good": real and claude_ok and musts_ok and shoulds_ok,
            "claude_says_broken": answer is not None and answer["must"] == "yes"}


def head_to_head(first, second):
    """'win', 'loss' or 'tie' for ours, from the two answers (ours shown as A first, then as B)."""
    if first == "A" and second == "B":
        return "win"
    if first == "B" and second == "A":
        return "loss"
    return "tie"


def score(split):
    rec = Recommender.load()
    questions = load_questions(split)
    runs = json.loads((EVAL / "runs" / f"{split}.json").read_text(encoding="utf-8"))
    answers = judge.answers_table(EVAL / "answers" / f"{split}.jsonl")
    if answers.empty:
        sys.exit(f"No answers yet: run `python -m foodswap.evaluate mark {split}` first.")
    marks = {(a.qid, a.code): a.answer for a in answers[answers.kind == "mark"].itertuples() if a.role == "result"}
    duels = {(a.qid, a.a, a.b): a.answer["choice"] for a in answers[answers.kind == "duel"].itertuples()}

    per = {name: [] for name in METHODS}  # one row per question per method
    for q in questions:
        for name in METHODS:
            codes = runs["runs"][q["id"]]["lists"][name]
            found = [product_marks(rec, q, code, marks) for code in codes]
            per[name].append({
                "qid": q["id"], "shopper": q["shopper"],
                "good": sum(f["good"] for f in found) / K, "real": sum(f["real"] for f in found) / K,
                "shoulds": sum(f["shoulds_ok"] for f in found) / K,
                "broken_data": sum(not f["musts_ok"] for f in found),
                "broken_claude": sum(f["claude_says_broken"] for f in found),
                "unmarked": sum(not f["marked"] for f in found), "full": len(codes) == K,
                "seconds": runs["runs"][q["id"]]["seconds"][name]})
    tables = {name: pd.DataFrame(rows) for name, rows in per.items()}

    out = [f"# Results: {split} ({len(questions)} questions)", "",
           f"Data copy {runs['data']}. Marked by {judge.MODEL} (effort {judge.EFFORT}). "
           f"Generated by `python -m foodswap.evaluate score {split}`.", "",
           "## Good swaps in the top 5", "",
           "A good swap: Claude says it is a real swap, nothing in its record breaks a must (Claude reading it, and "
           "the numbers for amounts), and the numbers meet every should. Averaged over questions, out of 5.", "",
           "| Method | Good swaps | 95% interval | Real swaps | Meets the shoulds | Breaks a must (numbers / Claude) "
           "| Full top 5 | Median seconds |", "|---|---|---|---|---|---|---|---|"]
    for name, t in tables.items():
        low, high = bootstrap(t.good * K)
        out.append(f"| {NAMES[name]} | {t.good.mean() * K:.2f} | {low:.2f} to {high:.2f} | {t.real.mean() * K:.2f} | "
                   f"{t.shoulds.mean() * K:.2f} | {int(t.broken_data.sum())} / {int(t.broken_claude.sum())} | "
                   f"{int(t.full.sum())}/{len(t)} | {t.seconds.median():.2f} |")

    differences = [(tables["ours"].good - tables[r].good).to_numpy() * K for r in RIVALS]
    pvalues = [sign_flip_p(d) for d in differences]
    adjusted = holm(pvalues)
    out += ["", "## Ours against each method, question by question", "",
            "Difference in good swaps (ours minus theirs). Called real only if the 95% interval leaves out zero and "
            "the corrected p-value is below 0.05.", "",
            "| Against | Mean difference | 95% interval | Ours better / same / worse | p | Corrected p | Verdict |",
            "|---|---|---|---|---|---|---|"]
    for rival, d, p, h in zip(RIVALS, differences, pvalues, adjusted):
        low, high = bootstrap(d)
        verdict = "ours better" if low > 0 else "ours worse" if high < 0 else None
        verdict = "no clear difference" if verdict is None else verdict if h < 0.05 else f"{verdict} (not certain)"
        out.append(f"| {NAMES[rival]} | {d.mean():+.2f} | {low:+.2f} to {high:+.2f} | "
                   f"{int((d > 0).sum())} / {int((d == 0).sum())} / {int((d < 0).sum())} | {p:.3f} | {h:.3f} | {verdict} |")

    out += ["", "## Head-to-head: which list would the shopper rather get?", "",
            "Claude plays the shopper and compares the two lists twice, swapped. The same pick both times counts; "
            "anything else is a tie. Two identical lists are a tie without asking.", "",
            "| Against | Ours wins | Ties | Ours loses | Picked a different list when swapped |", "|---|---|---|---|---|"]
    for rival in RIVALS:
        outcome = {"win": 0, "tie": 0, "loss": 0}
        flipped = asked = 0
        for q in questions:
            lists = runs["runs"][q["id"]]["lists"]
            if lists["ours"] == lists[rival]:
                outcome["tie"] += 1
                asked += 1
                continue
            first, second = duels.get((q["id"], "ours", rival)), duels.get((q["id"], rival, "ours"))
            if first is None or second is None:
                continue
            asked += 1
            outcome[head_to_head(first, second)] += 1
            flipped += first != "tie" and second != "tie" and first == second
        out.append(f"| {NAMES[rival]} | {outcome['win']} | {outcome['tie']} | {outcome['loss']} | {flipped} of {asked} |")

    out += ["", "## Good swaps by shopper", "", "| Shopper | " + " | ".join(NAMES[n] for n in METHODS) + " |",
            "|---|" + "---|" * len(METHODS)]
    for shopper in shoppers.SHOPPERS:
        cells = [f"{tables[n][tables[n].shopper == shopper].good.mean() * K:.2f}" for n in METHODS]
        out.append(f"| {shopper} | " + " | ".join(cells) + " |")

    trick = answers[(answers.kind == "mark") & (answers.role != "result")]
    expected = {"trick-same": ("your own product under another record", "a real swap", lambda a: a["swap"] == 2),
                "trick-far": ("a product from an unrelated part of the shop", "not a swap", lambda a: a["swap"] == 0),
                "trick-must": ("a product that breaks a must", "breaks a must", lambda a: a["must"] == "yes")}
    out += ["", "## Trick items (known answers, reported only)", "", "| Trick item | Right answer | Claude right |",
            "|---|---|---|"]
    for role, (what, right, check) in expected.items():
        given = trick[trick.role == role]
        out.append(f"| {what} | {right} | {sum(check(a) for a in given.answer)} of {len(given)} |")

    notes = [n for r in runs["runs"].values() for n in r["notes"]]
    out += ["", "## Honest notes from our method", "",
            f"{sum(1 for r in runs['runs'].values() if r['notes'])} of {len(questions)} questions got a note: "
            f"{sum('now asks for' in n for n in notes)} asked for the same instead of less or more, "
            f"{sum('left out' in n for n in notes)} set a row aside, "
            f"{sum('meets every must' in n for n in notes)} said nothing meets every must.",
            "", f"Unmarked products: {sum(int(t.unmarked.sum()) for t in tables.values())}. "
            f"Claude cost for this split: ${answers.cost.sum():.2f}."]

    path = EVAL / f"results_{split}.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    pd.concat(tables).to_csv(EVAL / f"results_{split}.csv")
    print("\n".join(out))


# ---------------------------------------------------------------- main

def write_questions():
    if LOCK.exists():
        sys.exit("The questions are locked; delete eval/lock.json first if you really mean to change them.")
    questions = shoppers.make_questions(Recommender.load())
    QUESTIONS.parent.mkdir(exist_ok=True)
    QUESTIONS.write_text("".join(json.dumps(q) + "\n" for q in questions), encoding="utf-8")
    print(f"wrote {len(questions)} questions to {QUESTIONS.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["questions", "run", "mark", "score", "lock"])
    parser.add_argument("split", nargs="?", choices=["practice", "final"], default="practice")
    parser.add_argument("--yes", action="store_true", help="don't ask before sending requests to Claude")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    installed_version()
    if args.command == "questions":
        write_questions()
    elif args.command == "lock":
        lock()
    elif args.command == "run":
        run(args.split)
    elif args.command == "mark":
        mark(args.split, args.yes)
    elif args.command == "score":
        score(args.split)


if __name__ == "__main__":
    main()
