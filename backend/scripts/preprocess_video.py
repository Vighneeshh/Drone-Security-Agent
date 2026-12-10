"""Offline real-video preprocessing: drone clip -> data/videos/<name>/frames.jsonl.

Cost-aware cascade (heavy vision runs here, once, not on the server):
  1. Sample the clip at --fps.
  2. Cheap change detection: mean absolute difference of a 64x36 greyscale
     thumbnail against the last keyframe.
  3. (optional) YOLO first pass: if the set of detected classes changes, that
     also counts as a scene change.
  4. Only on a scene change: call the vision-language model (Gemini) for a rich
     caption + structured detections. Other frames reuse the last keyframe's
     result (flagged keyframe=false), so the index still has every frame.
The deployed app just replays the cached JSONL: no GPU and no per-view API cost.

The clip has no telemetry, so we simulate a patrol: the drone sweeps a list of
zones (--zones) with a draining battery. This assumption is stated in the README.

Usage:
  python scripts/preprocess_video.py --video clip.mp4 --name parking_patrol \
      --title "Aerial patrol over a parking lot" --source-url https://... --fps 1
Requires: pip install -r requirements-video.txt  (+ GEMINI_API_KEY for captions)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Optional

import cv2
import numpy as np
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ROOT, get_settings  # noqa: E402
from app.ingest.telemetry import PropertyMap  # noqa: E402

VLM_PROMPT = """You are the vision module of a security drone watching a property from above.
Describe this aerial frame for a security log. Return JSON with:
- caption: one factual sentence (<= 25 words) naming the main objects, their colours and what they are doing.
- detections: every person, vehicle, animal, hazard (smoke/fire) or open gate visible. For vehicles give
  subtype (car|truck|van|suv|motorcycle|bus), color, make/model only if clearly identifiable. For people give
  role 'person', clothing color and garment if visible, and action. Give confidence 0-1 (lower if tiny/blurry).
