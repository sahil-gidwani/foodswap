"""FoodSwap: a better swap for a packaged food you buy.

    python -m foodswap.data fetch   # once: the frozen data copy everyone uses
    streamlit run app

Search for what you buy, say what you need in the sidebar, and get similar products that meet it, each
explained from its record. A thin client of foodswap.recommend.Recommender: no ranking logic lives here.
"""

import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so `foodswap` imports wherever this runs from

import streamlit as st

from foodswap import constraints, explain, rank
from foodswap.allergens import ALLERGENS
from foodswap.schema import Requirement

# The nutrients you can steer in the sidebar, the limits you can set, and which way is usually better.
GOALS = ["sugars", "saturated_fat", "sodium", "energy_kcal", "proteins", "fiber"]
LIMITS = [("sugars", "at_most"), ("saturated_fat", "at_most"), ("sodium", "at_most"), ("energy_kcal", "at_most"),
          ("proteins", "at_least"), ("fiber", "at_least")]
LOWER_IS_BETTER = {"sugars", "saturated_fat", "sodium", "energy_kcal", "fat", "trans_fat", "cholesterol",
                   "carbohydrates"}
LABELS = {"sugars": "Sugar", "saturated_fat": "Saturated fat", "sodium": "Sodium", "energy_kcal": "Calories",
          "proteins": "Protein", "fiber": "Fiber"}
SHORT = {**LABELS, "saturated_fat": "Sat. fat"}
HOW = {"Less": "less", "Same": "same", "More": "more"}
DIETS = ["Vegetarian", "Vegan"]
FIRST, MORE, MOST = 6, 6, 30  # swaps shown at first, added by "Show more", at most
EXAMPLES = [
    ("Cheerios", "No peanuts, less sugar, more protein", "0016000170032",
     {"allergies": ["peanuts"], "goal_sugars": "Less", "goal_proteins": "More"}),
    ("Sweet Baby Ray's honey barbecue sauce", "No high fructose corn syrup", "0013409341155",
     {"avoid": ["en:high-fructose-corn-syrup"]}),
    ("Nutella", "Vegan", "0009800000753", {"diet": "Vegan"}),
    ("Lay's Classic potato chips", "Less sodium and saturated fat", "0028400043939",
     {"goal_sodium": "Less", "goal_saturated_fat": "Less"}),
]
NEEDS = ["allergies", "diet", "avoid", "strict", *(f"goal_{n}" for n in GOALS), *(f"limit_{n}" for n, _ in LIMITS)]
COLORS = {explain.PASS: "green", explain.BETTER: "green", explain.WORSE: "orange", explain.FAIL: "red",
          explain.UNKNOWN: "orange", explain.NOTE: "gray"}
DISCLAIMER = ("Product data from Open Food Facts{snapshot}, under the Open Database License. Records are "
              "crowd-sourced and can be incomplete or wrong: “no peanut declared” means the record declares none, "
              "which is no guarantee. Always read the package. A research prototype, not medical or allergy "
              "advice.")

st.set_page_config(page_title="FoodSwap", page_icon=":material/swap_horiz:", layout="wide")


@st.cache_resource(show_spinner="Loading 349,308 products and the search model…")
def load():
    from foodswap.recommend import Recommender

    return Recommender.load()


@st.cache_data(max_entries=256, show_spinner=False)
def find(_recommender, text):
    return _recommender.find(text, 12)


@st.cache_data(max_entries=64, show_spinner=False)
def swaps(_recommender, code, rows, category, k):
    results = _recommender.recommend(code, list(rows), k=k, category=category)
    return results, dict(results.attrs)


# ---------------------------------------------------------------- state

def clear_needs():
    for key in NEEDS:
        st.session_state.pop(key, None)


def try_example(code, needs, ingredients):
    clear_needs()
    st.session_state.update({key: value for key, value in needs.items()
                             if key != "avoid" or all(tag in ingredients for tag in value)})
    st.session_state.lookup = code
    st.session_state.show = FIRST


def show_more():
    st.session_state.show = min(st.session_state.show + MORE, MOST)


def show_first():
    st.session_state.show = FIRST


# ---------------------------------------------------------------- words and numbers

def plain(text):
    """A product's own words, safe inside Markdown: no stray bold, links or math."""
    return re.sub(r"([\\`*_\[\]#<>|$~])", r"\\\1", str(text))


def capitalized(name):
    """A product name as shown: records often start in lower case ("cereal toasted oat")."""
    name = str(name).strip()
    return name[:1].upper() + name[1:]


def named(name):
    """The same, inside Markdown."""
    return plain(capitalized(name))


def brand_of(value):
    return value.strip() if isinstance(value, str) and value.strip() else "No brand"


def number(product, nutrient):
    try:
        return float(product.get(nutrient))
    except (TypeError, ValueError):
        return math.nan


