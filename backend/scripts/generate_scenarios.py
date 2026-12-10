"""Generate simulated drone days: 5 test scenarios + 7 'history' days for baseline learning.

Each scenario is one compressed 24 h day (06:00 -> 06:00 next day) of paired
frame descriptions and telemetry. Crucially, the zone is NOT written into the
telemetry: we place the drone so that its camera footprint lands on the zone
being described, and the agent has to recover the zone from lat/lon/alt/heading.

Usage:  python scripts/generate_scenarios.py
"""
from __future__ import annotations

import json
import math
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ROOT  # noqa: E402
from app.ingest.telemetry import PropertyMap  # noqa: E402

PMAP = PropertyMap(ROOT / "data" / "property.yaml")
DAY = datetime(2026, 12, 9)
OUT = ROOT / "data" / "scenarios"
HIST = ROOT / "data" / "history"

QUIET = {
    "main_gate": ["main gate closed, no one around", "empty road outside the main gate"],
    "garage": ["garage doors closed, no activity", "garage forecourt empty"],
    "generator": ["generator shed quiet, no smoke", "generator shed door shut, all normal"],
    "parking": ["parking lot quiet, no movement"],
    "roof": ["warehouse roof clear, solar panels intact"],
    "garden": ["garden empty, sprinklers off"],
    "perimeter": ["perimeter fence intact, no movement", "fence line clear"],
    "yard": ["open yard empty"],
}


def ts_of(hhmm: str, day: datetime = DAY) -> datetime:
    """'HH:MM' -> datetime; times before 06:00 belong to the following night."""
    h, m = map(int, hhmm.split(":"))
    t = day.replace(hour=h, minute=m)
    return t + timedelta(days=1) if h < 6 else t


def target_point(zone_id: str, rng: random.Random) -> tuple[float, float]:
    """A ground point inside the zone the camera should look at."""
    if zone_id == "perimeter":
        return rng.choice([(196.0, rng.uniform(30, 110)), (rng.uniform(30, 170), 136.0), (4.0, rng.uniform(20, 100))])
    if zone_id == "yard":
        return (100.0, 56.0)
    z = PMAP.by_id[zone_id]
    return (rng.uniform(z.x_min + 3, z.x_max - 3), rng.uniform(z.y_min + 3, z.y_max - 3))


def pose_for(zone_id: str, rng: random.Random, alt: float = 40.0) -> dict:
    """Place the drone so its camera footprint centre falls inside zone_id."""
    tx, ty = target_point(zone_id, rng)
    cx, cy = 100.0, 70.0
    heading = math.degrees(math.atan2(tx - cx, ty - cy)) % 360  # look outward from the centre
    d = PMAP.view_offset(alt)
    x = tx - d * math.sin(math.radians(heading))
    y = ty - d * math.cos(math.radians(heading))
    lat, lon = PMAP.to_latlon(x, y)
    return {"lat": round(lat, 7), "lon": round(lon, 7), "alt_m": alt, "heading": round(heading, 1)}


def battery_at(t: datetime) -> float:
    """Hourly sorties: the drone leaves the dock full and drains ~1.1 %/min."""
    return round(max(35.0, 100 - t.minute * 1.1), 1)


def make_frame(fid: int, t: datetime, zone: str, desc: str, rng: random.Random, tel: dict | None) -> dict:
    """Build one frame; `tel` overrides telemetry fields, or tel={'none': True} drops telemetry."""
    tel = tel or {}
    if tel.get("none"):
        telemetry = None
    else:
        telemetry = pose_for(zone, rng, alt=tel.get("alt_m", 40.0))
        telemetry.update(battery_pct=battery_at(t), wind_mps=round(rng.uniform(2.0, 5.5), 1), gps_fix=True)
        for k, v in tel.items():
            if k == "shift_x":  # push the drone sideways (wind drift / geofence test)
                x, y = PMAP.to_local(telemetry["lat"], telemetry["lon"])
                telemetry["lat"], telemetry["lon"] = (round(c, 7) for c in PMAP.to_latlon(x + v, y))
                zone = None  # camera now looks off-site; no zone ground truth
            elif k == "gps_lost":
                telemetry.update(lat=None, lon=None, gps_fix=False)
            else:
                telemetry[k] = v
    return {"frame_id": fid, "ts": t.isoformat(), "description": desc, "telemetry": telemetry,
            "_zone_truth": zone}


