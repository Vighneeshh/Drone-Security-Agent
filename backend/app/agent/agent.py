"""Follow-up Q&A agent ("What objects were in the video?", "Show all truck events").

LLM mode: a small ReAct loop using structured JSON output. Each step the model
either calls one tool (with JSON args) or gives a final answer citing frame ids.
This is provider-neutral (works with Gemini, OpenAI or Groq), so we don't depend on
one vendor's function-calling format. Capped at 4 tool calls.

Offline mode: keyword intent routing to the same tools + templated answers.
Either way, answers carry clickable frame citations.
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.agent.tools import TOOL_SPECS, AgentTools
from app.llm.client import LLMClient

SYSTEM = f"""You are the analyst agent for a drone that patrols a fixed property. Answer the operator's
question using ONLY tool results. Plan briefly, call tools, then answer concisely (2-6 sentences or a short list).
Cite evidence inline as [#<frame_id>] using frame ids from tool results. Times are HH:MM.
{TOOL_SPECS}
Respond with JSON: thought, action ('tool' or 'final'), tool, args_json (JSON object as a string),
answer (when final), cited_frame_ids (when final)."""


class Step(BaseModel):
    thought: str = ""
    action: Literal["tool", "final"]
    tool: Optional[str] = None
    args_json: str = "{}"
    answer: Optional[str] = None
    cited_frame_ids: list[int] = Field(default_factory=list)


class Agent:
    def __init__(self, tools: AgentTools, llm: Optional[LLMClient]):
        self.tools, self.llm = tools, llm

    def ask(self, question: str) -> dict[str, Any]:
        if self.llm and self.llm.enabled:
            out = self._llm(question)
            if out:
                return out
        return self._offline(question)

    # ---- LLM ReAct loop ---------------------------------------------------
    def _llm(self, question: str) -> Optional[dict[str, Any]]:
        reg = self.tools.registry()
        transcript = f"QUESTION: {question}\n"
        trace = []
        for _ in range(5):
            step = self.llm.json("agent.v1", SYSTEM, transcript, Step)
            if step is None:
                return None
            if step["action"] == "final" or len(trace) >= 4:
                answer = step.get("answer") or "I could not find an answer in the indexed frames."
                ids = set(step.get("cited_frame_ids") or []) | {int(x) for x in re.findall(r"\[#(\d+)\]", answer)}
                return self._package(answer, sorted(ids), trace, "llm")
            fn = reg.get(step.get("tool") or "")
            try:
                args = json.loads(step.get("args_json") or "{}")
                result = fn(**args) if fn else {"error": f"unknown tool {step.get('tool')}"}
            except Exception as e:  # bad args from the model: tell it, let it retry
                result = {"error": str(e)}
            obs = json.dumps(result, default=str)[:3500]
            trace.append({"tool": step.get("tool"), "args": step.get("args_json"), "thought": step.get("thought")})
            transcript += f"\nSTEP: {step.get('thought')}\nCALL {step.get('tool')}({step.get('args_json')})\nRESULT: {obs}\n"
        return None

    # ---- offline intent routing --------------------------------------------
    def _offline(self, question: str) -> dict[str, Any]:
        q = question.lower()
        t = self.tools
        if any(w in q for w in ("summar", "overview", "what happened", "recap")):
            s = t.summarize_video()
            return self._package(f"{s['one_sentence']} {s['detailed']}", [], [{"tool": "summarize_video"}], "offline")
        if any(w in q for w in ("what objects", "which objects", "what did you see", "what was seen", "objects")):
            r = t.list_objects()
            by = ", ".join(f"{n} {k} sightings" for k, n in r["by_type"].items() if k != "gate")
            top = "; ".join(f"{o['label']} ({o['sightings']}×, {o['first']}–{o['last']})"
                            for o in r["objects"] if o["type"] != "gate")
            frames = t.query_frames()["frames"]
            ids = [f["frame_id"] for f in frames if f["objects"]][:6]
            return self._package(f"Objects in the video: {by}. Most frequent: {top}.", ids,
                                 [{"tool": "list_objects"}], "offline")
        m = re.search(r"(how many times|visits?|enter(?:ed)?|came back|come back|history of|timeline)", q)
        if m:
            words = [w for w in re.findall(r"[a-z0-9\-]+", q) if w not in _STOP][:3]
            r = t.entity_history(" ".join(words))
            if r["count"] == 0 and words:
                r = t.entity_history(words[-1])
            if r["count"]:
                e = r["entities"][0]
                ans = (f"{e['label']} was seen on {e['visits']} visit(s): {', '.join(e['visit_times'])}, "
                       f"in zones {', '.join(e['zones'])}." + "".join(f" [#{f}]" for f in e["first_frames"]))
                return self._package(ans, e["first_frames"], [{"tool": "entity_history", "args": words}], "offline")
        if any(w in q for w in ("alert", "unusual", "suspicious", "anomal", "wrong", "incident", "danger",
                                "concern", "threat", "emergency")):
            r = t.get_alerts("MEDIUM" if "unusual" in q or "suspicious" in q else "LOW")
            alerts = r["alerts"]
            if "night" in q:
                alerts = [a for a in alerts if a["time"] >= "21:00" or a["time"] < "06:00"] or alerts
            if not alerts:
                return self._package("Nothing unusual: no alerts at that level were raised.", [],
                                     [{"tool": "get_alerts"}], "offline")
            lines = [f"{a['time']} [{a['severity']}] {a['message']} → {a['recommendation']} [#{a['frame_ids'][0]}]"
                     for a in alerts[:6]]
            ids = [a["frame_ids"][0] for a in alerts[:6]]
            return self._package(f"{len(alerts)} alert(s):\n- " + "\n- ".join(lines), ids,
                                 [{"tool": "get_alerts"}], "offline")
        r = t.search_frames(question)
        frames = sorted(r["frames"], key=lambda f: (f["date"], f["time"])) if re.search(r"(all|every|list)", q)             else r["frames"]
        if not frames:
            return self._package("I found no indexed frames matching that.", [], [{"tool": "search_frames"}], "offline")
        u = r["understood"]
        scope = " ".join(x for x in [u.get("object") or "", f"at {u['zone']}" if u.get("zone") else "",
                                     f"between {u['window'][0]} and {u['window'][1]}" if u.get("window") else ""] if x)
        lines = [f"{f['time']} @ {f['zone']}: {f['description']} [#{f['frame_id']}]" for f in frames[:8]]
        return self._package(f"{r['count']} matching frame(s){' (' + scope + ')' if scope else ''}:\n- " +
                             "\n- ".join(lines), [f["frame_id"] for f in frames[:8]],
                             [{"tool": "search_frames", "args": question}], "offline")

    def _package(self, answer: str, ids: list[int], trace: list, mode: str) -> dict[str, Any]:
        frames = self.tools.store.query_frames(self.tools.run_id, frame_ids=ids, limit=50) if ids else []
        cites = [{"frame_id": f["frame_id"], "ts": f["ts"], "zone": f["zone_name"], "description": f["description"]}
                 for f in frames]
        return {"answer": answer, "citations": cites, "tool_calls": trace, "mode": mode}


_STOP = {"how", "many", "times", "did", "the", "a", "an", "visit", "visits", "enter", "entered", "come", "came",
         "back", "was", "is", "history", "of", "timeline", "show", "me", "what", "when", "today", "in", "at", "seen",
         "has", "have", "been"}