def value_of(product, nutrient):
    value = number(product, nutrient)
    return "—" if math.isnan(value) else constraints.shown(nutrient, value)


def unit(nutrient):
    return "kcal" if nutrient == "energy_kcal" else "mg" if nutrient in constraints.MILLIGRAMS else "g"


def compared(nutrient, value, yours, how):
    """How a value compares with yours, for st.metric: (delta, delta_color, delta_arrow)."""
    if math.isnan(value) or math.isnan(yours):
        return None, "off", "off"
    if abs(value - yours) <= constraints.margin(nutrient, yours):
        return "about the same", "off", "off"
    text = f"{(value - yours) / yours:+.0%}" if yours > 0 else "+" + constraints.shown(nutrient, value - yours)
    if how == "same":
        return text, "off", "auto"
    lower = how in ("less", "at_most") or (how not in ("more", "at_least") and nutrient in LOWER_IS_BETTER)
    return text, "inverse" if lower else "normal", "auto"


def line(status, text):
    """A verdict always has an icon and words, never color alone."""
    return f":{COLORS[status]}[{explain.ICONS[status]}] {plain(text)}"


def short(description):
    return description.removesuffix(" than yours").removesuffix(" as yours")


def tag_names(values):
    return [t.split(":", 1)[-1].replace("-", " ") for t in explain.tags(values)]


def snapshot():
    """'data copy v1, Open Food Facts dump of 2026-11-14', from data-snapshot.json."""
    try:
        from foodswap.data import SNAPSHOT

        info = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        return f"data copy {info['version']}, Open Food Facts dump of {info['source']['downloaded']}"
    except Exception:
        return None


def footer():
    st.space("large")
    about = snapshot()
    st.caption(DISCLAIMER.format(snapshot=f" ({about})" if about else ""))


# ---------------------------------------------------------------- pieces of the page

def needs_panel(ingredients):
    """The sidebar: what every swap must meet, and what it should. Returns the requirement rows."""
    st.header("Your needs", anchor=False)
    st.caption("Must-haves remove products. Preferences only change the order.")

    allergies = st.pills("Avoid allergens", list(ALLERGENS), selection_mode="multi", key="allergies",
                         format_func=lambda a: constraints.ALLERGEN_NAMES[a].capitalize())
    diet = st.segmented_control("Diet", DIETS, key="diet")
    avoid = st.multiselect("Avoid ingredients", list(ingredients), key="avoid", select_all=False,
                           format_func=lambda t: ingredients[t][0].capitalize(),
                           placeholder="Palm oil, aspartame, gelatine…")

    st.subheader("Nutrition", anchor=False)
    st.caption("Compared with what you buy now.")
    goals = {n: st.segmented_control(LABELS[n], list(HOW), key=f"goal_{n}") for n in GOALS}
    strict = st.toggle("Make these must-haves", key="strict",
                       help="Off: swaps that match come first. On: only swaps that match are shown.")
    with st.expander("Exact limits", icon=":material/tune:"):
        limits = {}
        for n, how in LIMITS:
            words = "at most" if how == "at_most" else "at least"
            limits[n] = st.number_input(f"{LABELS[n]} {words} ({unit(n)} per 100 g)", min_value=0.0, value=None,
                                        step=1.0, key=f"limit_{n}", placeholder="No limit")
    st.button("Clear all", key="clear", icon=":material/restart_alt:", type="tertiary", on_click=clear_needs)

    rows = [Requirement("allergen", a, "absent") for a in allergies]
    if diet:
        rows.append(Requirement("diet", diet.lower(), "yes"))
    rows += [Requirement("ingredient", t, "absent", label=ingredients[t][0]) for t in avoid]
    rows += [Requirement("nutrient", n, HOW[choice], must=strict) for n, choice in goals.items() if choice]
    for n, how in LIMITS:
        if limits[n] is not None:
            amount = limits[n] / 1000 if n in constraints.MILLIGRAMS else limits[n]
            rows.append(Requirement("nutrient", n, how, amount=amount))
    return rows


def landing(ingredients):
    st.header("Try one", anchor=False)
    grid = st.grid(4, gap="medium")
    for title, text, code, needs in EXAMPLES:
        with grid.container(border=True, height="stretch"):
            st.markdown(f"**{plain(title)}**")
            st.caption(text)
            st.space("stretch")
            st.button("Find swaps", key=f"try_{code}", icon=":material/arrow_forward:", width="stretch",
                      on_click=try_example, args=(code, needs, ingredients))
    st.space("medium")
    st.header("How it works", anchor=False)
    steps = [(":material/search:", "Pick what you buy", "Any of 349,308 US products in Open Food Facts."),
             (":material/tune:", "Say what you need",
              "Must-haves remove products: allergens, a diet, ingredients, limits. Preferences, like less sugar, "
              "put the closest matches first."),
             (":material/verified:", "Get swaps you can check",
              "Similar products from the same shelf, every claim taken from their records, and what was left "
              "out and why.")]
    grid = st.grid(3, gap="medium")
    for icon, title, text in steps:
        with grid.container(border=True, height="stretch"):
            st.markdown(f"{icon} **{title}**")
            st.caption(text)


