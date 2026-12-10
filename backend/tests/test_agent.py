"""Offline Q&A agent answers from the index, with citations."""
import pytest

from app.agent.agent import Agent
from app.agent.summary import summarize
from app.agent.tools import AgentTools
from app.index.semantic import SemanticSearch
from app.index.store import Store
from app.ingest.frames import load_source
from app.pipeline import Pipeline
from conftest import PMAP, SETTINGS


@pytest.fixture(scope="module")
def agent():
    store = Store(":memory:")
    p = Pipeline("ag", store=store, settings=SETTINGS)
    for f in load_source("scenario:repeat_vehicle")[1]:
        p.process(f)
    p.finish()
    tools = AgentTools("ag", store, SemanticSearch(store, PMAP, None), p.tracker,
                       lambda: summarize("ag", store, p.tracker, p.context, None))
    return Agent(tools, p.llm)


def test_what_objects_were_in_the_video(agent):
    r = agent.ask("What objects were in the video?")
    a = r["answer"]
    assert r["mode"] == "offline"
    for word in ("person", "vehicle", "blue Ford F150 truck", "white Toyota Corolla"):
        assert word in a
    assert r["citations"]


def test_show_all_truck_events(agent):
    r = agent.ask("Show all truck events")
    assert "F150" in r["answer"] and len(r["citations"]) >= 5


def test_entity_visit_question(agent):
    r = agent.ask("How many times did the F150 enter?")
    assert "3 visit" in r["answer"] and "blue Ford F150" in r["answer"]


def test_anything_unusual_last_night(agent):
    r = agent.ask("Anything unusual last night?")
    assert "02:10" in r["answer"] and r["citations"]


def test_summary_mentions_top_alert(agent):
    s = agent.tools.summarize_video()
    assert "alert" in s["one_sentence"] and s["one_sentence"].endswith(".")
