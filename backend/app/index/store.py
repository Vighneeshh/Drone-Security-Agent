"""Frame-by-frame index in SQLite.

Tables: runs, frames (one row per frame), frame_objects (one row per detected
object, indexed by type/subtype/zone/time for "show all truck events"), events
(the log), alerts, entities, and frames_fts (FTS5 full-text index over frame
descriptions + labels for keyword/semantic search).

Plain sqlite3 instead of an ORM: the schema is small, FTS5 needs raw SQL anyway,
and it keeps the container lean. Migration path: Postgres + TimescaleDB.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, source TEXT, kind TEXT, title TEXT, mode TEXT, status TEXT,
  created_at TEXT, frames_total INTEGER DEFAULT 0, frames_done INTEGER DEFAULT 0, meta TEXT);
CREATE TABLE IF NOT EXISTS frames (
  run_id TEXT, frame_id INTEGER, ts TEXT, zone TEXT, zone_name TEXT, zone_source TEXT,
  description TEXT, labels TEXT, objects TEXT, telemetry TEXT, detections TEXT, thumbnail TEXT,
  perception TEXT, alert_count INTEGER DEFAULT 0, pos TEXT, warnings TEXT, PRIMARY KEY (run_id, frame_id));
CREATE INDEX IF NOT EXISTS ix_frames_ts ON frames(run_id, ts);
CREATE INDEX IF NOT EXISTS ix_frames_zone ON frames(run_id, zone);
CREATE TABLE IF NOT EXISTS frame_objects (
  run_id TEXT, frame_id INTEGER, ts TEXT, object_type TEXT, subtype TEXT, label TEXT,
  entity_id TEXT, zone TEXT, action TEXT, confidence REAL);
CREATE INDEX IF NOT EXISTS ix_obj_type ON frame_objects(run_id, object_type, ts);
CREATE INDEX IF NOT EXISTS ix_obj_sub ON frame_objects(run_id, subtype, ts);
CREATE INDEX IF NOT EXISTS ix_obj_zone ON frame_objects(run_id, zone, ts);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, frame_id INTEGER, kind TEXT,
  message TEXT, entity_id TEXT, zone TEXT, severity TEXT);
CREATE INDEX IF NOT EXISTS ix_events ON events(run_id, ts);
CREATE TABLE IF NOT EXISTS alerts (
  id TEXT PRIMARY KEY, run_id TEXT, rule_id TEXT, severity TEXT, first_ts TEXT, status TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS ix_alerts ON alerts(run_id, first_ts);
CREATE TABLE IF NOT EXISTS entities (
  run_id TEXT, id TEXT, type TEXT, label TEXT, body TEXT, PRIMARY KEY (run_id, id));
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(
  run_id UNINDEXED, frame_id UNINDEXED, description, labels, zone_name, tokenize='porter');
"""


