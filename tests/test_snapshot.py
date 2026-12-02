"""The frozen data copy: packing, fetching and checking, on a few small files in a temporary folder."""

import json

import pytest

from foodswap import data


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A repository root with a small data/ folder holding one file of each part of the copy."""
    root = tmp_path / "repo"
    files = {"corpus/products.parquet": b"products", "corpus/build.json": json.dumps({"products": 2}).encode(),
             "index/products/dense.npy": b"vectors", "raw/taxonomies/categories.json": b"{}",
             "model/bge-small-en-v1.5/config.json": b"{}", "raw/food.parquet": b"the 8 GB dump, never shipped"}
    for name, content in files.items():
        path = root / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (root / "data" / "raw" / "MANIFEST.json").write_text(json.dumps(
        {"dataset": "openfoodfacts/product-database", "revision": "abc", "sha256": "def", "checked": "2026-11-14"}))
    for name, value in {"ROOT": root, "DATA_DIR": root / "data", "RAW_DIR": root / "data" / "raw",
                        "CORPUS_DIR": root / "data" / "corpus", "MODEL_DIR": root / "data" / "model" / "bge-small-en-v1.5",
                        "SNAPSHOT": root / "data-snapshot.json", "INSTALLED": root / "data" / "SNAPSHOT.json"}.items():
        monkeypatch.setattr(data, name, value)
    monkeypatch.setattr(data, "git_commit", lambda: "abc123")
    return root


def test_pack_lists_every_file_with_its_checksum_and_leaves_the_dump_out(folder):
    data.pack("v9")
    snapshot = json.loads((folder / "data-snapshot.json").read_text())
    assert snapshot["version"] == "v9" and snapshot["products"] == 2
    assert snapshot["url"].endswith("/data-v9/foodswap-data-v9.tar.gz")
    assert set(snapshot["files"]) == {"corpus/products.parquet", "corpus/build.json", "index/products/dense.npy",
                                      "raw/taxonomies/categories.json", "model/bge-small-en-v1.5/config.json"}
    assert (folder / "dist" / "foodswap-data-v9.tar.gz").exists()
    assert data.snapshot_problem() is None and data.problems() == []


def test_a_changed_or_missing_file_is_caught(folder):
    data.pack("v9")
    (folder / "data" / "index" / "products" / "dense.npy").write_bytes(b"VECTORS")  # same size, other content
    assert data.problems(full=False) == []  # the quick check only looks at sizes...
    assert data.problems() == ["wrong checksum index/products/dense.npy"]  # ...the full check catches it
    (folder / "data" / "corpus" / "products.parquet").unlink()
    assert "missing corpus/products.parquet" in data.problems(full=False)
    assert "isn't the frozen copy v9" in data.snapshot_problem()
    with pytest.raises(SystemExit):
        data.installed_version()


def test_fetch_downloads_checks_and_installs_the_copy(folder, monkeypatch):
    data.pack("v9")
    snapshot = json.loads((folder / "data-snapshot.json").read_text())
    archive = folder / "dist" / "foodswap-data-v9.tar.gz"
    snapshot["url"] = archive.as_uri()  # stands in for the GitHub release
    (folder / "data-snapshot.json").write_text(json.dumps(snapshot))
    for part in ["corpus", "index", "model"]:  # a friend's laptop: no data yet
        for path in sorted((folder / "data" / part).rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
    (folder / "data" / "SNAPSHOT.json").unlink()
    data.fetch()
    assert data.snapshot_problem() is None
    assert (folder / "data" / "index" / "products" / "dense.npy").read_bytes() == b"vectors"
    assert data.installed_version() == "v9"


def test_a_corrupted_download_is_refused(folder):
    data.pack("v9")
    snapshot = json.loads((folder / "data-snapshot.json").read_text())
    archive = folder / "dist" / "foodswap-data-v9.tar.gz"
    archive.write_bytes(archive.read_bytes()[:-10])
    snapshot["url"] = archive.as_uri()
    (folder / "data-snapshot.json").write_text(json.dumps(snapshot))
    with pytest.raises(SystemExit, match="doesn't match"):
        data.fetch()
