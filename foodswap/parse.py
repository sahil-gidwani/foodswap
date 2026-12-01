"""Step 1 of the proposal: turn a request into a ParsedRequest.

    "a similar cereal with less sugar, more protein, and no peanuts"
    -> type cereal, goals sugars -1 and proteins +1, hard exclusion of peanuts

Rule based and deterministic (docs/05-query-understanding.md). Two promises:
- an excluded word never becomes a search term;
- nothing is dropped silently: whatever the rules can't apply becomes a clarification.

    python -m foodswap.parse "no peanuts or tree nuts, under 8 g sugar"
"""

import json
import re
import sys
import unicodedata
from dataclasses import asdict

from foodswap.schema import Constraint, NutrientGoal, ParsedRequest

# Words for allergens (docs/07 section 2). Ambiguous words get every allergen they could mean (D-008).
ALLERGEN_WORDS = {
    "milk": ["milk"], "dairy": ["milk"], "lactose": ["milk"],
    "egg": ["eggs"], "eggs": ["eggs"],
    "fish": ["fish"],
    "crustacean": ["crustaceans"], "crustaceans": ["crustaceans"], "shrimp": ["crustaceans"],
    "mollusc": ["molluscs"], "molluscs": ["molluscs"], "mollusk": ["molluscs"], "mollusks": ["molluscs"],
    "shellfish": ["crustaceans", "molluscs"],
    "tree nut": ["tree_nuts"], "tree nuts": ["tree_nuts"],
    "nut": ["peanuts", "tree_nuts"], "nuts": ["peanuts", "tree_nuts"],
    "peanut": ["peanuts"], "peanuts": ["peanuts"], "groundnut": ["peanuts"], "groundnuts": ["peanuts"],
    "wheat": ["wheat"], "gluten": ["gluten"],
    "soy": ["soybeans"], "soya": ["soybeans"], "soybean": ["soybeans"], "soybeans": ["soybeans"],
    "sesame": ["sesame"],
}
AMBIGUITY_NOTES = {
    "nut": "Treating \"nuts\" as peanuts and tree nuts.",
    "nuts": "Treating \"nuts\" as peanuts and tree nuts.",
    "shellfish": "Treating \"shellfish\" as crustaceans and molluscs (molluscs are not a US major allergen).",
    "dairy": "Lactose-free products can still contain milk protein; all milk is excluded.",
    "lactose": "Lactose-free products can still contain milk protein; all milk is excluded.",
}

# Ingredients that can be excluded besides allergens; constraints.INGREDIENTS says how each is found.
INGREDIENT_WORDS = {
    "palm oil": "palm oil",
    "high fructose corn syrup": "high fructose corn syrup", "hfcs": "high fructose corn syrup",
    "gelatin": "gelatin", "gelatine": "gelatin",
    "aspartame": "aspartame", "sucralose": "sucralose",
    "artificial sweetener": "artificial sweeteners", "artificial sweeteners": "artificial sweeteners",
    "carrageenan": "carrageenan",
}

# Nutrient words and the corpus columns they mean. Values are per 100 g or 100 ml; masses in grams.
NUTRIENT_WORDS = {
    "saturated fat": "saturated_fat", "saturated fats": "saturated_fat", "sat fat": "saturated_fat",
    "saturates": "saturated_fat",
    "added sugar": "added_sugars", "added sugars": "added_sugars",
    "sugar": "sugars", "sugars": "sugars", "sweet": "sugars",
    "protein": "proteins", "proteins": "proteins",
    "fiber": "fiber", "fibre": "fiber",
    "sodium": "sodium", "salt": "salt",  # salt is turned into sodium (salt / 2.5)
    "calories": "energy_kcal", "calorie": "energy_kcal", "kcal": "energy_kcal", "energy": "energy_kcal",
    "fat": "fat", "fats": "fat",
    "carbs": "carbohydrates", "carbohydrates": "carbohydrates", "carbohydrate": "carbohydrates",
}
LABELS = {"saturated_fat": "saturated fat", "added_sugars": "added sugar", "proteins": "protein",
          "energy_kcal": "calories", "sugars": "sugar"}

