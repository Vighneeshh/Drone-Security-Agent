"""Evaluation harness: replay every scenario and score the agent against ground truth.

Metrics
  * alert precision / recall / F1, overall and per alert type. A raised alert
    matches a ground-truth alert with the same rule, the same zone (when the
    ground truth names one) and a first timestamp within +/-10 minutes;
    matching is one-to-one.
  * severity accuracy: of matched alerts, how many reached the expected peak severity
  * entity checks: expected entities exist with the expected visit counts
  * zone-fusion accuracy: zone recovered from telemetry vs the generator's hidden truth
  * alert hygiene: raw rule triggers vs alerts shown (dedup reduction)
  * latency per frame, and in LLM mode the share of frames sent to the LLM

Usage:  python scripts/run_eval.py [--mode offline|llm|both]
Writes data/eval/eval_report_<mode>.json and data/eval/eval_report.json (both modes combined).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOL_S = 600


def score_scenario(name: str, mode: str) -> dict:
    from app.config import get_settings
    from app.index.store import Store
    from app.ingest.frames import load_source
    from app.llm.client import LLMClient
    from app.pipeline import Pipeline

    settings = get_settings()
    meta, frames = load_source(f"scenario:{name}")
    p = Pipeline(f"eval-{name}", store=Store(":memory:"), settings=settings, llm=LLMClient(settings))
    zone_hits = zone_total = 0
    for f in frames:
        r = p.process(f)
        truth = f.get("_zone_truth")
        if truth and f.get("telemetry"):
            zone_total += 1
            zone_hits += r.zone.zone_id == truth
    gt = meta["ground_truth"]
    raised = list(p.engine.alerts)
    expected = gt["expected_alerts"]
    used: set[int] = set()
    matches = []
    for g in expected:
        gts = datetime.fromisoformat(g["ts"])
        best = None
        for i, a in enumerate(raised):
            if i in used or a.rule_id != g["rule_id"]:
                continue
            if g["zone"] and a.zone_id != g["zone"]:
                continue
            dt = abs((a.first_ts - gts).total_seconds())
            if dt <= TOL_S and (best is None or dt < best[1]):
                best = (i, dt)
        if best:
            used.add(best[0])
            a = raised[best[0]]
            matches.append({"rule_id": g["rule_id"], "zone": g["zone"], "expected_ts": g["ts"],
                            "raised_ts": a.first_ts.isoformat(), "expected_severity": g["max_severity"],
                            "raised_severity": a.severity.name,
                            "severity_ok": a.severity.name == g["max_severity"]})
    false_pos = [{"rule_id": a.rule_id, "zone": a.zone_id, "ts": a.first_ts.isoformat(), "message": a.message}
                 for i, a in enumerate(raised) if i not in used]
    missed = [g for g in expected if not any(m["expected_ts"] == g["ts"] and m["rule_id"] == g["rule_id"]
                                             and m["zone"] == g["zone"] for m in matches)]
    # entity expectations
    ent_checks = []
    for exp in gt.get("expected_entities", []):
        words = exp["label"].lower().split()
        found = [e for e in p.tracker.tracked()
                 if e.type == exp["type"] and all(w in e.label.lower() for w in words)]
        ok = len(found) == 1 and len(found[0].visits) == exp["visits"]
        ent_checks.append({"label": exp["label"], "expected_visits": exp["visits"],
                           "found_entities": len(found), "visits": [len(e.visits) for e in found], "ok": ok})
    per_rule: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for m in matches:
        per_rule[m["rule_id"]]["tp"] += 1
    for fp in false_pos:
        per_rule[fp["rule_id"]]["fp"] += 1
    for g in missed:
        per_rule[g["rule_id"]]["fn"] += 1
    return {
        "scenario": name, "frames": len(frames), "expected": len(expected), "raised": len(raised),
        "tp": len(matches), "fp": len(false_pos), "fn": len(missed), "per_rule": dict(per_rule),
        "matches": matches, "false_positives": false_pos, "missed": missed, "entities": ent_checks,
        "zone_accuracy": round(zone_hits / zone_total, 4) if zone_total else None,
        "raw_triggers": p.raw_triggers, "duplicates_absorbed": p.engine.suppressed,
        "latency_ms": {"mean": round(statistics.mean(p.latencies), 3),
                       "p95": round(sorted(p.latencies)[int(0.95 * (len(p.latencies) - 1))], 3)},
        "llm_frames": p.analyzer.stats["llm_frames"], "llm_stats": dict(p.llm.stats),
        "alerts": [a.public() for a in raised],
    }


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3), "tp": tp, "fp": fp, "fn": fn}


def run(mode: str) -> dict:
    os.environ["FORCE_OFFLINE"] = "true" if mode == "offline" else "false"
    from app.config import get_settings
    get_settings.cache_clear()
    if mode == "llm" and not get_settings().llm_enabled:
        print("LLM mode requested but no API key configured; skipping.")
        return {}
    names = [p.stem for p in sorted((get_settings().data_dir / "scenarios").glob("*.json"))]
    results = [score_scenario(n, mode) for n in names]
    agg = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for r in results:
        for rule, c in r["per_rule"].items():
            for k in c:
                agg[rule][k] += c[k]
    tp, fp, fn = (sum(r[k] for r in results) for k in ("tp", "fp", "fn"))
    sev = [m["severity_ok"] for r in results for m in r["matches"]]
    ents = [e["ok"] for r in results for e in r["entities"]]
    zones = [r["zone_accuracy"] for r in results if r["zone_accuracy"] is not None]
    report = {
        "mode": mode, "generated_at": datetime.now().isoformat(timespec="seconds"),
        "overall": prf(tp, fp, fn),
        "per_rule": {k: prf(**v) for k, v in sorted(agg.items())},
        "severity_accuracy": round(sum(sev) / len(sev), 3) if sev else None,
        "entity_accuracy": round(sum(ents) / len(ents), 3) if ents else None,
        "zone_accuracy": round(statistics.mean(zones), 4) if zones else None,
        "dedup": {"raw_triggers": sum(r["raw_triggers"] for r in results),
                  "alerts": sum(r["raised"] for r in results),
                  "absorbed": sum(r["duplicates_absorbed"] for r in results)},
        "latency_ms_mean": round(statistics.mean(r["latency_ms"]["mean"] for r in results), 3),
        "frames": sum(r["frames"] for r in results),
        "llm_frames": sum(r["llm_frames"] for r in results),
        "scenarios": [{k: v for k, v in r.items() if k != "alerts"} | {"metrics": prf(r["tp"], r["fp"], r["fn"])}
                      for r in results],
    }
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="both", choices=["offline", "llm", "both"])
    args = ap.parse_args()
    from app.config import ROOT
    out_dir = ROOT / "data" / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    modes = ["offline", "llm"] if args.mode == "both" else [args.mode]
    for m in modes:
        rep = run(m)
        if not rep:
            continue
        (out_dir / f"eval_report_{m}.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
        o = rep["overall"]
        print(f"\n== {m.upper()} ==  P={o['precision']} R={o['recall']} F1={o['f1']}  "
              f"severity_acc={rep['severity_accuracy']} entity_acc={rep['entity_accuracy']} "
              f"zone_acc={rep['zone_accuracy']} latency={rep['latency_ms_mean']}ms/frame "
              f"llm_frames={rep['llm_frames']}/{rep['frames']}")
        for s in rep["scenarios"]:
            mt = s["metrics"]
            print(f"  {s['scenario']:18s} P={mt['precision']:.2f} R={mt['recall']:.2f} F1={mt['f1']:.2f} "
                  f"raised={s['raised']} expected={s['expected']} entities_ok={all(e['ok'] for e in s['entities'])}")
            for fp in s["false_positives"]:
                print(f"     FP {fp['rule_id']} {fp['zone']} {fp['ts']}: {fp['message']}")
            for g in s["missed"]:
                print(f"     MISS {g['rule_id']} {g['zone']} {g['ts']}")
    combined = {}
    for m in ("offline", "llm"):
        p = out_dir / f"eval_report_{m}.json"
        if p.exists():
            combined[m] = json.loads(p.read_text(encoding="utf-8"))
    (out_dir / "eval_report.json").write_text(json.dumps(combined, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
