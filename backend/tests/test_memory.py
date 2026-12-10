"""Entity memory: re-identification, visit counting, dwell, no false merges."""
from conftest import frame


def vehicles(p):
    return [e for e in p.tracker.tracked() if e.type == "vehicle"]


def test_f150_three_visits_is_one_entity(pipeline):
    seq = [
        ("08:12", "blue Ford F150 pickup truck entering through the main gate", "main_gate", 9),
        ("08:50", "blue Ford F150 leaving through the main gate", "main_gate", 9),
        ("13:40", "blue Ford F-150 entering through the main gate again", "main_gate", 9),
        ("13:44", "blue pickup truck parked beside the garage", "garage", 9),   # partial description
        ("14:25", "blue Ford F150 leaving through the main gate", "main_gate", 9),
        ("02:10", "blue Ford F150 truck at the main gate with headlights off", "main_gate", 10),
    ]
    for i, (t, d, z, day) in enumerate(seq):
        pipeline.process(frame(i + 1, t, d, zone=z, day=day))
    vs = vehicles(pipeline)
    assert len(vs) == 1
    assert len(vs[0].visits) == 3
    assert vs[0].label == "blue Ford F150 truck"
    assert any(a.rule_id == "repeat_visitor" for a in pipeline.engine.alerts)


def test_different_trucks_are_not_merged(pipeline):
    pipeline.process(frame(1, "08:12", "blue Ford F150 truck at the main gate"))
    pipeline.process(frame(2, "11:00", "red Ford F150 truck at the main gate"))
    pipeline.process(frame(3, "11:30", "blue Chevrolet Silverado at the main gate"))
    assert len(vehicles(pipeline)) == 3


def test_body_style_prevents_false_merge(pipeline):
    pipeline.process(frame(1, "12:30", "grey Honda Civic entering through the main gate"))
    pipeline.process(frame(2, "22:40", "grey hatchback with no number plates idling at the main gate"))
    assert len(vehicles(pipeline)) == 2


def test_attributeless_detection_uses_continuity(pipeline):
    pipeline.process(frame(1, "22:30", "person in red jacket near the cars", zone="parking"))
    pipeline.process(frame(2, "22:31", "people moving between the cars", zone="parking"))
    people = [e for e in pipeline.tracker.tracked() if e.type == "person"]
    assert len(people) == 1 and len(people[0].sightings) == 2


def test_dwell_time_tracks_zone_changes(pipeline):
    pipeline.process(frame(1, "00:00", "person in dark hoodie at the main gate", day=10))
    pipeline.process(frame(2, "00:04", "person in dark hoodie at the main gate", day=10))
    e = next(e for e in pipeline.tracker.tracked() if e.type == "person")
    assert (e.last_seen - e.zone_since).total_seconds() == 240
    pipeline.process(frame(3, "00:06", "person in dark hoodie at the garage door", zone="garage", day=10))
    assert e.zone == "garage" and e.zone_since == e.last_seen
    assert e.visits[-1].zones == ["main_gate", "garage"]


def test_parked_car_is_not_a_new_visit_after_lunch(pipeline):
    pipeline.process(frame(1, "07:40", "white Toyota Corolla entering through the main gate"))
    pipeline.process(frame(2, "12:33", "grey Honda Civic parked next to the white Toyota Corolla", zone="parking"))
    corolla = next(e for e in vehicles(pipeline) if e.attributes.get("model") == "Corolla")
    assert len(corolla.visits) == 1