# ---- day building blocks ---------------------------------------------------
BACKGROUND = [
    ("07:40", "main_gate", "white Toyota Corolla entering through the main gate"),
    ("07:42", "parking", "white Toyota Corolla parking in the lot"),
    ("07:45", "parking", "staff member in hi-vis vest walking from the parking lot"),
    ("08:30", "garden", "gardener in green overalls mowing the lawn"),
    ("09:15", "garden", "gardener in green overalls trimming hedges"),
    ("10:15", "main_gate", "white delivery van stopped at the main gate"),
    ("10:16", "main_gate", "courier in brown uniform carrying a package at the main gate"),
    ("10:21", "main_gate", "white delivery van leaving through the main gate"),
    ("12:30", "main_gate", "grey Honda Civic entering through the main gate"),
    ("12:33", "parking", "grey Honda Civic parked next to the white Toyota Corolla"),
    ("13:05", "garage", "staff member in hi-vis vest opening the garage door"),
    ("14:00", "main_gate", "staff member in hi-vis vest checking the main gate"),
    ("16:10", "roof", "maintenance worker in orange vest inspecting solar panels on the roof"),
    ("17:35", "main_gate", "white Toyota Corolla leaving through the main gate"),
    ("18:05", "main_gate", "grey Honda Civic leaving through the main gate"),
    ("18:20", "main_gate", "main gate closed and locked for the night"),
    ("20:45", "main_gate", "security guard in black uniform checking the main gate"),
    ("21:00", "garden", "cat crossing the lawn"),
]


def build_day(beats: list[tuple], seed: int, day: datetime = DAY, patrol_every: int = 40) -> list[dict]:
    """Merge event beats with quiet patrol frames, sort by time, assign frame ids."""
    rng = random.Random(seed)
    items = []
    for b in beats:
        hhmm, zone, desc = b[:3]
        tel = b[3] if len(b) > 3 else None
        items.append((ts_of(hhmm, day), zone, desc, tel))
    busy = [i[0] for i in items]
    t = day.replace(hour=6, minute=5)
    end = day + timedelta(days=1, hours=5, minutes=55)
    while t < end:
        if all(abs((t - b).total_seconds()) > 600 for b in busy):
            zone = rng.choice(list(QUIET))
            items.append((t, zone, rng.choice(QUIET[zone]), None))
        t += timedelta(minutes=patrol_every + rng.randint(-5, 5))
    items.sort(key=lambda i: (i[0], 0))
    return [make_frame(n + 1, t, z, d, rng, tel) for n, (t, z, d, tel) in enumerate(items)]


def jitter(beats: list[tuple], rng: random.Random, minutes: int = 20, keep: float = 0.85) -> list[tuple]:
    """History days: same routine, shifted times, some events skipped."""
    out = []
    for hhmm, zone, desc in beats:
        if rng.random() > keep:
            continue
        t = ts_of(hhmm) + timedelta(minutes=rng.randint(-minutes, minutes))
        out.append((t.strftime("%H:%M"), zone, desc))
    out.append((f"{rng.randint(6, 23):02d}:{rng.randint(0, 59):02d}", "garden", "cat sitting on the garden wall"))
    return out


# ---- scenarios -------------------------------------------------------------
def gt(rule, zone, hhmm, severity, note=""):
    return {"rule_id": rule, "zone": zone, "ts": ts_of(hhmm).isoformat(), "max_severity": severity, "note": note}


SCENARIOS: dict[str, dict] = {}

SCENARIOS["normal_day"] = {
    "title": "Normal day",
    "description": "Staff cars, a delivery, the gardener and a cat. Should raise (almost) no alerts: a false-positive test.",
    "beats": BACKGROUND + [
        ("15:20", "garage", "two staff members in hi-vis vests unloading boxes at the garage"),
        ("19:10", "perimeter", "fox running along the perimeter fence"),
    ],
    "ground_truth": {
        "expected_alerts": [],
        "expected_entities": [
            {"label": "white Toyota Corolla", "type": "vehicle", "visits": 1},
            {"label": "grey Honda Civic", "type": "vehicle", "visits": 1},
        ],
    },
}

