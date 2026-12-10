"""Frame sources: simulated scenario JSON, preprocessed real video, or live injection."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import get_settings


def list_sources() -> list[dict[str, Any]]:
    """Every replayable source: scenarios first, then preprocessed videos."""
    d = get_settings().data_dir
    out = []
    for p in sorted((d / "scenarios").glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        out.append({"id": f"scenario:{doc['name']}", "kind": "scenario", "name": doc["name"], "title": doc["title"],
                    "description": doc["description"], "frames": len(doc["frames"])})
    for p in sorted((d / "videos").glob("*/meta.json")):
        meta = json.loads(p.read_text(encoding="utf-8"))
        n = sum(1 for _ in (p.parent / "frames.jsonl").open(encoding="utf-8"))
        out.append({"id": f"video:{p.parent.name}", "kind": "video", "name": p.parent.name,
                    "title": meta.get("title", p.parent.name), "description": meta.get("description", ""),
                    "frames": n, "meta": meta})
    return out


def load_source(source_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return (metadata, raw frame dicts) for a source id like 'scenario:night_intruder'."""
    kind, name = source_id.split(":", 1)
    d = get_settings().data_dir
    if kind == "scenario":
        doc = json.loads((d / "scenarios" / f"{name}.json").read_text(encoding="utf-8"))
        meta = {k: doc[k] for k in ("name", "title", "description")} | {"ground_truth": doc.get("ground_truth")}
        return meta, doc["frames"]
    if kind == "video":
        vdir = d / "videos" / name
        meta = json.loads((vdir / "meta.json").read_text(encoding="utf-8"))
        frames = [json.loads(line) for line in (vdir / "frames.jsonl").open(encoding="utf-8") if line.strip()]
        return meta, frames
    raise ValueError(f"unknown source {source_id}")
