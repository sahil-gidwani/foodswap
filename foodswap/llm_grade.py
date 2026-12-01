"""Grade a blind grader sheet with Claude: one API request per row.

    python -m foodswap.llm_grade eval/sheets/dev/grader1.csv --dry-run        # print one request, send nothing
    python -m foodswap.llm_grade eval/sheets/dev/grader1.csv --limit 10       # trial: grade the first 10 rows
    python -m foodswap.llm_grade eval/sheets/dev/grader1.csv                  # grade every remaining row
    python -m foodswap.llm_grade eval/sheets/dev/grader2.csv --model sonnet   # second grader: Claude Sonnet 5.5

Needs `pip install anthropic` and the key in the environment ($env:ANTHROPIC_API_KEY = "..." in
PowerShell). The key is never read from or written to a file.

Claude sees exactly what a human grader sees on the sheet (no system names, no other rows) and the
same rubric. Answers are appended to <sheet>.claude.jsonl as they arrive, so an interrupted run
resumes where it stopped and no row is paid for twice. When every row has an answer, the sheet's
mark, exclusion and note columns are filled in (the sheet is backed up first to <sheet>.blank.csv).
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
MODEL = MODELS["opus"]  # the default; --model sonnet for the second grader
EFFORT = "low"  # a simple judgement; low keeps thinking (and output cost) small. Same for both models.
MAX_TOKENS = 4000
WORKERS = 4
MARK = "mark (0/1/2)"
EXCL = "exclusion (satisfied/violated/cannot tell)"
SHOWN = ["original", "wants", "suggested", "category", "ingredients", "allergens declared", "may contain"]

RUBRIC = """You are grading one suggestion from a food-substitute search system for a university research \
project. You see one ORIGINAL packaged food, what the person WANTS, and one SUGGESTED substitute. Grade it \
using only the information given. Do not use outside knowledge about specific brands.

## mark (0, 1 or 2)
Question: would someone who buys the ORIGINAL be happy to use the SUGGESTED product instead, in the same way?
2 = Yes, without hesitation. Same kind of product, used the same way, close in style (similar texture, \
similar type of flavour). A different brand is fine.
    e.g. crunchy granola -> another crunchy granola; plain cornflakes -> another plain flaked cereal; \
strawberry cup yogurt -> raspberry cup yogurt; cheddar crackers -> another cheese cracker.
1 = Acceptable, but a compromise. Same broad kind but noticeably different in style (texture, or flavour \
type such as plain vs chocolate), or a related product in a different form or use.
    e.g. crunchy granola -> soft muesli; plain granola -> chocolate granola; granola -> granola bar; \
cold cereal -> porridge oats; cup yogurt -> drinking yogurt; soda -> flavoured sparkling water.
0 = No. A different kind of food or use, or you cannot tell what it is.
    e.g. granola -> rice cakes; cereal -> cookies; yogurt -> dessert pudding; a name that makes no sense.
Rules:
- Keep 2 strict: give 2 only when you would swap without a second thought. If you hesitate, give 1.
- If what the person wants excludes what the original is made of (e.g. "no milk" for a dairy yogurt), a \
plant-based version of the same style (soy, oat, coconut yogurt) counts as 2.
- Judge only "same kind of product, used the same way". Ignore nutrition (sugar, protein and so on), \
allergens, price, brand preference and pack size when giving the mark.
- A confusing, non-English or unidentifiable record gets 0.

## exclusion
{exclusion_rule}