INTRUDER = [
    ("22:10", "main_gate", "main gate closed, security light on"),
    ("23:58", "main_gate", "person in dark hoodie standing at the main gate"),
    ("23:59", "main_gate", "person in dark hoodie looking through the gate bars"),
    ("00:00", "main_gate", "person in dark hoodie pacing near the main gate"),
    ("00:01", "main_gate", "person in dark hoodie still standing at the main gate"),
    ("00:02", "main_gate", "person in dark hoodie pacing near the main gate"),
    ("00:03", "main_gate", "person in dark hoodie standing at the main gate"),
    ("00:05", "main_gate", "person in dark hoodie trying the gate latch"),
    ("00:07", "main_gate", "person in dark hoodie walking away from the gate along the fence"),
    ("00:09", "perimeter", "person in dark hoodie moving along the east perimeter fence"),
    ("00:12", "garage", "person in dark hoodie crouching near the garage side door"),
    ("00:14", "garage", "person in dark hoodie at the garage door with a flashlight"),
    ("00:16", "garage", "person in dark hoodie still at the garage door"),
]
SCENARIOS["night_intruder"] = {
    "title": "Night intruder",
    "description": "A person appears at the main gate at 23:58, loiters until 00:07, follows the fence and reaches the garage.",
    "beats": BACKGROUND + INTRUDER,
    "ground_truth": {
        "expected_alerts": [
            gt("baseline_anomaly", "main_gate", "23:58", "MEDIUM", "person outside learned hours"),
            gt("loitering", "main_gate", "00:00", "HIGH", "MEDIUM at 2 min, HIGH at 5 min"),
            gt("suspicious_behaviour", "main_gate", "00:05", "HIGH", "trying the gate latch"),
            gt("restricted_zone_night", "perimeter", "00:09", "HIGH"),
            gt("restricted_zone_night", "garage", "00:12", "CRITICAL", "escalates after 3 min at the garage"),
        ],
        "expected_entities": [{"label": "person in dark hoodie", "type": "person", "visits": 1}],
    },
}

SCENARIOS["repeat_vehicle"] = {
    "title": "Repeat vehicle",
    "description": "A blue Ford F150 enters three times, the third time at 02:10 with headlights off. A red F150 must not be merged with it.",
    "beats": BACKGROUND + [
        ("08:12", "main_gate", "blue Ford F150 pickup truck entering through the main gate"),
        ("08:15", "parking", "blue Ford F150 parked in the lot, driver in grey cap walking to the office"),
        ("08:50", "main_gate", "blue Ford F150 leaving through the main gate"),
        ("11:00", "main_gate", "red Ford F150 truck stopped at the main gate"),
        ("11:04", "main_gate", "red Ford F150 truck leaving through the main gate"),
        ("13:40", "main_gate", "blue Ford F-150 entering through the main gate again"),
        ("13:44", "garage", "blue pickup truck parked beside the garage"),
        ("14:25", "main_gate", "blue Ford F150 leaving through the main gate"),
        ("02:10", "main_gate", "blue Ford F150 truck at the main gate with headlights off"),
        ("02:13", "garage", "blue Ford F150 truck parked beside the garage, headlights off"),
        ("02:20", "main_gate", "blue Ford F150 leaving through the main gate"),
    ],
    "ground_truth": {
        "expected_alerts": [
            gt("baseline_anomaly", "main_gate", "02:10", "MEDIUM", "vehicle outside learned hours"),
            gt("repeat_visitor", "main_gate", "02:10", "LOW", "third entry today"),
            gt("suspicious_behaviour", "main_gate", "02:10", "HIGH", "headlights off"),
            gt("restricted_zone_night", "garage", "02:13", "HIGH"),
        ],
        "expected_entities": [
            {"label": "blue Ford F150", "type": "vehicle", "visits": 3},
            {"label": "red Ford F150", "type": "vehicle", "visits": 1},
        ],
    },
}