# Product-type words and the Open Food Facts category they stand for. Longest match wins, so
# "greek yogurt" beats "yogurt". A category the corpus doesn't hold is ignored by the recommender.
TYPE_WORDS = {
    "breakfast cereal": "en:breakfast-cereals", "breakfast cereals": "en:breakfast-cereals",
    "cereal": "en:breakfast-cereals", "cereals": "en:breakfast-cereals",
    "granola": "en:breakfast-cereals", "muesli": "en:mueslis",
    "greek yogurt": "en:greek-style-yogurts", "greek yogurts": "en:greek-style-yogurts",
    "yogurt": "en:yogurts", "yogurts": "en:yogurts", "yoghurt": "en:yogurts", "yoghurts": "en:yogurts",
    "granola bar": "en:cereal-bars", "granola bars": "en:cereal-bars",
    "cereal bar": "en:cereal-bars", "cereal bars": "en:cereal-bars",
    "protein bar": "en:protein-bars", "protein bars": "en:protein-bars",
    "chips": "en:chips-and-fries", "crisps": "en:crisps",
    "tortilla chips": "en:chips-and-fries", "crackers": "en:biscuits-and-crackers", "cookies": "en:biscuits",
    "snack": "en:snacks", "snacks": "en:snacks",
    "soda": "en:sodas", "sodas": "en:sodas", "soft drink": "en:sodas", "soft drinks": "en:sodas",
    "juice": "en:juices-and-nectars", "juices": "en:juices-and-nectars",
    "sparkling water": "en:carbonated-waters",
    "drink": "en:beverages", "drinks": "en:beverages", "beverage": "en:beverages", "beverages": "en:beverages",
}

# Requests the rules can't check (docs/05 section 3): each gets a clarification, and the word is
# not searched for.
UNSUPPORTED = {
    "healthier": "Which nutrients matter to you? For example: less sugar, less sodium, more fiber.",
    "healthy": "Which nutrients matter to you? For example: less sugar, less sodium, more fiber.",
    "better for me": "Which nutrients matter to you? For example: less sugar, less sodium, more fiber.",
    "clean": "Which nutrients matter to you? For example: less sugar, less sodium, more fiber.",
    "vegan": "Diet filters are not supported yet. You can exclude milk, eggs, fish and so on one by one.",
    "vegetarian": "Diet filters are not supported yet.",
    "organic": "Label-based filters (organic, kosher, halal, non-GMO) are not supported.",
    "kosher": "Label-based filters (organic, kosher, halal, non-GMO) are not supported.",
    "halal": "Label-based filters (organic, kosher, halal, non-GMO) are not supported.",
    "non gmo": "Label-based filters (organic, kosher, halal, non-GMO) are not supported.",
    "keto": "Diet definitions (keto, paleo, low-FODMAP) are not supported.",
    "paleo": "Diet definitions (keto, paleo, low-FODMAP) are not supported.",
    "low fodmap": "Diet definitions (keto, paleo, low-FODMAP) are not supported.",
    "cheaper": "There is no price or store data.",
    "cheap": "There is no price or store data.",
    "on sale": "There is no price or store data.",
    "kid friendly": "That can't be checked from the product records.",
    "tastes better": "That can't be checked from the product records.",
    "per serving": "Limits are per 100 g or 100 ml, because serving sizes aren't reliable in the data.",
    "not too sweet": 'Did you mean "less sugar"?',
}

# "Sugar-free" and "no sugar" are claims, not directions. Per D-009 the parser proposes the EU
# per-100 g threshold as a limit instead of applying it.
CLAIM_LIMITS = {"sugars": 0.5, "fat": 0.5, "saturated_fat": 0.1, "sodium": 0.005, "energy_kcal": 4}

STOPWORDS = set("""a an the i im i'm want wants need needs looking look for like similar something some one
to of in on with and or but that is it it's this which please find me give show any also alternative
alternatives substitute substitutes swap instead option options product products version kind type than
same as my our just get got can could would should have has more less""".split())

DOWN = r"less|lower|low|reduced|fewer|lighter|cut down on|cut"
UP = r"more|higher|high|extra|rich in|packed with|added"
MAX_CUES = {"under", "less than", "below", "at most", "no more than", "max", "maximum", "up to"}
NUTRIENT = "|".join(sorted((re.escape(w) for w in NUTRIENT_WORDS), key=len, reverse=True))
UNIT = r"(mg|g|grams?|milligrams?|kcal|calories|cal|%)"