def your_product(product, label):
    with st.container(border=True):
        about, numbers = st.columns([5, 7], gap="large")
        with about:
            st.caption(f"You buy · {label}")
            st.subheader(named(product["name"]), anchor=False)
            st.markdown(f"{plain(brand_of(product.get('brand')))} · `{product['code']}`")
            declared, traces = tag_names(product.get("allergen_tags")), tag_names(product.get("trace_tags"))
            with st.container(horizontal=True, gap="xsmall"):
                for name in declared:
                    st.badge(f"Contains {name}", icon=":material/warning:", color="red")
                for name in traces:
                    st.badge(f"May contain {name}", color="orange")
                if not declared and not traces:
                    st.badge("No allergens declared", color="gray")
        with numbers:
            grid = st.grid(3, gap="small", min_column_width=90)
            for n in ["energy_kcal", "sugars", "saturated_fat", "sodium", "proteins", "fiber"]:
                grid.metric(LABELS[n], value_of(product, n))
            st.caption(f"Per 100 {product.get('basis') or 'g'}, as recorded in Open Food Facts.")


def swap_card(position, row, product, reference, info):
    rows = info["rows"]
    musts = [r for r in rows if r.must]
    shoulds = [r for r in rows if not r.must]
    asked = {r.target: r.how for r in rows if r.kind == "nutrient"}
    nutrients = list(dict.fromkeys([*asked, "sugars", "proteins", "saturated_fat"]))[:4]

    with st.container(horizontal=True, gap="xsmall", vertical_alignment="center"):
        st.badge(f"#{position}", color="gray")
        closeness = row.closeness
        if closeness is not None and not math.isnan(closeness):
            word, color = (("Very similar", "green") if closeness >= 0.9 else ("Similar", "blue")
                           if closeness >= 0.7 else ("Loosely similar", "gray"))
            st.badge(word, icon=":material/join_inner:", color=color,
                     help=f"Closer to {reference['name']} than {math.floor(closeness * 100)}% of "
                          f"{info['category_label']}")
        if shoulds and not row.misses:
            st.badge("Meets everything you asked", icon=":material/check_circle:", color="green")
        elif row.misses:
            st.badge("Misses " + ", ".join(short(m) for m in row.misses), icon=":material/error:", color="orange")
    st.subheader(named(row["name"]), anchor=False)
    sizes = f" · also in {row.other_sizes} other size{'s' if row.other_sizes != 1 else ''}" if row.other_sizes else ""
    st.caption(f"{plain(brand_of(row.brand))}{sizes}")

    with st.container(horizontal=True, gap="medium"):
        for n in nutrients:
            delta, color, arrow = compared(n, number(product, n), number(reference, n), asked.get(n))
            st.metric(SHORT.get(n, explain.NAMES[n]), value_of(product, n), delta, delta_color=color,
                      delta_arrow=arrow)
    st.caption(f"Per 100 {product.get('basis') or 'g'}, compared with {named(reference['name'])}.")
    if musts:
        with st.container(horizontal=True, gap="xsmall"):
            for r in musts:
                st.badge(short(constraints.describe(r)), icon=":material/check:", color="green")
    for status, text in row.lines[len(rows):]:
        if text.startswith("Note:"):
            st.caption(f":orange[:material/warning: {plain(text.removeprefix('Note: '))}]")

    st.space("stretch")
    with st.container(horizontal=True, gap="small", vertical_alignment="center"):
        with st.popover("Why this swap", icon=":material/info:", type="tertiary"):
            for status, text in row.lines:
                st.markdown(line(status, text))
            w = rank.Weights()
            st.caption(f"Ranked by S = {w.alpha:g} × relevance + {w.beta:g} × similarity + {w.gamma:g} × nutrition "
                       f"= {row.S:.2f} "
                       f"(R {row.R:.2f}, C {row.C:.2f}, N {row.N:.2f}). Swaps that meet every preference come "
                       "first.")
        st.link_button("Open Food Facts page", row.url, icon=":material/open_in_new:", type="tertiary")


