"""Learn the property's normal pattern from the 7 history days -> data/baseline.json.

Runs the SAME offline perception and telemetry->zone fusion the live agent uses,
so the baseline is built from what the agent would actually have perceived.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ROOT  # noqa: E402
from app.ingest.telemetry import PropertyMap, ZoneResolver  # noqa: E402
from app.memory.baseline import Baseline  # noqa: E402
from app.models import Telemetry  # noqa: E402
from app.perception.offline import OfflineAnalyzer, normalize  # noqa: E402


def main() -> None:
    pmap = PropertyMap(ROOT / "data" / "property.yaml")
    analyzer = OfflineAnalyzer()
    sightings = []
    files = sorted((ROOT / "data" / "history").glob("*.json"))
    for f in files:
        resolver = ZoneResolver(pmap)
        for fr in json.loads(f.read_text(encoding="utf-8"))["frames"]:
            ts = datetime.fromisoformat(fr["ts"])
            tel = Telemetry(**fr["telemetry"]) if fr["telemetry"] else None
            zone = resolver.resolve(tel, ts, fr["description"])
            for d in analyzer.analyze(fr["description"])[0]:
                sightings.append((d.type, zone.zone_id, ts.hour))
    # Parser vocabulary: every word in the history days and the (non-held-out)
    # development scenarios. Frames with words outside it are routed to the LLM.
    vocab = set()
    texts = [fr["description"] for f in files for fr in json.loads(f.read_text(encoding="utf-8"))["frames"]]
    for f in sorted((ROOT / "data" / "scenarios").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        if not doc.get("holdout"):
            texts += [fr["description"] for fr in doc["frames"]]
    for t in texts:
        vocab.update(re.findall(r"[a-z][a-z\-]+", normalize(t)))
    (ROOT / "data" / "vocab.json").write_text(json.dumps(sorted(vocab)), encoding="utf-8")
    print(f"vocabulary: {len(vocab)} words")
    b = Baseline.learn(sightings, days=len(files))
    b.save(ROOT / "data" / "baseline.json")
    for typ, s in b.summary().items():
        print(f"{typ:8s} normal hours {s['normal_hours']:12s} hist={s['hist']}")


if __name__ == "__main__":
    main()