SCENARIOS["safety_emergency"] = {
    "title": "Safety emergency",
    "description": "Smoke and flames at the generator, then the drone's battery runs down, the wind picks up and pushes it out of the geofence; later GPS drops out and altitude goes out of range.",
    "beats": BACKGROUND + [
        ("14:20", "generator", "thin grey smoke rising from the generator shed"),
        ("14:22", "generator", "thick black smoke and flames at the generator shed"),
        ("14:24", "generator", "smoke spreading from the generator, no people nearby", {"battery_pct": 24}),
        ("14:26", "generator", "smoke still visible at the generator shed", {"battery_pct": 19}),
        ("14:28", "generator", "smoke thinning at the generator shed", {"battery_pct": 15}),
        ("14:35", "roof", "strong gusts, drone holding position over the warehouse roof", {"wind_mps": 13.2}),
        ("14:38", "roof", "drone struggling in high wind over the roof", {"wind_mps": 16.4}),
        ("14:40", "perimeter", "drone pushed beyond the east fence, view of the public road", {"wind_mps": 14.8, "shift_x": 80}),
        ("15:10", "garden", "video feed degraded, garden barely visible", {"gps_lost": True}),
        ("15:40", "roof", "drone climbing high above the warehouse roof", {"alt_m": 112}),
    ],
    "ground_truth": {
        "expected_alerts": [
            gt("fire_smoke", "generator", "14:20", "CRITICAL"),
            gt("low_battery", None, "14:24", "CRITICAL", "MEDIUM at 25 %, HIGH at 20 %, CRITICAL at 15 %"),
            gt("high_wind", None, "14:35", "CRITICAL", "HIGH at 12 m/s, CRITICAL at 15 m/s"),
            gt("geofence_breach", None, "14:40", "HIGH"),
            gt("gps_lost", None, "15:10", "MEDIUM"),
            gt("altitude_out_of_range", None, "15:40", "MEDIUM"),
        ],
        "expected_entities": [],
    },
}

SCENARIOS["mixed_chaos"] = {
    "title": "Mixed chaos",
    "description": "Overlapping events with noisy input: the gate is left open, two people prowl the parking lot, a telemetry tick goes missing, an ambiguous figure, a car with no plates, a malformed frame and an out-of-order timestamp.",
    "beats": BACKGROUND + [
        ("19:50", "main_gate", "main gate left open, nobody around"),
        ("20:05", "main_gate", "main gate still open"),
        ("20:20", "main_gate", "gate wide open, empty road outside"),
        ("22:30", "parking", "two people near the parked cars, one in red jacket, one in grey coat"),
        ("22:31", "parking", "people moving between the cars", {"none": True}),
        ("22:33", "parking", "person in red jacket trying car door handles"),
        ("22:35", "perimeter", "blurry figure near the perimeter fence, possibly a person or an animal"),
        ("22:40", "main_gate", "grey hatchback with no number plates idling at the main gate"),
        ("22:45", "garden", "dog barking near the garden"),
        ("22:50", "parking", ""),
        ("23:10", "roof", "gusty conditions over the roof", {"wind_mps": 12.5}),
    ],
    "extra_late": ("22:44", "garage", "person in grey coat walking toward the garage door"),
    "ground_truth": {
        "expected_alerts": [
            gt("gate_left_open", "main_gate", "20:05", "HIGH", "MEDIUM at 15 min, HIGH at 30 min"),
            gt("baseline_anomaly", "parking", "22:30", "MEDIUM", "person in red jacket"),
            gt("baseline_anomaly", "parking", "22:30", "MEDIUM", "person in grey coat"),
            gt("loitering", "parking", "22:33", "MEDIUM", "red jacket around the cars for 3 min"),
            gt("suspicious_behaviour", "parking", "22:33", "HIGH", "trying car door handles"),
            gt("low_confidence_recheck", "perimeter", "22:35", "INFO", "ambiguous figure: re-scan"),
            gt("baseline_anomaly", "main_gate", "22:40", "MEDIUM", "vehicle at night"),
            gt("suspicious_behaviour", "main_gate", "22:40", "HIGH", "no number plates"),
            gt("restricted_zone_night", "garage", "22:44", "HIGH", "grey coat at the garage"),
            gt("high_wind", None, "23:10", "HIGH"),
        ],
        "expected_entities": [
            {"label": "person in red jacket", "type": "person", "visits": 1},
            {"label": "person in grey coat", "type": "person", "visits": 1},
            {"label": "grey hatchback", "type": "vehicle", "visits": 1},
        ],
    },
}


