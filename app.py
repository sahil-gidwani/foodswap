"""FoodSwap: find a substitute for a packaged food.

    streamlit run app.py
"""

import streamlit as st

from foodswap.explain import LABELS, amount, difference
from foodswap.off import Unavailable
from foodswap.pipeline import SYSTEMS, Engine
from foodswap.references import is_broad, order_references

DISCLAIMER = (
    "FoodSwap compares Open Food Facts records. It does not certify food or allergen safety. "
    "Records can be incomplete or wrong; always read the package label."
)
EXAMPLES = [
    "a similar cereal with less sugar, more protein, and no peanuts",
    "no nuts or dairy, under 5 g sugar",
    "high fiber, without palm oil",
]
STEPS = ["Pick a product", "Say what you want", "Compare substitutes"]
DEFAULT_TILES = ["sugars", "proteins", "saturated_fat", "sodium"]  # shown when the request names no nutrient
ROUNDED_ZERO = "A reported 0 can mean a small amount rounded down on the label."

st.set_page_config(page_title="FoodSwap", page_icon=":material/eco:", layout="wide")


@st.cache_resource
def load_engine():
    return Engine()


def use_example():
    if st.session_state.example:
        st.session_state.request = st.session_state.example


def category_name(tag, limit=40):
    name = tag.split(":", 1)[-1].replace("-", " ") if tag else "no category"
    return name if len(name) <= limit else name[:limit].rsplit(" ", 1)[0] + "…"


def show_steps(slot, current):
    """Where the user is in the three step flow: done steps green, the current one highlighted."""
    badges = []
    for number, step in enumerate(STEPS, start=1):
        if number < current:
            badges.append(f":green-badge[:material/check: {step}]")
        elif number == current:
            badges.append(f":primary-badge[{number} · {step}]")
        else:
            badges.append(f":gray-badge[{number} · {step}]")
    slot.markdown(" &nbsp;:material/chevron_right:&nbsp; ".join(badges))


def stop(slot, current):
    show_steps(slot, current)
    st.caption(f":material/info: {DISCLAIMER}")
    st.stop()


# ---------- pieces of a result card (one style everywhere) ----------

def tile_nutrients(request):
    """Nutrients worth a tile: the ones the user asked about, else a standard four."""
    asked = [g.nutrient for g in request.goals]
    asked += [c.target for c in request.hard if c.kind in ("max", "min") and c.target not in asked]
    return asked or DEFAULT_TILES


def direction(request, nutrient):
    for goal in request.goals:
        if goal.nutrient == nutrient:
            return goal.direction
    return 0


def nutrient_tiles(row, rec):
    """Candidate value vs the reference; colored only for nutrients the user asked about."""
    columns = st.columns(len(tile_nutrients(rec.request)))
    for column, n in zip(columns, tile_nutrients(rec.request)):
        c, r = getattr(row, n), rec.reference[n]
        d = direction(rec.request, n)
        delta = None
        if c == c and r == r and difference(n, c, r):  # both reported and the gap shows
            delta = ("+" if c > r else "−") + amount(n, abs(c - r))
        column.metric(
            LABELS[n], amount(n, c), delta,
            delta_color="inverse" if d < 0 else "normal" if d > 0 else "off",
            delta_description=f"vs {amount(n, r)}" if delta else None,
            help=ROUNDED_ZERO if c == 0 else (
                f"Not reported for {rec.reference['name']}, so there is nothing to compare." if r != r and c == c else None),
            border=True, height="stretch",
        )


def gain_badges(row, rec):
    """Green when the substitute moves a nutrient the way the user asked, orange when it doesn't."""
    badges = []
    for goal in rec.request.goals:
        c, r = getattr(row, goal.nutrient), rec.reference[goal.nutrient]
        change = difference(goal.nutrient, c, r)
        if change:
            better = (c - r) * goal.direction > 0
            badges.append(f":{'green' if better else 'orange'}-badge[{change} {LABELS[goal.nutrient].lower()}]")
    return " ".join(badges)


def checks(row, rec, skip_goal_lines):
    """Explanation lines as short icon rows; goal lines are dropped where tiles or badges already show them."""
    goal_labels = {LABELS[g.nutrient] for g in rec.request.goals}
    for line in row.explanation:
        if skip_goal_lines and line.split(":")[0] in goal_labels:
            continue
        if line.startswith("Note:"):
            icon = ":material/info:"
        elif line.startswith("Not checked"):
            icon = ":material/report:"
        else:
            icon = ":material/check:"
        st.markdown(f"{icon} {line}")