## note
At most 10 words explaining a doubtful case; empty if nothing to say."""

EXCLUSION_RULE = """Find what the person excludes (the words after "no" in WANTS). Check the suggested \
product's ingredients, allergens declared and may contain:
- satisfied: none of them mentions the excluded item or an obvious form of it (milk: milk, cream, butter, \
cheese, whey, casein, lactose; soy: soy, soya, soybean, soy lecithin; gluten: wheat, barley, rye, malt; \
peanuts: peanut, peanut butter, groundnut).
- violated: any of them mentions it, including "may contain".
- cannot tell: the ingredients are empty, cut off mid-word or mid-bracket, or unreadable.
Plant milks and plant butters (coconut milk, almond milk, cocoa butter) are not dairy milk."""
NO_EXCLUSION_RULE = 'Nothing is excluded in this request: answer "n/a".'


def schema(has_exclusion):
    return {
        "type": "object",
        "properties": {
            "mark": {"type": "integer", "enum": [0, 1, 2]},
            "exclusion": {"type": "string",
                          "enum": ["satisfied", "violated", "cannot tell"] if has_exclusion else ["n/a"]},
            "note": {"type": "string"},
        },
        "required": ["mark", "exclusion", "note"],
        "additionalProperties": False,
    }


def request(row, model=MODEL):
    """The full request body for one sheet row. Rows that exclude nothing get a fixed "n/a"."""
    has_exclusion = row[EXCL].strip().lower() != "n/a"
    system = RUBRIC.format(exclusion_rule=EXCLUSION_RULE if has_exclusion else NO_EXCLUSION_RULE)
    item = "\n".join(f"{c.upper()}: {row[c] if row[c].strip() else '(empty)'}" for c in SHOWN)
    return dict(
        model=model,
        max_tokens=MAX_TOKENS,
        system=system,
        messages=[{"role": "user", "content": item}],
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema(has_exclusion)}},
        # If a safety classifier declines, the API retries on Anthropic's recommended fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )


def grade(client, row, model):
    import anthropic

    for attempt in range(4):
        try:
            response = client.beta.messages.create(**request(row, model))
            break
        except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError):
            if attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))
    if response.stop_reason == "refusal":
        raise RuntimeError(f"row {row['row']}: refused ({response.stop_details})")
    if response.stop_reason == "max_tokens":
        raise RuntimeError(f"row {row['row']}: ran out of tokens")
    text = next(b.text for b in response.content if b.type == "text")
    answer = json.loads(text)
    usage = response.usage
    return {"row": row["row"], "qid": row["qid"], "code": row["code"], **answer, "model": response.model,
            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sheet", type=Path)
    parser.add_argument("--limit", type=int, help="grade at most this many remaining rows (for a trial)")
    parser.add_argument("--dry-run", action="store_true", help="print the first request and send nothing")
    parser.add_argument("--model", choices=sorted(MODELS), default="opus",
                        help="opus (claude-opus-5-5, default) or sonnet (claude-sonnet-5-5)")
    args = parser.parse_args()
    model = MODELS[args.model]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    sheet = pd.read_csv(args.sheet, dtype=str, keep_default_na=False)
    log = args.sheet.with_suffix(".claude.jsonl")
    done = {}
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            if line.strip():
                a = json.loads(line)
                done[a["row"]] = a
    todo = [r for r in sheet.to_dict("records") if r["row"] not in done]
    print(f"{len(sheet)} rows; {len(done)} already graded; {len(todo)} to go")

    if args.dry_run:
        if todo:
            body = request(todo[0], model)
            print(json.dumps({k: v for k, v in body.items()}, indent=2, ensure_ascii=False))
        print("Dry run: nothing was sent.")
        return
    if args.limit is not None:
        todo = todo[: args.limit]

    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    tokens_in = tokens_out = failed = 0
    with log.open("a", encoding="utf-8") as out, ThreadPoolExecutor(WORKERS) as pool:
        futures = {pool.submit(grade, client, r, model): r["row"] for r in todo}
        for i, future in enumerate(as_completed(futures), 1):
            try:
                a = future.result()
            except Exception as e:  # one bad row must not lose the others; it is retried on the next run
                failed += 1
                print(f"  row {futures[future]} failed: {e}")
                continue
            out.write(json.dumps(a) + "\n")
            out.flush()
            done[a["row"]] = a
            tokens_in += a["input_tokens"]
            tokens_out += a["output_tokens"]
            if i % 25 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} done")
    print(f"This run: {tokens_in:,} input and {tokens_out:,} output tokens; {failed} failed (rerun to retry).")

    if len(done) == len(sheet):
        backup = args.sheet.with_suffix(".blank.csv")
        if not backup.exists():
            sheet.to_csv(backup, index=False, encoding="utf-8-sig")
        sheet[MARK] = [str(done[r]["mark"]) for r in sheet.row]
        sheet[EXCL] = [done[r]["exclusion"] for r in sheet.row]
        sheet["note"] = [done[r]["note"] for r in sheet.row]
        sheet.to_csv(args.sheet, index=False, encoding="utf-8-sig")
        print(f"All rows graded: wrote the marks into {args.sheet} (blank copy kept as {backup.name}).")
    else:
        print(f"{len(sheet) - len(done)} rows still ungraded; the sheet is unchanged until all are done.")


if __name__ == "__main__":
    main()
