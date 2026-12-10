"""Rule engine behaviour: thresholds, time windows, dedup, cooldown, escalation, safety."""
from conftest import frame


def alerts_of(p, rule=None):
    return [a for a in p.engine.alerts if rule is None or a.rule_id == rule]


def test_midnight_loitering_raises_then_escalates(pipeline):
    for i, t in enumerate(["23:58", "23:59", "00:00", "00:01", "00:02", "00:03"]):
        day = 9 if t.startswith("23") else 10
        pipeline.process(frame(i + 1, t, "person in dark hoodie standing at the main gate", day=day))
    loiter = alerts_of(pipeline, "loitering")
    assert len(loiter) == 1, "dedup: one alert, not one per frame"
    a = loiter[0]
    assert a.first_ts.strftime("%H:%M") == "00:00"       # after the 2-minute dwell threshold
    assert a.severity.name == "HIGH"                      # escalated at 5 minutes
    assert [e["to"] for e in a.escalations] == [3]
    assert a.count >= 3


def test_same_person_in_the_afternoon_is_not_an_alert(pipeline):
    for i, t in enumerate(["14:00", "14:01", "14:03", "14:06"]):
        pipeline.process(frame(i + 1, t, "person in dark hoodie standing at the main gate"))
    assert alerts_of(pipeline) == []


def test_cooldown_expiry_creates_a_new_alert(pipeline):
    pipeline.process(frame(1, "14:20", "smoke rising from the generator shed", zone="generator"))
    pipeline.process(frame(2, "14:25", "smoke still visible at the generator", zone="generator"))
    assert len(alerts_of(pipeline, "fire_smoke")) == 1      # within the 30-minute cooldown
    pipeline.process(frame(3, "15:30", "smoke rising again at the generator shed", zone="generator"))
    assert len(alerts_of(pipeline, "fire_smoke")) == 2      # cooldown expired -> new incident


def test_smoke_is_critical(pipeline):
    pipeline.process(frame(1, "14:20", "thin grey smoke rising from the generator shed", zone="generator"))
    a = alerts_of(pipeline, "fire_smoke")[0]
    assert a.severity.name == "CRITICAL" and a.zone_id == "generator"


def test_battery_ladder_and_critical_at_15(pipeline):
    pipeline.process(frame(1, "14:24", "roof clear", zone="roof", battery_pct=24))
    pipeline.process(frame(2, "14:26", "roof clear", zone="roof", battery_pct=19))
    pipeline.process(frame(3, "14:28", "roof clear", zone="roof", battery_pct=15))
    a = alerts_of(pipeline, "low_battery")
    assert len(a) == 1 and a[0].severity.name == "CRITICAL"
    assert [e["to"] for e in a[0].escalations] == [3, 4]


def test_battery_15_straight_away_is_critical(pipeline):
    pipeline.process(frame(1, "14:28", "roof clear", zone="roof", battery_pct=15))
    assert alerts_of(pipeline, "low_battery")[0].severity.name == "CRITICAL"


def test_high_wind_geofence_altitude(pipeline):
    pipeline.process(frame(1, "14:35", "gusts", zone="roof", wind_mps=13.0))
    pipeline.process(frame(2, "14:50", "roof", zone="roof", alt_m=112))
    rules = {a.rule_id for a in alerts_of(pipeline)}
    assert {"high_wind", "altitude_out_of_range"} <= rules


def test_gate_left_open_escalates(pipeline):
    for i, t in enumerate(["19:50", "20:05", "20:20"]):
        pipeline.process(frame(i + 1, t, "main gate still open"))
    a = alerts_of(pipeline, "gate_left_open")
    assert len(a) == 1 and a[0].severity.name == "HIGH"


def test_restricted_zone_at_night_only(pipeline):
    pipeline.process(frame(1, "13:00", "person in grey coat at the garage door", zone="garage"))
    assert alerts_of(pipeline, "restricted_zone_night") == []
    pipeline.process(frame(2, "23:30", "person in grey coat at the garage door", zone="garage"))
    assert len(alerts_of(pipeline, "restricted_zone_night")) == 1


def test_baseline_flags_vehicle_at_2am_but_not_noon(pipeline):
    pipeline.process(frame(1, "12:10", "black SUV entering through the main gate"))
    assert alerts_of(pipeline, "baseline_anomaly") == []
    pipeline.process(frame(2, "02:10", "silver sedan at the main gate", day=10))
    a = alerts_of(pipeline, "baseline_anomaly")
    assert len(a) == 1 and "07:00-19:00" in a[0].message


def test_offline_reasoner_fills_assessment(pipeline):
    for i, t in enumerate(["23:58", "00:00", "00:03"]):
        pipeline.process(frame(i + 1, t, "person in dark hoodie at the main gate", day=9 if i == 0 else 10))
    a = alerts_of(pipeline, "loitering")[0]
    assert a.recommendation and a.assessment
