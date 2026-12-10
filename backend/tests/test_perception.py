"""Perception: text -> structured detections, and telemetry -> zone."""
from datetime import datetime

from app.ingest.telemetry import ZoneResolver
from app.models import Telemetry
from app.perception.offline import OfflineAnalyzer
from conftest import PMAP, pose

A = OfflineAnalyzer()


def one(text):
    dets, _ = A.analyze(text)
    assert len(dets) == 1, dets
    return dets[0]


def test_blue_ford_f150_at_garage():
    d = one("blue Ford F150 at garage")
    assert d.type == "vehicle"
    assert d.attributes["color"] == "blue"
    assert d.attributes["make"] == "Ford"
    assert d.attributes["model"] == "F150"
    assert d.subtype == "truck"


def test_f150_spelling_variants_normalise():
    assert one("blue Ford F-150 entering").attributes["model"] == "F150"
    assert one("Ford f 150 parked").attributes["model"] == "F150"


def test_person_clothing_and_action():
    d = one("person in dark hoodie pacing near the main gate")
    assert d.type == "person"
    assert d.attributes == {"role": "person", "garment": "hoodie", "color": "dark"}
    assert d.action == "pacing"


def test_group_split_into_individuals():
    dets, _ = A.analyze("two people near the parked cars, one in red jacket, one in grey coat")
    assert [d.label for d in dets] == ["person in red jacket", "person in grey coat"]


def test_negation_is_ignored():
    assert A.analyze("generator shed quiet, no smoke")[0] == []
    dets, _ = A.analyze("smoke spreading from the generator, no people nearby")
    assert [d.type for d in dets] == ["hazard"]


def test_hedged_text_gives_one_low_confidence_detection():
    d = one("blurry figure near the perimeter fence, possibly a person or an animal")
    assert d.confidence < 0.6
    assert d.attributes.get("ambiguous") == "animal|person"


def test_fire_beats_smoke():
    d = one("thick black smoke and flames at the generator shed")
    assert d.type == "hazard" and d.subtype == "fire"


def test_gate_state():
    assert one("main gate left open, nobody around").attributes["state"] == "open"
    assert one("main gate closed and locked").attributes["state"] == "closed"


def test_car_as_adjective_is_not_a_vehicle():
    dets, _ = A.analyze("person in red jacket trying car door handles")
    assert [d.type for d in dets] == ["person"]


def test_zone_comes_from_telemetry_not_text():
    r = ZoneResolver(PMAP)
    # Text says "gate" but the camera is pointed at the garage: telemetry wins.
    fix = r.resolve(Telemetry(**pose("garage")), datetime(2026, 12, 9, 12), "truck near the gate")
    assert fix.zone_id == "garage" and fix.source == "telemetry"


def test_every_zone_round_trips():
    r = ZoneResolver(PMAP)
    for z in ["main_gate", "garage", "generator", "parking", "roof", "garden", "perimeter"]:
        assert r.resolve(Telemetry(**pose(z)), datetime(2026, 12, 9, 12), "").zone_id == z