- threat_cue on a detection if something looks suspicious, else null.
Do not invent details you cannot see."""


class VDet(BaseModel):
    type: Literal["person", "vehicle", "animal", "hazard", "gate", "object"]
    subtype: Optional[str] = None
    color: Optional[str] = None
    make: Optional[str] = None
    model: Optional[str] = None
    garment: Optional[str] = None
    action: Optional[str] = None
    threat_cue: Optional[str] = None
    count: int = 1
    confidence: float = Field(default=0.8, ge=0, le=1)


class VFrame(BaseModel):
    caption: str
    detections: list[VDet]


class VSummary(BaseModel):
    one_sentence: str


def vlm_caption(client, model: str, jpeg: bytes) -> Optional[dict]:
    from google.genai import types
    for attempt in range(3):
        try:
            r = client.models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"), VLM_PROMPT],
                config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=VFrame,
                                                   temperature=0.2, http_options=types.HttpOptions(timeout=30000)),
            )
            return VFrame.model_validate_json(r.text).model_dump()
        except Exception as e:  # rate limit / transient
            print(f"  VLM error (attempt {attempt + 1}): {str(e)[:120]}")
            time.sleep(6 * (attempt + 1))
    return None


def to_pipeline_dets(v: dict) -> list[dict]:
    out = []
    for d in v["detections"]:
        attrs = {k: d[k] for k in ("color", "make", "model", "garment", "threat_cue") if d.get(k)}
        if d["type"] == "person":
            attrs["role"] = "person"
            if d.get("count", 1) > 1:
                attrs["count"] = str(d["count"])
        out.append({"type": d["type"], "subtype": d.get("subtype"), "attributes": attrs,
                    "action": d.get("action"), "confidence": d.get("confidence", 0.8)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--title", default="Real drone clip")
    ap.add_argument("--source-url", default="")
    ap.add_argument("--license", default="")
    ap.add_argument("--fps", type=float, default=1.0)
    ap.add_argument("--diff-threshold", type=float, default=12.0, help="mean abs diff (0-255) that counts as a scene change")
    ap.add_argument("--max-frames", type=int, default=120)
    ap.add_argument("--start", default="2026-12-09T23:40:00", help="simulated wall-clock time of the first frame")
    ap.add_argument("--time-scale", type=float, default=10.0, help="simulated seconds per real second")
    ap.add_argument("--zones", default="parking,main_gate,garage")
    ap.add_argument("--yolo", default="", help="optional ultralytics model, e.g. yolo11n.pt")
    ap.add_argument("--no-vlm", action="store_true")
    args = ap.parse_args()

    s = get_settings()
    out_dir = ROOT / "data" / "videos" / args.name
    (out_dir / "thumbs").mkdir(parents=True, exist_ok=True)
    pmap = PropertyMap(ROOT / "data" / "property.yaml")
    zones = args.zones.split(",")

    client = None
    if not args.no_vlm and s.gemini_api_key:
        from google import genai
        client = genai.Client(api_key=s.gemini_api_key)
    yolo = None
    if args.yolo:
        from ultralytics import YOLO
        yolo = YOLO(args.yolo)

    cap = cv2.VideoCapture(args.video)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
    step = max(1, int(round(src_fps / args.fps)))
    expected = max(1, min(args.max_frames, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) // step + 1))
    start = datetime.fromisoformat(args.start)
    last_key_small = None
    last_classes: set[str] = set()
    last_vlm: Optional[dict] = None
    frames, sampled, vlm_calls, idx, n = [], 0, 0, 0, 0
    while n < args.max_frames:
        ok, img = cap.read()
        if not ok:
            break
        if idx % step:
            idx += 1
            continue
        t_real = idx / src_fps
        idx += 1
        n += 1
        sampled += 1
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36)).astype(np.float32)
        diff = float(np.abs(small - last_key_small).mean()) if last_key_small is not None else 255.0
        yolo_dets, classes = None, set()
        if yolo is not None:
            res = yolo(img, verbose=False)[0]
            yolo_dets = [{"cls": res.names[int(b.cls)], "conf": round(float(b.conf), 2)} for b in res.boxes]
            classes = {d["cls"] for d in yolo_dets if d["conf"] > 0.35}
        changed = diff >= args.diff_threshold or (yolo is not None and classes != last_classes)
        h, w = img.shape[:2]
        thumb = cv2.resize(img, (480, int(480 * h / w)))
        ok_j, buf = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, 72])
        thumb_name = f"f{n:04d}.jpg"
        (out_dir / "thumbs" / thumb_name).write_bytes(buf.tobytes())
        if changed and client is not None:
            _, big = cv2.imencode(".jpg", cv2.resize(img, (960, int(960 * h / w))), [cv2.IMWRITE_JPEG_QUALITY, 85])
            v = vlm_caption(client, s.gemini_model, big.tobytes())
            vlm_calls += 1
            if v:
                last_vlm = v
            last_key_small, last_classes = small, classes
            time.sleep(4.5)  # stay under free-tier rate limits
        elif changed:
            last_key_small, last_classes = small, classes
        v = last_vlm or {"caption": "aerial view, scene not captioned (no VLM key)", "detections": []}
        zone = zones[min(len(zones) - 1, (n - 1) * len(zones) // expected)]
        tel = pmap.pose_for_zone(zone) | {"battery_pct": round(max(30, 95 - n * 0.4), 1), "wind_mps": 3.5, "gps_fix": True}
        frames.append({
            "frame_id": n, "ts": (start + timedelta(seconds=t_real * args.time_scale)).isoformat(timespec="seconds"),
            "description": v["caption"], "telemetry": tel, "thumbnail": f"{args.name}/thumbs/{thumb_name}",
            "detections": to_pipeline_dets(v), "yolo": yolo_dets, "keyframe": bool(changed),
            "vlm_called": bool(changed and client is not None), "scene_diff": round(diff, 2), "video_t": round(t_real, 2),
        })
        print(f"frame {n:3d} t={t_real:6.1f}s diff={diff:6.1f} {'VLM' if changed and client else '   '} {v['caption'][:80]}")
    cap.release()
    with (out_dir / "frames.jsonl").open("w", encoding="utf-8") as f:
        for fr in frames:
            f.write(json.dumps(fr) + "\n")

    summary = ""
    if client is not None:
        caps = "\n".join(f"{fr['ts'][11:19]} {fr['description']}" for fr in frames if fr["keyframe"])
        from google.genai import types
        try:
            r = client.models.generate_content(
                model=s.gemini_model, contents=f"Captions of keyframes from an aerial security clip:\n{caps}\n\n"
                                               "Write ONE sentence (max 30 words) summarising the video.",
                config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=VSummary))
            summary = VSummary.model_validate_json(r.text).one_sentence
        except Exception as e:
            print("summary failed:", e)
    meta = {
        "title": args.title, "source_url": args.source_url, "license": args.license,
        "description": f"Real aerial clip, sampled at {args.fps} fps. Change detection sent {vlm_calls} of {sampled} "
                       f"frames to the VLM ({100 * (1 - vlm_calls / max(1, sampled)):.0f}% fewer calls). "
                       "Telemetry is simulated (the clip has none).",
        "fps": args.fps, "sampled": sampled, "vlm_calls": vlm_calls,
        "vlm_call_reduction": round(1 - vlm_calls / max(1, sampled), 3), "one_sentence_summary": summary,
        "diff_threshold": args.diff_threshold, "yolo": args.yolo or None,
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