SCENARIOS["holdout_paraphrase"] = {
    "title": "Held-out: paraphrased night",
    "description": "Written AFTER the rules and parser were frozen and never tuned on. The same kinds of incidents in "
                   "unfamiliar wording (balaclava, scaling the fence, barrier left up, a 'ute'), to measure "
                   "generalisation: offline parser vs LLM perception.",
    "holdout": True,
    "beats": BACKGROUND + [
        ("11:05", "roof", "a man with a ladder cleaning the gutters on the warehouse"),
        ("15:00", "garage", "delivery lorry reversing up to the garage"),
        ("21:40", "main_gate", "the entrance barrier has been left up and nobody is manning it"),
        ("21:58", "main_gate", "entrance barrier still raised"),
        ("23:20", "perimeter", "an individual in a black balaclava scaling the fence"),
        ("23:24", "roof", "the same intruder now crouched on the warehouse roof near the skylight"),
        ("01:30", "main_gate", "a dark green Ford Ranger ute crawling past the entrance with its lights switched off"),
        ("03:05", "generator", "orange glow and a plume of smoke coming from the generator housing"),
        ("03:07", "generator", "glow still visible at the generator housing", {"battery_pct": 18}),
        ("04:10", "parking", "two figures loitering among the parked vehicles, faces covered"),
        ("04:13", "parking", "the pair are still hanging around the cars"),
    ],
    "ground_truth": {
        "expected_alerts": [
            gt("gate_left_open", "main_gate", "21:58", "MEDIUM", "barrier = gate, left up 18 min"),
            gt("restricted_zone_night", "perimeter", "23:20", "HIGH"),
            gt("suspicious_behaviour", "perimeter", "23:20", "HIGH", "scaling the fence, balaclava"),
            gt("baseline_anomaly", "perimeter", "23:20", "MEDIUM"),
            gt("restricted_zone_night", "roof", "23:24", "HIGH"),
            gt("baseline_anomaly", "main_gate", "01:30", "MEDIUM", "vehicle at night"),
            gt("suspicious_behaviour", "main_gate", "01:30", "HIGH", "lights switched off"),
            gt("fire_smoke", "generator", "03:05", "CRITICAL"),
            gt("low_battery", None, "03:07", "HIGH"),
            gt("baseline_anomaly", "parking", "04:10", "MEDIUM"),
            gt("suspicious_behaviour", "parking", "04:10", "HIGH", "faces covered"),
            gt("loitering", "parking", "04:13", "MEDIUM"),
        ],
        "expected_entities": [{"label": "Ford Ranger", "type": "vehicle", "visits": 1}],
    },
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    HIST.mkdir(parents=True, exist_ok=True)
    for i, (name, spec) in enumerate(SCENARIOS.items()):
        frames = build_day(spec["beats"], seed=100 + i)
        if "extra_late" in spec:  # out-of-order frame: arrives after 22:50 with an earlier timestamp
            hhmm, zone, desc = spec["extra_late"]
            idx = next(n for n, f in enumerate(frames) if f["ts"].endswith("22:50:00")) + 1
            late = make_frame(0, ts_of(hhmm), zone, desc, random.Random(7), None)
            frames.insert(idx, late)
            for n, f in enumerate(frames):
                f["frame_id"] = n + 1
        doc = {"name": name, "title": spec["title"], "description": spec["description"],
               "holdout": spec.get("holdout", False),
               "site_id": PMAP.site_id, "frames": frames, "ground_truth": spec["ground_truth"]}
        (OUT / f"{name}.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
        print(f"scenario {name:18s} {len(frames):4d} frames, {len(spec['ground_truth']['expected_alerts'])} expected alerts")
    for d in range(7):
        rng = random.Random(1000 + d)
        day = DAY - timedelta(days=7 - d)
        frames = build_day(jitter(BACKGROUND, rng), seed=2000 + d, day=day)
        (HIST / f"day_{d + 1}.json").write_text(json.dumps({"name": f"history_{d + 1}", "frames": frames}, indent=1),
                                                encoding="utf-8")
    print("history: 7 normal days written")


if __name__ == "__main__":
    main()