class Store:
    """Thread-safe wrapper around one SQLite connection."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.execute("PRAGMA journal_mode=WAL") if self.path != ":memory:" else None

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def _x(self, sql: str, args: tuple = ()) -> None:
        with self.lock:
            self.conn.execute(sql, args)
            self.conn.commit()

    # ---- runs ------------------------------------------------------------
    def create_run(self, run_id: str, source: str, kind: str, title: str, mode: str, total: int, meta: dict) -> None:
        self._x("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                (run_id, source, kind, title, mode, "running", datetime.now(timezone.utc).isoformat(), total, 0,
                 json.dumps(meta)))

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self._x(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), run_id))

    def runs(self) -> list[dict]:
        rows = self._q("SELECT * FROM runs ORDER BY created_at DESC")
        return [dict(r) | {"meta": json.loads(r["meta"] or "{}")} for r in rows]

    def run(self, run_id: str) -> Optional[dict]:
        rows = self._q("SELECT * FROM runs WHERE id=?", (run_id,))
        return dict(rows[0]) | {"meta": json.loads(rows[0]["meta"] or "{}")} if rows else None

    # ---- writes ----------------------------------------------------------
    def add_frame(self, run_id: str, r: dict[str, Any]) -> None:
        """r is a FrameResult dumped to JSON-able dict."""
        dets = r["detections"]
        labels = ", ".join(d["label"] for d in dets)
        objects = ",".join(sorted({d["type"] for d in dets} | {d["subtype"] for d in dets if d.get("subtype")}))
        alert_count = len(r["new_alerts"])
        with self.lock:
            c = self.conn
            z = r["zone"]
            pos = {"x": z.get("x"), "y": z.get("y"), "vx": z.get("view_x"), "vy": z.get("view_y")}
            c.execute("INSERT OR REPLACE INTO frames VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (run_id, r["frame_id"], r["ts"], r["zone"]["zone_id"], r["zone"]["zone_name"],
                       r["zone"]["source"], r["description"], labels, objects,
                       json.dumps(r["telemetry"]), json.dumps(dets), r.get("thumbnail"),
                       r["perception_source"], alert_count, json.dumps(pos), json.dumps(r.get("warnings", []))))
            c.executemany("INSERT INTO frame_objects VALUES (?,?,?,?,?,?,?,?,?,?)",
                          [(run_id, r["frame_id"], r["ts"], d["type"], d.get("subtype"), d["label"],
                            d.get("entity_id"), r["zone"]["zone_id"], d.get("action"), d["confidence"])
                           for d in dets])
            c.execute("INSERT INTO frames_fts VALUES (?,?,?,?,?)",
                      (run_id, r["frame_id"], r["description"], labels, r["zone"]["zone_name"]))
            for msg in r["logs"]:
                c.execute("INSERT INTO events (run_id, ts, frame_id, kind, message, zone) VALUES (?,?,?,?,?,?)",
                          (run_id, r["ts"], r["frame_id"], "log", msg, r["zone"]["zone_id"]))
            for a in r["new_alerts"] + r["updated_alerts"]:
                c.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,?,?)",
                          (a["id"], run_id, a["rule_id"], a["severity"], a["first_ts"], a["status"], json.dumps(a)))
            for a in r["new_alerts"]:
                c.execute("INSERT INTO events (run_id, ts, frame_id, kind, message, entity_id, zone, severity) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (run_id, r["ts"], r["frame_id"], "alert", a["message"], a.get("entity_id"),
                           a.get("zone_id"), a["severity"]))
            for w in r.get("warnings", []):
                c.execute("INSERT INTO events (run_id, ts, frame_id, kind, message, zone) VALUES (?,?,?,?,?,?)",
                          (run_id, r["ts"], r["frame_id"], "warning", w, r["zone"]["zone_id"]))
            c.execute("UPDATE runs SET frames_done = frames_done + 1 WHERE id=?", (run_id,))
            c.commit()

    def upsert_alert(self, run_id: str, a: dict) -> None:
        self._x("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,?,?)",
                (a["id"], run_id, a["rule_id"], a["severity"], a["first_ts"], a["status"], json.dumps(a)))

    def upsert_entities(self, run_id: str, entities: list[dict]) -> None:
        with self.lock:
            self.conn.executemany("INSERT OR REPLACE INTO entities VALUES (?,?,?,?,?)",
                                  [(run_id, e["id"], e["type"], e["label"], json.dumps(e)) for e in entities])
            self.conn.commit()

    # ---- reads -----------------------------------------------------------
    def query_frames(self, run_id: str, ts_from: Optional[str] = None, ts_to: Optional[str] = None,
                     obj: Optional[str] = None, zone: Optional[str] = None, limit: int = 500,
                     frame_ids: Optional[list[int]] = None) -> list[dict]:
        """Frames filtered by time range, object (type, subtype or label word) and zone."""
        sql = "SELECT * FROM frames f WHERE run_id=?"
        args: list[Any] = [run_id]
        if ts_from:
            sql += " AND ts >= ?"
            args.append(ts_from)
        if ts_to:
            sql += " AND ts <= ?"
            args.append(ts_to)
        if zone:
            sql += " AND zone = ?"
            args.append(zone)
        if obj:
            o = obj.lower().rstrip("s") if obj.lower() not in ("bus",) else obj.lower()
            sql += (" AND EXISTS (SELECT 1 FROM frame_objects o WHERE o.run_id=f.run_id AND o.frame_id=f.frame_id"
                    " AND (o.object_type=? OR o.subtype=? OR lower(o.label) LIKE ?))")
            args += [o, o, f"%{o}%"]
        if frame_ids is not None:
            sql += f" AND frame_id IN ({','.join('?' * len(frame_ids))})" if frame_ids else " AND 0"
            args += frame_ids
        sql += " ORDER BY ts, frame_id LIMIT ?"
        args.append(limit)
        return [self._frame_row(r) for r in self._q(sql, tuple(args))]

    @staticmethod
    def _frame_row(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["telemetry"] = json.loads(d["telemetry"]) if d["telemetry"] else None
        d["detections"] = json.loads(d["detections"]) if d["detections"] else []
        d["pos"] = json.loads(d["pos"]) if d.get("pos") else None
        d["warnings"] = json.loads(d["warnings"]) if d.get("warnings") else []
        return d

    def frame(self, run_id: str, frame_id: int) -> Optional[dict]:
        rows = self._q("SELECT * FROM frames WHERE run_id=? AND frame_id=?", (run_id, frame_id))
        return self._frame_row(rows[0]) if rows else None

    def fts(self, run_id: str, match: str, limit: int = 50) -> list[tuple[int, float]]:
        """BM25-ranked frame ids for an FTS5 MATCH expression."""
        try:
            rows = self._q("SELECT frame_id, bm25(frames_fts) AS score FROM frames_fts "
                           "WHERE frames_fts MATCH ? AND run_id=? ORDER BY score LIMIT ?", (match, run_id, limit))
        except sqlite3.OperationalError:
            return []
        return [(int(r["frame_id"]), float(r["score"])) for r in rows]

    def object_counts(self, run_id: str) -> list[dict]:
        rows = self._q("SELECT object_type, subtype, label, COUNT(*) n, COUNT(DISTINCT entity_id) ents, "
                       "MIN(ts) first, MAX(ts) last FROM frame_objects WHERE run_id=? "
                       "GROUP BY object_type, label ORDER BY n DESC", (run_id,))
        return [dict(r) for r in rows]

    def events(self, run_id: str, kind: Optional[str] = None, limit: int = 1000) -> list[dict]:
        sql, args = "SELECT * FROM events WHERE run_id=?", [run_id]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY ts, id LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self._q(sql, tuple(args))]

    def alerts(self, run_id: str) -> list[dict]:
        return [json.loads(r["body"]) for r in self._q("SELECT body FROM alerts WHERE run_id=? ORDER BY first_ts",
                                                        (run_id,))]

    def entities(self, run_id: str) -> list[dict]:
        return [json.loads(r["body"]) for r in self._q("SELECT body FROM entities WHERE run_id=?", (run_id,))]

    def stats(self, run_id: str) -> dict:
        f = self._q("SELECT COUNT(*) n, MIN(ts) a, MAX(ts) b FROM frames WHERE run_id=?", (run_id,))[0]
        sev = {r["severity"]: r["n"] for r in
               self._q("SELECT severity, COUNT(*) n FROM alerts WHERE run_id=? GROUP BY severity", (run_id,))}
        ents = {r["type"]: r["n"] for r in
                self._q("SELECT type, COUNT(*) n FROM entities WHERE run_id=? GROUP BY type", (run_id,))}
        src = {r["perception"]: r["n"] for r in
               self._q("SELECT perception, COUNT(*) n FROM frames WHERE run_id=? GROUP BY perception", (run_id,))}
        return {"frames": f["n"], "from": f["a"], "to": f["b"], "alerts_by_severity": sev,
                "entities_by_type": ents, "perception_sources": src}
