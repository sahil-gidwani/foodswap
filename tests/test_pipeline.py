"""The pipeline on hand built records (offline), and on every saved evaluation snapshot."""

import json
from pathlib import Path

import pytest
from conftest import FakeService

from foodswap import off
from foodswap.constraints import check
from foodswap.pipeline import SYSTEMS, Engine

REQUESTS = [
    "a similar cereal with less sugar, more protein, and no peanuts",
    "no nuts, under 10 g sugar",
    "high fiber, without palm oil",
    "no sugar",
    "",
]
SNAPSHOTS = sorted((Path(__file__).parent.parent / "eval" / "snapshots").glob("*/*.json"))


def results(engine, text, system):
    return engine.recommend("100", text, system)


@pytest.mark.parametrize("text", REQUESTS)
@pytest.mark.parametrize("system", ["B2", "P2", "NEG"])
def test_filtered_systems_return_only_products_that_pass_everything(fake, text, system):
    rec = results(Engine(fake), text, system)
    if len(rec.results):
        assert check(rec.results, rec.request).eligible.all()


def test_reference_and_its_family_are_never_returned(fake):
    for system in SYSTEMS:
        codes = set(results(Engine(fake), "less sugar", system).results.code)
        assert not codes & {"100", "107"}, system


def test_unknown_records_are_left_out_and_reported(fake):
    rec = results(Engine(fake), "no peanuts", "P2")
    assert "103" not in set(rec.results.code)
    reasons = dict(zip(rec.excluded.code, rec.excluded.reason))
    assert reasons["103"].startswith("unknown peanuts")
    assert reasons["102"].startswith("fails peanuts")


def test_u1_lets_unknown_records_through(fake):
    engine = Engine(fake)
    assert results(engine, "no peanuts", "U1").eligible > results(engine, "no peanuts", "P2").eligible


def test_less_sugar_moves_sugar_down(fake):
    rec = results(Engine(fake), "less sugar", "P2")
    assert rec.results.sugars.iloc[0] < rec.reference["sugars"]


def test_b3_asks_the_service_to_filter_exclusions(fake):
    results(Engine(fake), "no peanuts, without palm oil", "B3")
    searched = [q for q in fake.queries if not q.startswith("code:")]
    assert all('NOT allergens:"en:peanuts"' in q and 'NOT traces:"en:peanuts"' in q for q in searched)
    assert all('NOT ingredients_tags:"en:palm-oil"' in q for q in searched)


@pytest.mark.parametrize("system", ["B1", "B3"])
def test_unfiltered_baselines_say_they_checked_nothing(fake, system):
    rec = results(Engine(fake), "no peanuts", system)
    assert all(lines[-1].startswith("Not checked") for lines in rec.results.explanation)
    assert all("No peanuts declared" not in line for lines in rec.results.explanation for line in lines)


# ---------- snapshots (T5) ----------

def test_replay_gives_exactly_the_recorded_results(fake, tmp_path):
    recorder = off.Recorder(fake)
    live = {s: results(Engine(recorder), REQUESTS[0], s) for s in SYSTEMS}
    path = tmp_path / "snap.json"
    off.save_snapshot(recorder, path, scenario="t")
    replay = Engine(path)
    for system, rec in live.items():
        again = results(replay, REQUESTS[0], system)
        assert list(again.results.code) == list(rec.results.code), system
        assert list(again.results.S) == list(rec.results.S), system
        assert (again.eligible, again.fetched) == (rec.eligible, rec.fetched), system


def test_replay_never_calls_the_service(fake, tmp_path):
    recorder = off.Recorder(fake)
    results(Engine(recorder), "less sugar", "P2")
    path = tmp_path / "snap.json"
    off.save_snapshot(recorder, path)
    with pytest.raises(off.SnapshotMiss):
        results(Engine(path), "something never asked", "B1")


@pytest.mark.skipif(not SNAPSHOTS, reason="no evaluation snapshots saved yet")
@pytest.mark.parametrize("path", SNAPSHOTS, ids=[f"{p.parent.name}/{p.stem}" for p in SNAPSHOTS])
@pytest.mark.parametrize("system", ["B2", "P2"])
def test_every_snapshot_result_passes_every_requirement(path, system):
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    if "request" not in snapshot:
        pytest.skip("pilot snapshot without a scenario request")
    rec = Engine(off.Replay(snapshot)).recommend(snapshot["reference_code"], snapshot["request"], system)
    if len(rec.results):
        verdicts = check(rec.results, rec.request)
        assert verdicts.eligible.all(), list(verdicts.reason)
