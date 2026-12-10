"""Shared fixtures. Tests always run in offline mode (deterministic, no network)."""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

import tempfile  # noqa: E402

os.environ["FORCE_OFFLINE"] = "true"
os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.index.store import Store  # noqa: E402
from app.ingest.telemetry import PropertyMap  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402

get_settings.cache_clear()
SETTINGS = get_settings()
PMAP = PropertyMap(SETTINGS.data_dir / "property.yaml")


def pose(zone: str, **over) -> dict:
    """Telemetry that points the camera at the centre of `zone`."""
    return PMAP.pose_for_zone(zone) | {"battery_pct": 80, "wind_mps": 3.0, "gps_fix": True} | over


def frame(fid: int, hhmm: str, desc: str, zone: str = "main_gate", day: int = 9, **tel) -> dict:
    h, m = map(int, hhmm.split(":"))
    return {"frame_id": fid, "ts": datetime(2026, 12, day, h, m).isoformat(), "description": desc,
            "telemetry": pose(zone, **tel)}


@pytest.fixture
def pipeline() -> Pipeline:
    return Pipeline("test", store=Store(":memory:"), settings=SETTINGS)