LIMIT_BEFORE = re.compile(  # "under 8 g sugar", "at least 10g of protein", "less than 5% sugar"
    r"\b(under|less than|below|at most|no more than|max(?:imum)?|up to|at least|over|more than|min(?:imum)?)\s+"
    rf"(\d+(?:\.\d+)?)\s*{UNIT}?\s*(?:of\s+)?({NUTRIENT})\b"
)
LIMIT_AFTER = re.compile(  # "sugar under 8 g"
    rf"\b({NUTRIENT})\s+(under|less than|below|at most|no more than|at least|over|more than)\s+"
    rf"(\d+(?:\.\d+)?)\s*{UNIT}?"
)
GOAL = re.compile(rf"\b({DOWN}|{UP})(?:[\s-]+in)?[\s-]+({NUTRIENT})\b")
FREE = re.compile(r"\b([a-z]+(?: [a-z]+)?) free\b")
NON = re.compile(r"\bnon ([a-z]+)\b")
EXCLUDE = re.compile(
    r"\b(?:no|zero|without|free of|free from|avoid(?:ing)?|exclude|excluding|not containing|"
    r"allergic to|can't have|cannot have|can not have)\s+(.+?)"
    rf"(?=$|[.;!?]|\bbut\b|\bwith\b|\bthat\b|\b(?:{DOWN}|{UP})\b|\d)"
)
FINE_CLAUSE = re.compile(r"\bbut\b[^.;!?]*?\b(?:is|are)\s+(?:fine|ok|okay|allowed)\b")
SEPARATOR = re.compile(r"(,|\bor\b|\band\b|\bnor\b|/)")


def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("’", "'").replace("–", "-").replace("—", "-")
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)  # "gluten-free" -> "gluten free", "non-dairy" -> "non dairy"
    return " " + " ".join(text.split()) + " "


def longest_match(words, lexicon):
    """The longest lexicon entry that the word list ends with, as (entry, number of words), or None."""
    for start in range(len(words)):
        candidate = " ".join(words[start:])
        if candidate in lexicon:
            return candidate, len(words) - start
    return None


def to_grams(value, unit, nutrient):
    if unit in ("mg", "milligram", "milligrams"):
        return value / 1000
    return value  # g, % (5% of 100 g is 5 g), kcal and no unit