def details_line(row):
    parts = [row.brand or "no brand", category_name(row.category)]
    if row.family_size > 1:
        other = row.family_size - 1
        parts.append(f"also sold in {other} other size{'s' if other > 1 else ''}")
    st.caption(" · ".join(parts))


def actions(row, rec, key):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.link_button("Open Food Facts", row.url, icon=":material/open_in_new:")
        with st.popover("Why this rank", icon=":material/help:", type="tertiary", key=f"why_{key}"):
            gamma = SYSTEMS["P2"].gamma
            st.markdown(f"**Relevance {row.R:.2f}**: how well it matches your request and how many ingredients "
                        f"it shares with {rec.reference['name']}.")
            st.markdown(f"**Nutrition {row.N:.2f}**: how far it moves the nutrients you asked about, compared "
                        f"with the other {rec.eligible} eligible products (0.50 means no change).")
            st.markdown(f"**Score {row.S:.2f}** = {1 - gamma:.0%} relevance + {gamma:.0%} nutrition.")
            st.caption(f"Barcode {row.code}")


def top_pick(row, rec):
    with st.container(border=True):
        st.markdown(":green-badge[:material/star: Top pick]")
        st.markdown(f"### {row.name}")
        details_line(row)
        nutrient_tiles(row, rec)
        checks(row, rec, skip_goal_lines=True)
        actions(row, rec, f"top_{row.code}")


def runner_up(row, rec, rank):
    with st.container(border=True, height="stretch"):
        st.markdown(f":blue-badge[#{rank}]")
        st.markdown(f"#### {row.name}")
        details_line(row)
        badges = gain_badges(row, rec)
        if badges:
            st.markdown(badges)
        checks(row, rec, skip_goal_lines=bool(badges))
        st.space("stretch")
        actions(row, rec, f"run_{rank}_{row.code}")


def compact(row, rec, rank, key):
    with st.container(border=True):
        st.markdown(f":gray-badge[#{rank}] **{row.name}**")
        details_line(row)
        badges = gain_badges(row, rec)
        if badges:
            st.markdown(badges)
        checks(row, rec, skip_goal_lines=bool(badges))
        actions(row, rec, f"{key}_{rank}_{row.code}")


def notices(rec):
    if rec.widened:
        st.info("Too few products came back for this product's own category, so the search was widened "
                "to its parent category.", icon=":material/zoom_out_map:")
    if rec.results.empty:
        st.warning("No product passes every requirement. Try loosening a limit or removing a preference.",
                   title="No matches", icon=":material/search_off:")
    elif rec.eligible < 5:
        st.warning(f"Only {rec.eligible} of {rec.fetched} fetched products pass every requirement.",
                   title="Few matches", icon=":material/filter_alt:")


def ranked_layout(rec):
    """Top pick first and largest, then two runners up, then the rest on request."""
    notices(rec)
    rows = list(rec.results.itertuples())
    if not rows:
        return
    top_pick(rows[0], rec)
    if len(rows) > 1:
        for column, (rank, row) in zip(st.columns(2), enumerate(rows[1:3], start=2)):
            with column:
                runner_up(row, rec, rank)
    if len(rows) > 3:
        more = st.expander(f"More options ({len(rows) - 3})", icon=":material/expand_more:")
        with more:
            for rank, row in enumerate(rows[3:], start=4):
                compact(row, rec, rank, "more")


def column_layout(rec, title, key):
    """Side by side comparison: the same compact card for every result."""
    st.markdown(f"#### {title}")
    notices(rec)
    for rank, row in enumerate(rec.results.itertuples(), start=1):
        compact(row, rec, rank, key)


# ---------- page ----------

engine = load_engine()

st.title(":material/eco: FoodSwap")
st.caption("Find a substitute for a packaged food. Products come live from Open Food Facts (US products).")
steps = st.empty()

# Step 1: the product to replace
st.subheader("1. Pick a product")
search_col, pick_col = st.columns(2, vertical_alignment="bottom")
query = search_col.text_input("Product name or barcode", placeholder="e.g. honey nut cheerios")
if not query.strip():
    pick_col.selectbox("Product to replace", [], placeholder="Search first", disabled=True)
    stop(steps, 1)
try:
    matches = engine.find_reference(query)
except Unavailable as error:
    st.error(str(error), title="Open Food Facts is not responding", icon=":material/cloud_off:")
    stop(steps, 1)
if matches.empty:
    pick_col.selectbox("Product to replace", [], placeholder="No match", disabled=True)
    st.info("No US product on Open Food Facts matches that name or barcode.", icon=":material/search_off:")
    stop(steps, 1)