def left_out(info):
    with st.expander("Why some products aren't shown", icon=":material/filter_alt:"):
        counts = info["counts"]
        if counts:
            table = ["| Your need | Meet it | Don't | Can't be checked |", "|---|---:|---:|---:|"]
            table += [f"| {plain(short(name))} | {c['pass']:,} | {c['fail']:,} | {c['unknown']:,} |"
                      for name, c in counts.items()]
            st.markdown("\n".join(table))
            st.caption("“Can't be checked” never counts as meeting a need: a record without an ingredient list "
                       "can't show it is peanut-free.")
        for stand in info["stands"].values():
            st.markdown(f":material/insights: {plain(stand)}.")
        if not info["left_out"]:
            st.caption("You have no must-haves, so no product was left out.")
        for group, examples in info["why_not"].items():
            st.markdown(f"**{plain(group[0].upper() + group[1:])}**")
            for example in examples:
                status, text = example["line"]
                st.markdown(f"- [{named(example['name'])}]({example['url']}) · {plain(brand_of(example['brand']))}: "
                            f"{line(status, text)}")


# ---------------------------------------------------------------- the page

st.session_state.setdefault("show", FIRST)

try:
    recommender = load()
except ImportError as error:
    st.error(f"Run `pip install -r requirements.txt` first ({error.name} is missing).", title="A package is missing",
             icon=":material/error:")
    st.stop()
except (RuntimeError, FileNotFoundError, OSError) as error:
    st.error(f"{error if isinstance(error, RuntimeError) else ''} Download the frozen data copy everyone uses:",
             title="The product data isn't installed", icon=":material/database:")
    st.code("python -m foodswap.data fetch", language="bash")
    st.stop()

with st.sidebar:
    rows = needs_panel(recommender.ingredients)

st.markdown(":green[:material/swap_horiz: **FoodSwap**]")
st.title("Find a better swap", anchor=False)
st.caption("Pick a packaged food you buy and say what you need. FoodSwap finds similar products that meet it, "
           "and shows where every claim comes from.")
lookup = st.text_input("What do you buy now?", key="lookup", type="search", icon=":material/search:",
                       placeholder="Search by name, brand or barcode, e.g. honey nut cheerios", on_change=show_first)
text = (lookup or "").strip()
if not text:
    landing(recommender.ingredients)
    footer()
    st.stop()

matches = find(recommender, text)
if matches.empty:
    st.info(f"No product matches “{plain(text)}”. Try fewer words, the brand, or the barcode.",
            icon=":material/search_off:")
    footer()
    st.stop()

code = st.selectbox(f"Pick your product ({len(matches)} match{'es' if len(matches) != 1 else ''})", matches.code,
                    key=f"match_{text.lower()}", on_change=show_first,
                    format_func=lambda c: (lambda m: f"{capitalized(m['name'])} · {brand_of(m['brand'])} · "
                                                     f"{recommender.category_name(m['category'])}")(
                        matches.set_index("code").loc[c]))
reference = recommender.products.iloc[recommender.reference(code)]
choices = recommender.category_choices(code)
sizes = dict(choices)

your_product(reference, recommender.category_name(choices[0][0]))

header, scope = st.columns([3, 2], vertical_alignment="bottom")
header.header("Swaps", anchor=False)
category = scope.selectbox("Look in", [c for c, _ in choices], key=f"scope_{code}",
                           format_func=lambda c: f"{recommender.category_name(c)} ({sizes[c]:,})")

with st.spinner("Finding swaps…"):
    results, info = swaps(recommender, code, tuple(rows), category, st.session_state.show)

musts = any(r.must for r in info["rows"])
shoulds = any(not r.must for r in info["rows"])
summary = (f"**{info['eligible']:,}** of {info['in_category']:,} products in {info['category_label']} meet your "
           f"must-haves" if musts else f"{info['in_category']:,} products in {info['category_label']}")
if shoulds:
    summary += f" · **{info['everything']:,}** meet everything you asked"
st.markdown(summary + ".")
if not rows:
    st.caption("Add your needs in the sidebar. Until then, these are simply the products most like yours.")
for note in info["notes"]:
    st.info(note, icon=":material/info:")
broader = [c for c, _ in choices if c != category]
if shoulds and info["everything"] == 0 and info["eligible"] and broader and category == choices[0][0]:
    st.info(f"Nothing here meets every preference. Try looking in {recommender.category_name(broader[0])}.",
            icon=":material/travel_explore:")

if results.empty:
    st.warning("Loosen a must-have, or look in a broader category.", title="No product meets all your must-haves",
               icon=":material/block:")
else:
    grid = st.grid(2, gap="medium")
    for position, row in results.iterrows():
        product = recommender.products.iloc[recommender.reference(row.code)]
        with grid.container(border=True, height="stretch"):
            swap_card(position, row, product, reference, info)
    if len(results) >= st.session_state.show and st.session_state.show < MOST:
        with st.container(horizontal_alignment="center"):
            st.button("Show more swaps", key="more", icon=":material/expand_more:", on_click=show_more)

left_out(info)
footer()
