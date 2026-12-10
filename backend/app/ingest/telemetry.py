"""Telemetry -> zone fusion.

The drone moves, so the zone in view is not part of the frame text. We project
the drone's GPS position into local metres, push the camera's line of sight
forward along the heading (the gimbal looks ahead and down), and look up which
zone of the property map that ground point falls in.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import yaml

from app.models import Telemetry, ZoneFix

M_PER_DEG_LAT = 111_320.0


@dataclass
class Zone:
    id: str
    name: str
    x_min: float = 0
    y_min: float = 0
    x_max: float = 0
    y_max: float = 0
    band_m: float = 0
    default: bool = False
    restricted_at_night: bool = False

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x_min + self.x_max) / 2, (self.y_min + self.y_max) / 2)


OFFSITE = Zone(id="offsite", name="Off-site")


class PropertyMap:
    """Loads property.yaml and answers geometry questions about the site."""

    def __init__(self, path: Path):
        cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.raw = cfg
        site = cfg["site"]
        self.name: str = site["name"]
        self.site_id: str = site["site_id"]
        self.lat0: float = site["origin"]["lat"]
        self.lon0: float = site["origin"]["lon"]
        b = site["boundary"]
        self.bounds = (b["x_min"], b["y_min"], b["x_max"], b["y_max"])
        self.geofence_buffer = float(site["geofence_buffer_m"])
        self.alt_min = float(site["altitude_m"]["min"])
        self.alt_max = float(site["altitude_m"]["max"])
        self.dock = (site["dock"]["x"], site["dock"]["y"])
        self.pitch_deg = float(cfg["camera"]["gimbal_pitch_deg"])
        self.zones: list[Zone] = [Zone(**z) for z in cfg["zones"]]
        self.by_id = {z.id: z for z in self.zones} | {OFFSITE.id: OFFSITE}

    # ---- coordinate transforms -------------------------------------------
    def to_local(self, lat: float, lon: float) -> tuple[float, float]:
        """lat/lon -> local (x east, y north) metres."""
        y = (lat - self.lat0) * M_PER_DEG_LAT
        x = (lon - self.lon0) * M_PER_DEG_LAT * math.cos(math.radians(self.lat0))
        return x, y

    def to_latlon(self, x: float, y: float) -> tuple[float, float]:
        """Local metres -> lat/lon (used by the scenario generator)."""
        lat = self.lat0 + y / M_PER_DEG_LAT
        lon = self.lon0 + x / (M_PER_DEG_LAT * math.cos(math.radians(self.lat0)))
        return lat, lon

    def view_offset(self, alt_m: float) -> float:
        """Horizontal distance from the drone to the centre of the image."""
        return alt_m / math.tan(math.radians(self.pitch_deg))

    def view_point(self, x: float, y: float, alt_m: float, heading: float) -> tuple[float, float]:
        """Ground point at the image centre. Heading: 0 = north, 90 = east."""
        d = self.view_offset(alt_m)
        h = math.radians(heading)
        return x + d * math.sin(h), y + d * math.cos(h)

    # ---- zone lookup -----------------------------------------------------
    def zone_at(self, x: float, y: float) -> Zone:
        """First matching zone in priority order; falls back to the default zone."""
        bx0, by0, bx1, by1 = self.bounds
        band = max((z.band_m for z in self.zones), default=0)
        if not (bx0 - band <= x <= bx1 + band and by0 - band <= y <= by1 + band):
            return OFFSITE
        for z in self.zones:
            if z.band_m:
                inside = bx0 <= x <= bx1 and by0 <= y <= by1
                near_edge = min(x - bx0, bx1 - x, y - by0, by1 - y) <= z.band_m
                outside_near = not inside and (
                    bx0 - z.band_m <= x <= bx1 + z.band_m and by0 - z.band_m <= y <= by1 + z.band_m
                )
                if (inside and near_edge) or outside_near:
                    return z
            elif not z.default and z.x_min <= x <= z.x_max and z.y_min <= y <= z.y_max:
                return z
        return next(z for z in self.zones if z.default)

    def pose_for_zone(self, zone_id: str, alt_m: float = 40.0) -> dict:
        """Inverse of zone lookup: a drone pose whose camera looks at the zone centre.

        Used by the live frame injector (user picks a zone) and by tests.
        """
        bx0, by0, bx1, by1 = self.bounds
        cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
        z = self.by_id.get(zone_id)
        if zone_id == "perimeter":
            tx, ty = bx1 - 4, cy
        elif z is None or z.default or z.band_m or zone_id == "offsite":
            tx, ty = cx, cy - 14
        else:
            tx, ty = z.center
        heading = math.degrees(math.atan2(tx - cx, ty - cy)) % 360 if (tx, ty) != (cx, cy) else 0.0
        d = self.view_offset(alt_m)
        x, y = tx - d * math.sin(math.radians(heading)), ty - d * math.cos(math.radians(heading))
        lat, lon = self.to_latlon(x, y)
        return {"lat": round(lat, 7), "lon": round(lon, 7), "alt_m": alt_m, "heading": round(heading, 1)}

    def outside_geofence(self, x: float, y: float) -> bool:
        bx0, by0, bx1, by1 = self.bounds
        g = self.geofence_buffer
        return not (bx0 - g <= x <= bx1 + g and by0 - g <= y <= by1 + g)

    def zone_name(self, zone_id: str) -> str:
        z = self.by_id.get(zone_id)
        return z.name if z else zone_id.replace("_", " ").title()

    def zone_from_text(self, text: str) -> Optional[str]:
        """Last-resort zone hint from words in the description."""
        t = text.lower()
        hints = {
            "main_gate": ["gate", "entrance"],
            "garage": ["garage"],
            "generator": ["generator"],
            "parking": ["parking", "car park"],
            "roof": ["roof", "warehouse"],
            "garden": ["garden", "lawn"],
            "perimeter": ["fence", "perimeter", "wall"],
            "dock": ["dock"],
        }
        for zid, words in hints.items():
            if any(w in t for w in words):
                return zid
        return None


class ZoneResolver:
    """Stateful resolver: carries the last good fix forward over short telemetry gaps."""

    CARRY_FORWARD = timedelta(minutes=3)

    def __init__(self, pmap: PropertyMap):
        self.pmap = pmap
        self.last_fix: Optional[ZoneFix] = None
        self.last_ts: Optional[datetime] = None

    def resolve(self, telemetry: Optional[Telemetry], ts: datetime, description: str) -> ZoneFix:
        t = telemetry
        has_pos = (
            t is not None and t.gps_fix and t.lat is not None and t.lon is not None
            and t.alt_m is not None and t.heading is not None
        )
        if has_pos:
            x, y = self.pmap.to_local(t.lat, t.lon)
            vx, vy = self.pmap.view_point(x, y, t.alt_m, t.heading)
            zone = self.pmap.zone_at(vx, vy)
            fix = ZoneFix(
                zone_id=zone.id, zone_name=zone.name, source="telemetry",
                x=round(x, 1), y=round(y, 1), view_x=round(vx, 1), view_y=round(vy, 1),
                geofence_breach=self.pmap.outside_geofence(x, y),
            )
            self.last_fix, self.last_ts = fix, ts
            return fix

        gps_lost = t is not None and (not t.gps_fix or t.lat is None)
        # Short gap: the drone was hovering, so assume it still sees the same zone.
        if self.last_fix and self.last_ts and abs(ts - self.last_ts) <= self.CARRY_FORWARD:
            return self.last_fix.model_copy(update={"source": "carried_forward", "gps_lost": gps_lost,
                                                     "geofence_breach": False})
        hint = self.pmap.zone_from_text(description)
        if hint:
            return ZoneFix(zone_id=hint, zone_name=self.pmap.zone_name(hint), source="text_hint",
                           gps_lost=gps_lost)
        return ZoneFix(zone_id="unknown", zone_name="Unknown", source="unknown", gps_lost=gps_lost)