matches = order_references(matches)  # records with a broad category go last
labels = {row.code: " · ".join(v for v in [row.name, row.brand, category_name(row.category)] if v)
          + (" (broad category)" if is_broad(row.category, row.categories) else "")
          for row in matches.itertuples()}
code = pick_col.selectbox("Product to replace", list(labels), format_func=labels.get)
reference = matches.set_index("code").loc[code]
if is_broad(reference.category, reference.categories):
    st.warning(f'Open Food Facts only tags this product as "{category_name(reference.category)}", so substitutes '
               "will come from that whole category and may not be close matches. If you can, pick another record "
               "of this product with a more specific category.", icon=":material/category:")

with st.container(border=True):
    st.markdown(f"**{reference['name']}** · {reference.brand or 'no brand'}")
    st.caption(f"{category_name(reference.category)} · per 100 {reference.basis} · barcode {code} · "
               f"[Open Food Facts](https://world.openfoodfacts.org/product/{code})")
    for column, n in zip(st.columns(6), ["energy_kcal", "sugars", "saturated_fat", "proteins", "fiber", "sodium"]):
        column.metric(LABELS[n], amount(n, reference[n]), border=True)

# Step 2: the request
st.subheader("2. Say what you want")
st.pills("Try an example", EXAMPLES, key="example", on_change=use_example)
with st.form("ask", border=False):
    text = st.text_input("Your request", key="request", placeholder=EXAMPLES[0],
                         help='Exclusions ("no peanuts", "without palm oil"), limits ("under 5 g sugar") and '
                              'preferences ("less sugar", "more protein") are understood.')
    with st.container(horizontal=True, vertical_alignment="center"):
        submitted = st.form_submit_button("Find substitutes", key="submit", type="primary", icon=":material/search:")
        compare = st.toggle("Compare with keyword search (B1)", key="compare")

if not (submitted or st.session_state.get("asked")) or not text.strip():
    stop(steps, 2)
st.session_state.asked = True

try:
    with st.spinner("Searching Open Food Facts…"):
        rec = engine.recommend(code, text, system="P2")
        baseline = engine.recommend(code, text, system="B1") if compare else None
except Unavailable as error:
    st.error(str(error), title="Open Food Facts is not responding", icon=":material/cloud_off:")
    stop(steps, 2)
request = rec.request
show_steps(steps, 3)

# Step 3: results, with what we understood right above them
st.subheader("3. Compare substitutes")
must = [f":red-badge[:material/block: No {c.target.replace('_', ' ')}]"
        for c in request.hard if c.kind in ("allergen", "ingredient")]
must += [f":red-badge[{LABELS[c.target]} {'≤' if c.kind == 'max' else '≥'} {amount(c.target, c.value)}]"
         for c in request.hard if c.kind in ("max", "min")]
prefer = [f":blue-badge[{'Less' if g.direction < 0 else 'More'} {LABELS[g.nutrient].lower()}]" for g in request.goals]
understood = []
if must:
    understood.append("**Must** " + " ".join(must))
if prefer:
    understood.append("**Prefer** " + " ".join(prefer))
st.markdown(" &nbsp;&nbsp; ".join(understood) or "**No requirements understood.** Showing similar products.")
for question in request.clarifications:
    st.warning(question, icon=":material/help:")
kind = category_name(rec.reference["category"])
st.caption(f"{rec.eligible} of {rec.fetched} {kind} fetched from Open Food Facts pass every requirement · "
           f"best {len(rec.results)} shown · {rec.seconds:.1f} s")

if compare:
    left, right = st.columns(2)
    with left:
        column_layout(rec, ":material/eco: FoodSwap", "p2")
    with right:
        column_layout(baseline, ":material/manage_search: Keyword search only (B1)", "b1")
        st.caption("The baseline searches the words of your request and checks no requirements.")
else:
    ranked_layout(rec)

excluded = st.expander(f"Left out: {len(rec.excluded)} products that fail or can't be checked",
                       icon=":material/block:", on_change="rerun")
if excluded.open:
    with excluded:
        st.caption("Unknown means the record doesn't have enough information to check, so the product is left out "
                   "rather than assumed to be fine.")
        groups = rec.excluded.assign(group=rec.excluded.reason.str.split(":").str[0])
        for group, rows in groups.groupby("group", sort=False):
            st.markdown(f"**{group.capitalize()}** ({len(rows)})")
            for row in rows.head(3).itertuples():
                st.markdown(f"- {row.name}: {row.reason.split(': ', 1)[-1]}")

st.caption(f":material/info: {DISCLAIMER}")