def parse(text: str) -> ParsedRequest:
    raw = text
    text = normalize(text)
    hard, goals, negated, clarifications, notes, rescued_types = [], {}, [], [], [], []

    def blank(match):
        return " " * (match.end() - match.start())

    def add(constraint):
        if constraint not in hard:
            hard.append(constraint)

    def nutrient_column(word):
        column = NUTRIENT_WORDS[word]
        return "sodium" if column == "salt" else column

    # "no peanuts but almonds are fine": the "but ... fine" clause adds nothing.
    text = FINE_CLAUSE.sub(blank, text)

    for phrase, message in UNSUPPORTED.items():
        pattern = re.compile(rf"\b{re.escape(phrase)}\b")
        if pattern.search(text):
            clarifications.append(f'Ignored "{phrase}": {message}')
            text = pattern.sub(blank, text)

    def limit(cue, number, unit, word):
        nutrient = nutrient_column(word)
        value = to_grams(float(number), unit, nutrient)
        if NUTRIENT_WORDS[word] == "salt":
            value /= 2.5
        add(Constraint("max" if cue in MAX_CUES else "min", nutrient, round(value, 6)))

    for match in LIMIT_BEFORE.finditer(text):
        cue, number, unit, word = match.groups()
        limit(cue, number, unit, word)
    text = LIMIT_BEFORE.sub(blank, text)
    for match in LIMIT_AFTER.finditer(text):
        word, cue, number, unit = match.groups()
        limit(cue, number, unit, word)
    text = LIMIT_AFTER.sub(blank, text)

    def exclude(item):
        """Apply one listed item after a negation cue. Returns False if it isn't something we can exclude."""
        words = [w for w in item.split() if w not in STOPWORDS]
        # "no peanuts cereal": the type word ends the scope and stays a type word.
        while words and (match := longest_match(words, TYPE_WORDS)):
            rescued_types.append(match[0])
            words = words[: -match[1]]
        item = " ".join(words)
        if not item:
            return True
        if item in NUTRIENT_WORDS:
            nutrient = nutrient_column(item)
            label = LABELS.get(nutrient, nutrient)
            if nutrient in CLAIM_LIMITS:
                threshold = CLAIM_LIMITS[nutrient]
                amount = f"{threshold * 1000:g} mg" if nutrient == "sodium" else (
                    f"{threshold:g} kcal" if nutrient == "energy_kcal" else f"{threshold:g} g")
                clarifications.append(f'"No {item}" is a claim, not a limit. Did you mean "under {amount} {label}" '
                                      f'(per 100 g or 100 ml)? Or "less {label}"?')
            else:
                clarifications.append(f'"No {item}" can\'t be checked. Try "less {label}" or a limit.')
            return True
        if item in ALLERGEN_WORDS:
            for allergen in ALLERGEN_WORDS[item]:
                add(Constraint("allergen", allergen))
            if item in AMBIGUITY_NOTES and AMBIGUITY_NOTES[item] not in notes:
                notes.append(AMBIGUITY_NOTES[item])
            negated.append(item)
            return True
        if item in INGREDIENT_WORDS:
            add(Constraint("ingredient", INGREDIENT_WORDS[item]))
            negated.append(item)
            return True
        return False

    def unsupported_exclusion(item):
        negated.append(item)
        clarifications.append(f'Can\'t check for "{item}" yet, so it was not applied (and not searched for).')

    for match in FREE.finditer(text):
        words = match.group(1).split()
        found = longest_match(words, {**ALLERGEN_WORDS, **INGREDIENT_WORDS, **NUTRIENT_WORDS})
        if found:
            exclude(found[0])
        else:
            unsupported_exclusion(words[-1])
    text = FREE.sub(blank, text)

    for match in NON.finditer(text):
        if match.group(1) in ALLERGEN_WORDS:
            exclude(match.group(1))
            text = text[: match.start()] + blank(match) + text[match.end():]

    for match in EXCLUDE.finditer(text):
        span = match.group(1)
        parts = SEPARATOR.split(span)
        items, separators = parts[0::2], [None] + parts[1::2]
        kept_end = match.end()
        for position, (item, separator) in enumerate(zip(items, separators)):
            item = item.strip(" ,")
            if exclude(item):
                continue
            # "no peanuts and crunchy": after "and", an unknown word ends the negation scope.
            if position > 0 and separator == "and":
                offset = match.start(1) + len("".join(parts[: 2 * position]))
                kept_end = offset
                break
            unsupported_exclusion(item)
        text = text[: match.start()] + " " * (kept_end - match.start()) + text[kept_end:]

    for match in GOAL.finditer(text):
        cue, word = match.groups()
        nutrient = nutrient_column(word)
        direction = -1 if re.fullmatch(DOWN, cue) else 1
        if goals.get(nutrient, direction) != direction:
            clarifications.append(f"You asked for both more and less {LABELS.get(nutrient, nutrient)}, "
                                  "so neither was applied.")
            goals[nutrient] = 0
        else:
            goals[nutrient] = direction
    text = GOAL.sub(blank, text)

    words = re.findall(r"[a-z][a-z']*", text)
    type_terms, residual = list(rescued_types), []
    i = 0
    while i < len(words):
        for size in (3, 2, 1):
            phrase = " ".join(words[i: i + size])
            if len(words[i: i + size]) == size and phrase in TYPE_WORDS:
                type_terms.append(phrase)
                i += size
                break
        else:
            word = words[i]
            if word not in STOPWORDS and word not in NUTRIENT_WORDS:
                residual.append(word)
            i += 1
    type_terms = list(dict.fromkeys(type_terms))

    # "nut-free peanut butter": the product type itself contains what was excluded.
    excluded_allergens = {c.target for c in hard if c.kind == "allergen"}
    for term in type_terms + residual:
        if set(ALLERGEN_WORDS.get(term, ())) & excluded_allergens:
            clarifications.append(f'"{term}" contains something you excluded; did you mean a different product?')

    best_type = max(type_terms, key=lambda t: len(t.split()), default=None)
    return ParsedRequest(
        raw=raw,
        type_terms=tuple(type_terms),
        type_category=TYPE_WORDS[best_type] if best_type else None,
        residual_terms=tuple(dict.fromkeys(residual)),
        hard=tuple(hard),
        goals=tuple(NutrientGoal(n, d) for n, d in goals.items() if d),
        negated_terms=tuple(dict.fromkeys(negated)),
        clarifications=tuple(dict.fromkeys(clarifications)),
        notes=tuple(notes),
    )


def query_text(request: ParsedRequest, category_name: str = "", generic_name: str = "",
               keep_negated: bool = False) -> str:
    """The text the retrievers search for (docs/05 section 6). Built from the parse, never the raw request."""
    if request.type_terms:
        parts = [*request.type_terms, *request.residual_terms]
    else:
        parts = [category_name, generic_name, *request.residual_terms]
    if keep_negated:  # only for the negation experiment: what a plain keyword engine would see
        parts += list(request.negated_terms)
    return " ".join(p for p in parts if p).strip()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(json.dumps(asdict(parse(sys.argv[1])), indent=2))
