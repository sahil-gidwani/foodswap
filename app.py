"""FoodSwap: find a substitute for a packaged food.

    streamlit run app.py                         # the full corpus
    FOODSWAP_CORPUS=sample streamlit run app.py  # the 18K sample, for quick checks

A thin client of foodswap.recommend.Recommender: no ranking logic lives here (docs/08).
"""

import json
import os

import streamlit as st

from foodswap import explain
from foodswap.constraints import describe

EXAMPLES = [
    "a similar cereal with less sugar, more protein, and no peanuts",
    "no milk or eggs, under 10 g sugar",
    "more fiber, less sodium, without palm oil",
]
TILES = ["sugars", "proteins", "saturated_fat", "sodium"]
DISCLAIMER = (
    "FoodSwap uses crowd-sourced data from Open Food Facts{snapshot}, available under the Open Database "
    "License. Records can be incomplete, outdated or wrong. \"No peanut declared\" means no peanut appears in "
    "the record we hold; it is not a guarantee. Always read the package. This is a research prototype, "
    "not medical or allergy advice."
)
COLORS = {explain.PASS: "green", explain.BETTER: "green", explain.WORSE: "orange", explain.FAIL: "red",
          explain.UNKNOWN: "orange", explain.NOTE: "gray"}

st.set_page_config(page_title="FoodSwap", page_icon="🥣", layout="wide")


@st.cache_resource(show_spinner="Loading the products, search indexes and embedding model…")
def load(corpus):
    from foodswap.recommend import Recommender

    return Recommender.load(corpus)


def snapshot_date():
    try:
        from foodswap.data import CORPUS_DIR

        return json.loads((CORPUS_DIR / "build.json").read_text(encoding="utf-8"))["built"]
    except Exception:
        return None


def footer():
    date = snapshot_date()
    st.divider()
    st.caption(DISCLAIMER.format(snapshot=f" (snapshot {date})" if date else ""))


def use_example():
    """Clicking an example fills the request box (a keyed widget ignores later value= changes)."""
    if st.session_state.example:
        st.session_state.request = st.session_state.example


def brand(value):
    """The brand, or "no brand" when the record has none (pandas gives NaN, which is truthy)."""
    return value.strip() if isinstance(value, str) and value.strip() else "no brand"


def line(status, text):
    """A verdict always has an icon and words, never color alone."""
    return f":{COLORS[status]}[{explain.ICONS[status]}] {text}"


def reference_card(product, category_name):
    with st.container(border=True):
        st.markdown(f"**{product['name']}** · {brand(product.get('brand'))} · `{product['code']}`")
        st.caption(f"{category_name(product.get('comparison_category') or product.get('category'))} · "
                   f"values per 100 {product.get('basis') or 'g'}")
        columns = st.columns(len(TILES))
        for column, nutrient in zip(columns, TILES):
            column.metric(explain.NAMES[nutrient], explain.amount(nutrient, product.get(nutrient)))
        declared = [t.split(":", 1)[-1] for t in explain.tags(product.get("allergen_tags"))]
        traces = [t.split(":", 1)[-1] for t in explain.tags(product.get("trace_tags"))]
        st.caption(f"Allergens declared: {', '.join(declared) or 'none'} · "
                   f"May contain: {', '.join(traces) or 'none listed'}")


def chips(request):
    must = [describe(c) for c in request.hard]
    prefer = [f"{explain.NAMES.get(g.nutrient, g.nutrient).lower()} {'↓' if g.direction < 0 else '↑'}"
              for g in request.goals]
    left, right = st.columns(2)
    left.markdown("**Must:** " + (" ".join(f":red-badge[{m}]" for m in must) or "_nothing_"))
    right.markdown("**Prefer:** " + (" ".join(f":blue-badge[{p}]" for p in prefer) or "_nothing_"))


def counts(results):
    info = results.attrs
    label = info["category_label"]
    st.markdown(f"**{info['eligible']:,}** of {info['in_category']:,} products in *{label}* meet every "
                "requirement with data we can check.")
    if info["eligible"] < 5 and info["left_out"]:
        failed = sum(v["fail"] for v in info["left_out"].values())
        unknown = sum(v["unknown"] for v in info["left_out"].values())
        st.warning(f"Only {info['eligible']} products in {label} satisfy all your requirements with verifiable "
                   f"data. {unknown:,} more could not be verified and {failed:,} break a requirement.")


