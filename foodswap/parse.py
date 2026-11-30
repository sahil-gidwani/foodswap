"""Turn a request like "a similar cereal with less sugar, more protein and no peanuts" into a ParsedRequest.

Rule based. Excluded words never reach the search query. Anything the rules can't map to a
supported constraint becomes a clarification; nothing is silently dropped.
"""

import re

from foodswap.schema import Constraint, NutrientGoal, ParsedRequest

# Words for allergens, each mapping to one or more allergens in allergens.ALLERGENS.
# Ambiguous words map to every allergen they could mean.
ALLERGEN_WORDS = {
    "milk": ["milk"], "dairy": ["milk"], "lactose": ["milk"],
    "egg": ["eggs"], "eggs": ["eggs"],
    "fish": ["fish"],
    "crustacean": ["crustaceans"], "crustaceans": ["crustaceans"], "shrimp": ["crustaceans"],
    "mollusc": ["molluscs"], "molluscs": ["molluscs"], "mollusk": ["molluscs"], "mollusks": ["molluscs"],
    "shellfish": ["crustaceans", "molluscs"],
    "tree nut": ["tree_nuts"], "tree nuts": ["tree_nuts"],
    "nut": ["peanuts", "tree_nuts"], "nuts": ["peanuts", "tree_nuts"],
    "peanut": ["peanuts"], "peanuts": ["peanuts"],
    "wheat": ["wheat"], "gluten": ["gluten"],
    "soy": ["soybeans"], "soya": ["soybeans"], "soybean": ["soybeans"], "soybeans": ["soybeans"],
    "sesame": ["sesame"],
}

# Ingredients we can exclude besides allergens (see constraints.INGREDIENTS).
INGREDIENT_WORDS = {
    "palm oil": "palm oil",
    "high fructose corn syrup": "high fructose corn syrup", "hfcs": "high fructose corn syrup",
    "gelatin": "gelatin", "gelatine": "gelatin",
    "aspartame": "aspartame", "sucralose": "sucralose",
    "artificial sweetener": "artificial sweeteners", "artificial sweeteners": "artificial sweeteners",
    "carrageenan": "carrageenan",
}

# Nutrient words, mapped to the columns the live data has. Values are grams per 100 g or 100 ml,
# except energy_kcal.
NUTRIENT_WORDS = {
    "saturated fat": "saturated_fat", "sat fat": "saturated_fat", "saturated fats": "saturated_fat",
    "sugar": "sugars", "sugars": "sugars",
    "protein": "proteins", "proteins": "proteins",
    "fiber": "fiber", "fibre": "fiber",
    "sodium": "sodium", "salt": "salt",
    "calories": "energy_kcal", "calorie": "energy_kcal", "kcal": "energy_kcal", "energy": "energy_kcal",
    "fat": None, "fats": None, "carbs": None, "carbohydrates": None,  # not in the live data
}
TYPE_WORDS = {
    "cereal": "en:breakfast-cereals", "cereals": "en:breakfast-cereals",
    "yogurt": "en:yogurts", "yogurts": "en:yogurts", "yoghurt": "en:yogurts", "yoghurts": "en:yogurts",
    "snack": "en:snacks", "snacks": "en:snacks", "chips": "en:snacks",
    "drink": "en:beverages", "drinks": "en:beverages", "beverage": "en:beverages",
    "beverages": "en:beverages", "soda": "en:beverages", "juice": "en:beverages",
}
UNSUPPORTED = ["healthier", "healthy", "vegan", "keto", "organic", "cheaper", "cheap", "per serving",
               "natural", "clean"]

# "No sugar", "zero sugar", "sugar-free": a strict limit per 100 g (or 100 ml), using the EU
# thresholds for "free" claims (Regulation 1924/2006), plus a preference for the lowest values.
FREE_LIMITS = {"sugars": 0.5, "sodium": 0.005, "saturated_fat": 0.1, "energy_kcal": 4}
STOPWORDS = set("""a an the i im i'm want need looking for like similar something some one to of in on with
and or but that is it this which please find me give show any also alternative alternatives substitute
substitutes instead option options product products version kind type than""".split())

DOWN = "less|lower|low|reduced|fewer|lighter|cut down on"
UP = "more|higher|high|extra|rich in|packed with|added"
NUTRIENT = "|".join(sorted((re.escape(w) for w in NUTRIENT_WORDS), key=len, reverse=True))
NUMBER = r"(\d+(?:\.\d+)?)\s*(mg|g|grams?|kcal|calories)?"

LIMIT = re.compile(
    rf"\b(under|less than|below|at most|no more than|max(?:imum)?|up to|at least|over|more than|min(?:imum)?)\s+"
    rf"{NUMBER}\s*(?:of\s+)?({NUTRIENT})\b"
)
GOAL = re.compile(rf"\b({DOWN}|{UP})[\s-]+(?:in\s+)?({NUTRIENT})\b")
FREE_FROM = re.compile(r"\b([a-z]+(?: [a-z]+)?)[\s-]free\b")
EXCLUDE = re.compile(
    r"\b(?:no|zero|without|free (?:of|from)|avoid(?:ing)?|exclude|excluding|not containing|allergic to|"
    r"can't have|cannot have|non)[\s-]+(.+?)(?=$|[.;!?]|\bbut\b|\bwith\b|\bthat\b|"
    rf"\b(?:{DOWN}|{UP})\b|\d)"
)
LIST_SPLIT = re.compile(r",|\bor\b|\band\b|\bnor\b|/")


