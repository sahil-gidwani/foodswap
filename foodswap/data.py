"""The data everyone uses: one frozen copy, downloaded and checked, so every laptop, the demo and the
evaluation run on exactly the same products.

    python -m foodswap.data fetch       # download the frozen copy named in data-snapshot.json and check it
    python -m foodswap.data verify      # check every installed file against data-snapshot.json

How the frozen copy was made, for anyone who wants to rebuild it from Open Food Facts:

    python -m foodswap.data download    # the 8 GB dump and the taxonomies, then a completeness check
    python -m foodswap.data build       # data/corpus/products.parquet: the cleaned US products
    python -m foodswap.search build     # the search indexes and embeddings (about 18 minutes)
    python -m foodswap.data pack VERSION   # the archive to upload, and data-snapshot.json
"""

import datetime
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from foodswap import allergens

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PARQUET = RAW_DIR / "food.parquet"
TAXONOMY_DIR = RAW_DIR / "taxonomies"
CORPUS_DIR = DATA_DIR / "corpus"

# The embedding model, pinned to one version and shipped inside the frozen copy.
MODEL = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
MODEL_DIR = DATA_DIR / "model" / "bge-small-en-v1.5"

# The frozen copy: what it holds, where it lives, and the checksums that prove a copy is the right one.
SNAPSHOT = ROOT / "data-snapshot.json"  # committed with the code
INSTALLED = DATA_DIR / "SNAPSHOT.json"  # written when a copy is installed
SNAPSHOT_PARTS = ["corpus/products.parquet", "corpus/build.json", "index/products", "raw/taxonomies", "model"]
RELEASE_URL = "https://github.com/sahil-gidwani/foodswap/releases/download/data-{version}/foodswap-data-{version}.tar.gz"

DATASET = "openfoodfacts/product-database"
# The build checks tags against the first four; "additives" gives E-numbers their names ("E428 - Gelatine").
TAXONOMIES = ["categories", "ingredients", "allergens", "labels", "additives"]
TAG_TAXONOMIES = ["categories", "ingredients", "allergens", "labels"]
TAXONOMY_URL = "https://static.openfoodfacts.org/data/taxonomies/{}.json"
USER_AGENT = "FoodSwap/0.1 (university course project)"

# Past exports have been truncated, so refuse anything much smaller than expected.
MIN_ROWS = 4_800_000
MIN_US_ROWS = 950_000

# Every nutrient in the dump becomes a column (dashes become underscores), with these exceptions:
# entries that are scores, estimates or duplicates rather than nutrients, and names used by
# under 1% of products, which are mostly one-off typos like "es-l-glutamine".
# Values are per 100 g, or per 100 ml for drinks; masses are in grams.
NOT_NUTRIENTS = {
    "energy",  # the same as energy-kcal, in kJ
    "energy-kj",
    "salt",  # always sodium x 2.5
    "nova-group",
    "nutrition-score-fr",
    "fruits-vegetables-nuts",
    "fruits-vegetables-legumes",
    "fruits-vegetables-nuts-estimate-from-ingredients",
    "fruits-vegetables-legumes-estimate-from-ingredients",
}
MIN_NUTRIENT_SHARE = 0.01

# The headline numbers on a label. They must be plausible, and they identify one product sold in several pack sizes.
LABEL_NUTRIENTS = ["energy_kcal", "fat", "saturated_fat", "carbohydrates", "sugars", "fiber", "proteins", "sodium"]

# Nutrition values outside these bounds can only be data-entry mistakes.
MAX_GRAMS = 105  # a little over 100 g, because labels round (corn syrup: 103 g carbohydrate)
MAX_KCAL = 900

# Only compare within a category once it holds this many distinct products.
MIN_CATEGORY_FAMILIES = 30

# Pack sizes, removed from names so different sizes of one product match.
SIZE_WORDS = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:fl\.?\s*oz|oz|ounces?|lbs?|kg|g|ml|l|ct|count|pk|pack)\b"
    r"|\b(?:family|value|party|snack|king|share)\s+size\b"
)


def download():
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    if not PARQUET.exists():
        from huggingface_hub import HfApi, hf_hub_download

        revision = HfApi().dataset_info(DATASET).sha
        print(f"Downloading food.parquet (about 8 GB) at revision {revision}")
        hf_hub_download(DATASET, "food.parquet", repo_type="dataset", revision=revision, local_dir=RAW_DIR)
        (RAW_DIR / "REVISION").write_text(revision + "\n", encoding="utf-8")

    TAXONOMY_DIR.mkdir(exist_ok=True)
    for name in TAXONOMIES:
        path = TAXONOMY_DIR / f"{name}.json"
        if not path.exists():
            request = urllib.request.Request(TAXONOMY_URL.format(name), headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=120) as response:
                path.write_bytes(response.read())

    write_manifest()


