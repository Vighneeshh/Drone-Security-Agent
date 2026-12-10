"""Frame index: query by time, object and zone; semantic search ranking."""
import pytest

from app.index.semantic import SemanticSearch
from app.index.store import Store
from app.ingest.frames import load_source
from app.pipeline import Pipeline
from conftest import PMAP, SETTINGS


@pytest.fixture(scope="module")
def indexed():
    store = Store(":memory:")
    p = Pipeline("idx", store=store, settings=SETTINGS)
    for f in load_source("scenario:repeat_vehicle")[1]:
        p.process(f)
    p.finish()
    return store


def test_every_frame_is_indexed(indexed):
    assert len(indexed.query_frames("idx", limit=5000)) == 54


def test_query_by_object_truck(indexed):
    frames = indexed.query_frames("idx", obj="truck")
    assert len(frames) >= 8
    assert all("truck" in f["labels"].lower() or "f150" in f["description"].lower() for f in frames)


def test_query_by_time_range(indexed):
    frames = indexed.query_frames("idx", ts_from="2026-12-10T02:00:00", ts_to="2026-12-10T02:30:00")
    assert {f["ts"][11:16] for f in frames} >= {"02:10", "02:13", "02:20"}
    assert all("2026-12-10T02" in f["ts"] for f in frames)


def test_query_by_zone_and_object(indexed):
    frames = indexed.query_frames("idx", obj="truck", zone="garage")
    assert frames and all(f["zone"] == "garage" for f in frames)


def test_semantic_search_ranks_relevant_frame_first(indexed):
    s = SemanticSearch(indexed, PMAP, None)
    r = s.search("idx", "pickup truck near the garage at night")
    assert r["understood"]["zone"] == "garage" and r["understood"]["window"] == ("22:00", "06:00")
    top = r["results"][0]
    assert top["ts"][11:16] == "02:13" and "F150" in top["description"]


def test_object_counts(indexed):
    labels = {r["label"] for r in indexed.object_counts("idx")}
    assert {"blue Ford F150 truck", "red Ford F150 truck"} <= labels
