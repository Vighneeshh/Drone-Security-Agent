"""Robustness: bad input must never crash the pipeline."""
from conftest import frame


def test_missing_telemetry_carries_zone_forward(pipeline):
    pipeline.process(frame(1, "22:30", "person in red jacket near the cars", zone="parking"))
    f = frame(2, "22:31", "people moving between the cars")
    f["telemetry"] = None
    r = pipeline.process(f)
    assert r.zone.zone_id == "parking" and r.zone.source == "carried_forward"
    assert any("Telemetry missing" in w for w in r.warnings)


def test_missing_telemetry_without_history_uses_text_hint(pipeline):
    f = frame(1, "10:00", "van at the garage")
    f["telemetry"] = None
    assert pipeline.process(f).zone.zone_id == "garage"


def test_malformed_frame_is_skipped_with_warning(pipeline):
    r = pipeline.process({"frame_id": 7, "ts": "not-a-date", "description": 42})
    assert r.detections == [] and r.warnings and "Malformed" in r.warnings[0]


def test_empty_description_still_runs_telemetry_rules(pipeline):
    r = pipeline.process(frame(1, "14:28", "", zone="roof", battery_pct=14))
    assert r.detections == []
    assert any(a["rule_id"] == "low_battery" for a in r.new_alerts)


def test_out_of_order_timestamp_is_flagged_and_processed(pipeline):
    pipeline.process(frame(1, "22:50", "parking lot quiet", zone="parking"))
    r = pipeline.process(frame(2, "22:44", "person in grey coat walking toward the garage door", zone="garage"))
    assert any("Out-of-order" in w for w in r.warnings)
    assert r.detections and r.detections[0].type == "person"
    assert pipeline.last_ts.strftime("%H:%M") == "22:50"   # clock never moves backwards


def test_gps_lost_raises_alert(pipeline):
    r = pipeline.process(frame(1, "15:10", "garden barely visible", zone="garden", lat=None, lon=None, gps_fix=False))
    assert any(a["rule_id"] == "gps_lost" for a in r.new_alerts)


def test_empty_video(pipeline):
    pipeline.finish()
    assert pipeline.engine.alerts == [] and pipeline.tracker.tracked() == []