def write_manifest():
    """Record what we downloaded so every result can be traced back to this snapshot."""
    con = duckdb.connect()
    source = f"read_parquet('{PARQUET}')"
    rows = con.execute(f"SELECT count(*) FROM {source}").fetchone()[0]
    us_rows = con.execute(
        f"SELECT count(*) FROM {source} WHERE list_contains(countries_tags, 'en:united-states')"
    ).fetchone()[0]

    revision_file = RAW_DIR / "REVISION"
    manifest = {
        "dataset": DATASET,
        "revision": revision_file.read_text(encoding="utf-8").strip() if revision_file.exists() else None,
        "sha256": sha256(PARQUET),
        "rows": rows,
        "us_rows": us_rows,
        "checked": datetime.date.today().isoformat(),
    }
    (RAW_DIR / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))

    if rows < MIN_ROWS or us_rows < MIN_US_ROWS:
        sys.exit(f"The dump looks truncated ({rows:,} rows, {us_rows:,} US rows). Don't build on it.")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 24):
            digest.update(block)
    return digest.hexdigest()


def build():
    """Turn the raw dump into one clean row per US product, counting what each check removes."""
    categories = load_taxonomy("categories")
    known = {name: set(load_taxonomy(name)) for name in TAG_TAXONOMIES}
    funnel = {}

    df, nutrients, funnel["us_products"], funnel["english_name"] = read_us_products()

    # Keep only tags the taxonomies know; the rest are typos or free text in other languages.
    for column, taxonomy in [
        ("categories", "categories"),
        ("ingredient_tags", "ingredients"),
        ("allergen_tags", "allergens"),
        ("trace_tags", "allergens"),
        ("label_tags", "labels"),
    ]:
        df[column] = df[column].map(lambda tags, k=known[taxonomy]: [t for t in tags if t in k])

    df = df[df.categories.map(len) > 0]
    funnel["has_category"] = len(df)

    df = df[~df.has_quality_error]
    funnel["no_quality_errors"] = len(df)

    limits = pd.Series(MAX_GRAMS, index=nutrients)
    limits["energy_kcal"] = MAX_KCAL
    impossible = (df[nutrients] < 0) | (df[nutrients] > limits)
    # An impossible headline number means the record can't be trusted; an impossible
    # minor value (say, water or a vitamin) is just dropped.
    df = df[~impossible[LABEL_NUTRIENTS].any(axis=1)].copy()
    df[nutrients] = df[nutrients].mask(impossible.loc[df.index])
    funnel["plausible_nutrition"] = len(df)

    df["nutriscore_grade"] = df.nutriscore_grade.where(df.nutriscore_grade.isin(list("abcde")))

    is_drink = df.categories.map(lambda tags: "en:beverages" in tags)
    df["basis"] = np.where(
        df.quantity_unit.isin(["g", "ml"]), df.quantity_unit, np.where(is_drink, "ml", "g")
    )

    df = df.sort_values("code").reset_index(drop=True)
    df["family_id"] = family_ids(df)

    depth = category_depths(categories)
    df["category"] = df.categories.map(lambda tags: max(tags, key=lambda t: (depth.get(t, 0), t)))
    df["comparison_category"] = comparison_categories(df, depth)
    allergen_columns = allergens.add_verdicts(df, load_taxonomy("ingredients"))

    columns = [
        "code", "name", "brand", "generic_name", "ingredients_text",
        "category", "comparison_category", "categories",
        "ingredient_tags", "allergen_tags", "trace_tags", "label_tags", "analysis_tags",
        "ingredients_n", "unknown_ingredients_n", *nutrients, "basis",
        "nutriscore_grade", "nova_group", "scans", "last_modified_t", "family_id", *allergen_columns,
    ]
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    df[columns].to_parquet(CORPUS_DIR / "products.parquet", index=False)

    summary = {
        "funnel": funnel,
        "products": len(df),
        "families": int(df.family_id.nunique()),
        "allergen_verdicts": {
            name: {v.name.lower(): int((df[f"allergen_{name}"] == v).sum()) for v in allergens.Verdict}
            for name in allergens.ALLERGENS
        },
        "nutrients": nutrients,
        "with_english_ingredients": int(df.ingredients_text.notna().sum()),
        "source_sha256": json.loads((RAW_DIR / "MANIFEST.json").read_text(encoding="utf-8"))["sha256"],
        "built": datetime.date.today().isoformat(),
    }
    (CORPUS_DIR / "build.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


def read_us_products():
    """US products with an English main language and name, flattened to plain columns, plus the nutrient column names."""
    con = duckdb.connect()
    con.execute("""
        CREATE MACRO english(texts) AS coalesce(
            list_filter(texts, lambda x: x.lang = 'en' AND trim(x."text") <> '')[1]."text",
            list_filter(texts, lambda x: x.lang = 'main' AND trim(x."text") <> '')[1]."text")
    """)
    con.execute("""CREATE MACRO nutrient(values, n) AS list_filter(values, lambda x: x."name" = n)[1]."100g" """)

    con.execute(f"""
        CREATE TEMP TABLE us AS
        SELECT
            code,
            lang = 'en' AND english(product_name) IS NOT NULL AS is_english,
            english(product_name) AS name,
            nullif(trim(split_part(brands, ',', 1)), '') AS brand,
            english(generic_name) AS generic_name,
            english(ingredients_text) AS ingredients_text,
            categories_tags AS categories,
            ingredients_tags AS ingredient_tags,
            allergens_tags AS allergen_tags,
            traces_tags AS trace_tags,
            labels_tags AS label_tags,
            ingredients_analysis_tags AS analysis_tags,
            ingredients_n,
            unknown_ingredients_n,
            nutriments,
            product_quantity_unit AS quantity_unit,
            nutriscore_grade,
            nova_group,
            coalesce(unique_scans_n, 0) AS scans,
            last_modified_t,
            len(data_quality_errors_tags) > 0 AS has_quality_error
        FROM read_parquet('{PARQUET}')
        WHERE list_contains(countries_tags, 'en:united-states') AND NOT coalesce(obsolete, false)
    """)
    total = con.execute("SELECT count(*) FROM us").fetchone()[0]
    english = con.execute("SELECT count(*) FROM us WHERE is_english").fetchone()[0]
    con.execute("CREATE TEMP TABLE kept AS SELECT * EXCLUDE (is_english) FROM us WHERE is_english AND len(categories) > 0")

    kept = con.execute("SELECT count(*) FROM kept").fetchone()[0]
    names = con.execute("""
        SELECT x."name" FROM (SELECT unnest(nutriments) AS x FROM kept)
        WHERE x."100g" IS NOT NULL GROUP BY 1 HAVING count(*) >= ? ORDER BY count(*) DESC
    """, [kept * MIN_NUTRIENT_SHARE]).fetchall()
    names = [n for (n,) in names if n not in NOT_NUTRIENTS]
    nutrients = [n.replace("-", "_") for n in names]
    columns = ", ".join(f"nutrient(nutriments, '{n}') AS {c}" for n, c in zip(names, nutrients))
    df = con.execute(f"SELECT * EXCLUDE (nutriments), {columns} FROM kept").df()

    for column in ["categories", "ingredient_tags", "allergen_tags", "trace_tags", "label_tags", "analysis_tags"]:
        df[column] = df[column].map(lambda tags: list(tags) if isinstance(tags, (list, np.ndarray)) else [])
    df["has_quality_error"] = df.has_quality_error.fillna(False).astype(bool)
    return df, nutrients, total, english


def family_ids(df):
    """Same brand, same name apart from pack size, same nutrition: one product sold in several sizes.

    Names are compared as a set of words, ignoring order and plurals, because the same product is often
    entered twice with the words rearranged: Quaker "Chewy Granola Bars, Chocolate Chip" (0030000311752)
    and "Chewy Chocolate Chip Granola Bar" (03050808) have identical nutrition and ingredients. Different
    flavours keep different words ("strawberry" vs "blueberry"), so they stay apart.
    """
    brand = df.brand.map(normalize)
    name = df.name.map(name_words)
    values = df[LABEL_NUTRIENTS].to_numpy(dtype=float)
    nutrition = [",".join("" if np.isnan(v) else f"{v:.1f}" for v in row) for row in values]
    key = brand + "|" + name + "|" + pd.Series(nutrition, index=df.index)

    # Without a brand, "Extra Virgin Olive Oil" with olive oil's nutrition could be any of dozens
    # of products, so unbranded products stay on their own.
    unbranded = brand == ""
    key[unbranded] = "code:" + df.code[unbranded]
    return pd.factorize(key)[0]


def normalize(text):
    text = SIZE_WORDS.sub(" ", text.lower() if isinstance(text, str) else "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def singular(word):
    """Crude plural stripping, enough to match "bars" with "bar" and "chips" with "chip"."""
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def name_words(text):
    """A product name as a sorted set of singular words, without pack sizes."""
    return " ".join(sorted({singular(w) for w in normalize(text).split()}))


def identity(product):
    """What decides whether two records are the same product: brand, name, ingredients, label numbers."""
    values = []
    for nutrient in LABEL_NUTRIENTS:
        value = product.get(nutrient)
        values.append(None if value is None or value != value else round(float(value), 1))
    tags = product.get("ingredient_tags")
    return (frozenset(name_words(product.get("brand")).split()), frozenset(name_words(product.get("name")).split()),
            frozenset(tags) if tags is not None and not isinstance(tags, float) else frozenset(), tuple(values))


def same_product(a, b):
    """Are two records (as identity() tuples) one product entered twice, rather than two products?

    Records of one product often differ in the nutrition numbers (entered per serving, rounded
    differently) and in the name ("Cheerios", "Cheerios Cereal"), so families miss them. Here:
    the same brand (or one record's brand is a word of the other's name, like "Cheerios" by General
    Mills), and the same name. A name with extra words counts only if the ingredient list is identical,
    so "Honey Nut Cheerios" stays a different product; a one-letter typo ("Cherrios") counts only if
    the label numbers are identical. Unbranded records are never matched.
    """
    brand_a, name_a, tags_a, numbers_a = a
    brand_b, name_b, tags_b, numbers_b = b
    if not brand_a or not brand_b or not name_a or not name_b:
        return False
    if not (brand_a == brand_b or brand_a <= name_b | brand_b or brand_b <= name_a | brand_a):
        return False
    if name_a == name_b:
        return True
    if (name_a <= name_b or name_b <= name_a) and tags_a and tags_a == tags_b:
        return True
    if len(name_a) == len(name_b) and numbers_a == numbers_b and any(v is not None for v in numbers_a):
        return difflib.SequenceMatcher(None, " ".join(sorted(name_a)), " ".join(sorted(name_b))).ratio() >= 0.8
    return False


def category_depths(categories):
    """How far each category sits below the top of the hierarchy (longest path, since nodes can have several parents)."""
    depths = {}

    def depth(node, visiting=()):
        if node not in depths:
            parents = [p for p in categories[node].get("parents", []) if p in categories and p not in visiting]
            depths[node] = 1 + max((depth(p, (*visiting, node)) for p in parents), default=-1)
        return depths[node]

    for node in categories:
        depth(node)
    return depths


def comparison_categories(df, depth):
    """The most specific category of each product that still holds enough products to compare against."""
    exploded = df[["family_id", "categories"]].explode("categories")
    families = exploded.groupby("categories").family_id.nunique().to_dict()

    def choose(tags):
        big_enough = [t for t in tags if families[t] >= MIN_CATEGORY_FAMILIES]
        if big_enough:
            return max(big_enough, key=lambda t: (depth.get(t, 0), t))
        return max(tags, key=lambda t: (families[t], t))

    return df.categories.map(choose)


def load_taxonomy(name):
    return json.loads((TAXONOMY_DIR / f"{name}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the frozen copy

def snapshot_files():
    """Every file in the frozen copy, as paths relative to data/, in a fixed order."""
    files = []
    for part in SNAPSHOT_PARTS:
        path = DATA_DIR / part
        if path.is_dir():
            files += [f for f in path.rglob("*") if f.is_file() and not f.name.startswith(".")]
        elif path.exists():
            files.append(path)
    return sorted(f.relative_to(DATA_DIR).as_posix() for f in files)


def copy_model():
    """Copy the pinned embedding model from the Hugging Face cache into data/model, so it ships with the data."""
    if MODEL_DIR.exists():
        return
    from huggingface_hub import scan_cache_dir

    for repo in scan_cache_dir().repos:
        for revision in repo.revisions if repo.repo_id == MODEL else ():
            if revision.commit_hash == MODEL_REVISION:
                shutil.copytree(revision.snapshot_path, MODEL_DIR)
                return
    sys.exit(f"{MODEL} at {MODEL_REVISION} isn't in the Hugging Face cache. Run `python -m foodswap.search build` once "
             "online so it is downloaded.")


def git_commit():
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return commit + (" (with uncommitted changes)" if dirty else "")
    except OSError:
        return None


def pack(version):
    """Build the archive to upload, and data-snapshot.json, which names it and holds every file's checksum."""
    copy_model()
    files = {name: {"sha256": sha256(DATA_DIR / name), "bytes": (DATA_DIR / name).stat().st_size}
             for name in snapshot_files()}
    archive = ROOT / "dist" / f"foodswap-data-{version}.tar.gz"
    archive.parent.mkdir(exist_ok=True)
    with tarfile.open(archive, "w:gz") as tar:
        for name in files:
            tar.add(DATA_DIR / name, arcname=name)
    raw = json.loads((RAW_DIR / "MANIFEST.json").read_text(encoding="utf-8"))
    build = json.loads((CORPUS_DIR / "build.json").read_text(encoding="utf-8"))
    snapshot = {
        "version": version,
        "url": RELEASE_URL.format(version=version),
        "archive_sha256": sha256(archive),
        "archive_bytes": archive.stat().st_size,
        "products": build["products"],
        "source": {"dataset": raw["dataset"], "revision": raw["revision"], "sha256": raw["sha256"],
                   "downloaded": raw["checked"]},
        "model": {"name": MODEL, "revision": MODEL_REVISION},
        "built_with_code": git_commit(),
        "packed": datetime.date.today().isoformat(),
        "files": files,
    }
    SNAPSHOT.write_text(json.dumps(snapshot, indent=1) + "\n", encoding="utf-8")
    INSTALLED.write_text(json.dumps({"version": version}) + "\n", encoding="utf-8")
    print(f"wrote {archive} ({archive.stat().st_size / 1e6:.0f} MB, {len(files)} files) and {SNAPSHOT.name}")


def fetch():
    """Download the frozen copy named in data-snapshot.json, check it and install it into data/."""
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    archive = DATA_DIR / "download" / snapshot["url"].rsplit("/", 1)[-1]
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists() or sha256(archive) != snapshot["archive_sha256"]:
        print(f"Downloading {snapshot['url']} ({snapshot['archive_bytes'] / 1e6:.0f} MB)")
        partial = archive.with_suffix(".part")
        request = urllib.request.Request(snapshot["url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=120) as response, open(partial, "wb") as out:
            shutil.copyfileobj(response, out, length=1 << 20)
        partial.replace(archive)
    if sha256(archive) != snapshot["archive_sha256"]:
        sys.exit("The download doesn't match data-snapshot.json. Delete data/download and run fetch again.")
    with tarfile.open(archive) as tar:
        tar.extractall(DATA_DIR, filter="data")
    INSTALLED.write_text(json.dumps({"version": snapshot["version"]}) + "\n", encoding="utf-8")
    verify()
    archive.unlink()  # installed and checked; the 400 MB archive isn't needed any more


def problems(full=True):
    """What differs between the installed data and data-snapshot.json: missing files, wrong sizes, wrong checksums."""
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    found = []
    for name, expected in snapshot["files"].items():
        path = DATA_DIR / name
        if not path.exists():
            found.append(f"missing {name}")
        elif path.stat().st_size != expected["bytes"]:
            found.append(f"wrong size {name}")
        elif full and sha256(path) != expected["sha256"]:
            found.append(f"wrong checksum {name}")
    return found


def snapshot_problem():
    """None when the installed data is the frozen copy named in data-snapshot.json (every file's size checked),
    otherwise what is wrong, in words."""
    if not SNAPSHOT.exists():
        return "data-snapshot.json is missing from the repository."
    version = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["version"]
    stamp = json.loads(INSTALLED.read_text(encoding="utf-8")) if INSTALLED.exists() else {}
    if stamp.get("version") != version or problems(full=False):
        return f"The data on this computer isn't the frozen copy {version}."
    return None


def installed_version():
    """The installed frozen copy's version; exits with what to do if the data isn't that copy."""
    problem = snapshot_problem()
    if problem:
        sys.exit(f"{problem} Run: python -m foodswap.data fetch")
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["version"]


def verify():
    found = problems(full=True)
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if found:
        sys.exit("\n".join(found[:20]) + f"\n{len(found)} problems. Run: python -m foodswap.data fetch")
    print(f"data is the frozen copy {snapshot['version']}: {len(snapshot['files'])} files, every checksum matches")


COMMANDS = {"download": download, "build": build, "fetch": fetch, "verify": verify}

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "pack":
        pack(sys.argv[2])
    elif len(sys.argv) == 2 and sys.argv[1] in COMMANDS:
        COMMANDS[sys.argv[1]]()
    else:
        sys.exit(__doc__)