def result_card(position, row, weights, mmr_lambda):
    with st.container(border=True):
        st.markdown(f"**{position}. {row['name']}** · {brand(row.brand)} &nbsp; "
                    f"[View on Open Food Facts ↗]({row.url})")
        for status, text in row.lines:
            st.markdown(line(status, text))
        with st.expander("Score breakdown"):
            st.markdown(
                f"| | value | weight |\n|---|---|---|\n"
                f"| R · relevance to your request | {row.R:.2f} | {weights.alpha:g} |\n"
                f"| C · similarity to your product | {row.C:.2f} | {weights.beta:g} |\n"
                f"| N · nutrient improvement | {row.N:.2f} | {weights.gamma:g} |\n"
                f"| **S** = {weights.alpha:g}·R + {weights.beta:g}·C + {weights.gamma:g}·N | **{row.S:.2f}** | |\n"
            )
            st.caption(f"Diversity (MMR, λ = {mmr_lambda:g}): closest earlier result has similarity "
                       f"{row.redundancy:.2f}.")


def why_not(results):
    info = results.attrs
    with st.expander("Why were other products excluded?"):
        if not info["left_out"]:
            st.write("Your request has no hard requirements, so nothing was excluded.")
            return
        for name, count in info["left_out"].items():
            st.markdown(f"- **{name}**: {count['fail']:,} break it, {count['unknown']:,} can't be verified, "
                        f"{count['pass']:,} pass")
        if info["why_not"]:
            st.markdown("Among the closest matches to your request:")
        for group, examples in info["why_not"].items():
            st.markdown(f"**{group[0].upper() + group[1:]}**")
            for example in examples:
                status, text = example["line"]
                st.markdown(f"- [{example['name']}]({example['url']}) · {brand(example['brand'])} — "
                            + line(status, text))


def baseline(recommender, code, text, k):
    rows = recommender.keyword_baseline(code, text, k)
    st.markdown("**Plain keyword search** (the raw request, no filters)")
    st.caption(f"{rows.attrs['violations']} of {len(rows)} results break a requirement or can't be verified.")
    for position, row in rows.iterrows():
        mark = line(*explain.excluded_line(row.reason)) if isinstance(row.reason, str) else line(
            explain.PASS, "meets every requirement")
        st.markdown(f"{position}. [{row['name']}]({row.url}) · {brand(row.brand)}  \n{mark}")


# ---------------------------------------------------------------- page

st.title("FoodSwap")
st.caption("Find a substitute for a packaged food: similar, with the nutrients you want, without what you avoid.")

corpus = os.environ.get("FOODSWAP_CORPUS", "products")
try:
    recommender = load(corpus)
except ImportError as error:
    st.error(f"A package is missing ({error.name}). Run `pip install -r requirements.txt`.")
    footer()
    st.stop()
except (FileNotFoundError, OSError):
    st.error(f"The `{corpus}` corpus or its search index isn't built yet. Run:")
    st.code("python -m foodswap.data download\npython -m foodswap.data build\n"
            f"python -m foodswap.search build{' --sample' if corpus == 'sample' else ''}")
    footer()
    st.stop()

st.subheader("1 · Your product")
lookup = st.text_input("Product name or barcode", key="lookup", placeholder="e.g. honey nut cheerios")
if not lookup.strip():
    footer()
    st.stop()
matches = recommender.find(lookup)
if matches.empty:
    st.info("No product matches that name or barcode. Try fewer words, or the brand.")
    footer()
    st.stop()
choice = st.selectbox(
    f"{len(matches)} matches", matches.index, key="match",
    format_func=lambda i: f"{matches['name'][i]} · {brand(matches['brand'][i])} · {matches['code'][i]}",
)
code = matches.code[choice]
reference = recommender.products.iloc[recommender.reference(code)]
reference_card(reference, recommender.category_name)

st.subheader("2 · What would you like instead?")
st.pills("Examples", EXAMPLES, key="example", on_change=use_example)
with st.form("request_form"):
    text = st.text_input("Your request", key="request", placeholder="a similar cereal with less sugar and no peanuts")
    left, right = st.columns([3, 1])
    compare = left.toggle("Also show plain keyword search, for comparison", key="compare")
    show = right.radio("Show", [5, 10], horizontal=True, key="show", format_func=lambda n: f"top {n}")
    st.form_submit_button("Find substitutes", type="primary")

if not text.strip():
    footer()
    st.stop()

with st.spinner("Searching…"):
    results = recommender.recommend(code, text, k=show)
info = results.attrs
chips(info["request"])
for message in info["clarifications"]:
    st.warning(message)
for note in info["notes"]:
    st.info(note)

st.subheader("3 · Substitutes")
counts(results)
if results.empty:
    st.write("No product meets every requirement. See below for what was excluded.")
if compare:
    ours, theirs = st.columns(2)
    with ours:
        st.markdown("**FoodSwap**")
        for position, row in results.iterrows():
            result_card(position, row, info["weights"], info["mmr_lambda"])
    with theirs:
        baseline(recommender, code, text, show)
else:
    for position, row in results.iterrows():
        result_card(position, row, info["weights"], info["mmr_lambda"])
why_not(results)
footer()