def parse(text: str) -> ParsedRequest:
    raw = text
    text = " " + text.lower().replace("’", "'") + " "
    hard, goals, negated, clarifications = [], {}, [], []

    def blank(match):
        return " " * (match.end() - match.start())

    for phrase in UNSUPPORTED:
        if re.search(rf"\b{re.escape(phrase)}\b", text.replace("-", " ")):
            clarifications.append(f'"{phrase}" is not something FoodSwap can check. '
                                  "Try a nutrient goal such as \"less sugar\" or an exclusion such as \"no milk\".")
            text = re.sub(rf"\b{re.escape(phrase).replace(' ', '[ -]')}\b", " ", text)

    for match in LIMIT.finditer(text):
        cue, number, unit, word = match.groups()
        nutrient = NUTRIENT_WORDS[word]
        if nutrient is None:
            clarifications.append(f'"{word}" values are not available from the live data, so that limit was not applied.')
            continue
        value = float(number)
        if unit == "mg":
            value /= 1000
        if nutrient == "salt":
            nutrient, value = "sodium", value / 2.5
        kind = "max" if cue in ("under", "less than", "below", "at most", "no more than", "max", "maximum", "up to") else "min"
        hard.append(Constraint(kind, nutrient, round(value, 4)))
    text = LIMIT.sub(blank, text)

    def exclude(item):
        # "no salt and no peanuts" splits into "salt" and "no peanuts": drop the repeated cue.
        item = re.sub(r"^(?:(?:no|zero|without|non|not|any|avoid)[\s-]+)+", "", item.strip())
        item = " ".join(w for w in item.split() if w not in STOPWORDS and w not in TYPE_WORDS)
        if not item:
            return
        if item in NUTRIENT_WORDS:
            nutrient = NUTRIENT_WORDS[item]
            nutrient = "sodium" if nutrient == "salt" else nutrient
            if nutrient in FREE_LIMITS:
                hard.append(Constraint("max", nutrient, FREE_LIMITS[nutrient]))
                goals.setdefault(nutrient, -1)
            else:
                clarifications.append(f'"No {item}" can\'t be checked with the live data. '
                                      'Try "less ..." or a limit such as "under 5 g ...".')
            return
        if item in ALLERGEN_WORDS:
            for allergen in ALLERGEN_WORDS[item]:
                if not any(c.kind == "allergen" and c.target == allergen for c in hard):
                    hard.append(Constraint("allergen", allergen))
            negated.append(item)
        elif item in INGREDIENT_WORDS:
            hard.append(Constraint("ingredient", INGREDIENT_WORDS[item]))
            negated.append(item)
        else:
            negated.append(item)
            clarifications.append(f'FoodSwap can\'t check for "{item}" yet, so it was not applied and not searched for.')

    for match in FREE_FROM.finditer(text):
        words = match.group(1).split()
        # "peanut free" or "tree nut free": keep the longest known ending.
        for start in range(len(words)):
            candidate = " ".join(words[start:])
            if candidate in ALLERGEN_WORDS or candidate in INGREDIENT_WORDS or start == len(words) - 1:
                exclude(candidate)
                break
    text = FREE_FROM.sub(blank, text)

    for match in EXCLUDE.finditer(text):
        for item in LIST_SPLIT.split(match.group(1)):
            exclude(item.strip(" ,"))
    text = EXCLUDE.sub(blank, text)

    for match in GOAL.finditer(text):
        cue, word = match.groups()
        nutrient = NUTRIENT_WORDS[word]
        if nutrient is None:
            clarifications.append(f'"{word}" values are not available from the live data, so that preference was not applied.')
            continue
        nutrient = "sodium" if nutrient == "salt" else nutrient
        direction = -1 if re.fullmatch(DOWN, cue) else 1
        if goals.get(nutrient, direction) != direction:
            clarifications.append(f"You asked for both more and less {word}, so neither was applied.")
            goals[nutrient] = 0
        else:
            goals[nutrient] = direction
    text = GOAL.sub(blank, text)

    words = re.findall(r"[a-z][a-z']*", text)
    type_terms = tuple(w for w in words if w in TYPE_WORDS)
    residual = tuple(w for w in words if w not in TYPE_WORDS and w not in STOPWORDS and w not in NUTRIENT_WORDS)

    return ParsedRequest(
        raw=raw,
        type_terms=type_terms,
        type_category=TYPE_WORDS[type_terms[0]] if type_terms else None,
        residual_terms=residual,
        hard=tuple(hard),
        goals=tuple(NutrientGoal(n, d) for n, d in goals.items() if d),
        negated_terms=tuple(dict.fromkeys(negated)),
        clarifications=tuple(dict.fromkeys(clarifications)),
    )
