"""Provider-neutral LLM client with structured output, disk cache, timeout, retry and a circuit breaker.

Every call returns None on failure instead of raising, so callers can always fall
back to the offline path. The live demo must never crash because of quota or
network problems.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional, Type

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings

log = logging.getLogger("llm")


class LLMClient:
    def __init__(self, settings: Settings):
        self.s = settings
        self.enabled = settings.llm_enabled
        self.cache_dir = settings.data_dir / "llm_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.stats = {"calls": 0, "cache_hits": 0, "failures": 0, "embed_calls": 0}
        self._fail_streak = 0
        self._open_until = 0.0
        self._lock = threading.Lock()
        self._pace_lock = threading.Lock()
        self._next_slot = 0.0
        self._gemini = None
        if self.enabled and settings.llm_provider == "gemini":
            from google import genai
            self._gemini = genai.Client(api_key=settings.gemini_api_key)

    @property
    def model(self) -> str:
        return self.s.gemini_model if self.s.llm_provider == "gemini" else self.s.openai_model

    @property
    def available(self) -> bool:
        return self.enabled and time.time() >= self._open_until

    # ---- cache -----------------------------------------------------------
    def _cache_path(self, *parts: str) -> Path:
        h = hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
        return self.cache_dir / h[:2] / f"{h}.json"

    def _cache_get(self, p: Path) -> Any:
        if p.exists():
            self.stats["cache_hits"] += 1
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    @staticmethod
    def _cache_put(p: Path, value: Any) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value), encoding="utf-8")

    def _record(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._fail_streak = 0
            else:
                self.stats["failures"] += 1
                self._fail_streak += 1
                if self._fail_streak >= 3:  # circuit breaker: stop hammering a failing API
                    self._open_until = time.time() + 60
                    self._fail_streak = 0
                    log.warning("LLM circuit open for 60 s")

    def _pace(self, max_wait_s: float = 12.0) -> bool:
        """Client-side rate limit: space calls `llm_min_interval_s` apart (free tier: 15 req/min).

        Returns False (caller falls back to offline) instead of queueing a user request for too long.
        """
        with self._pace_lock:
            now = time.time()
            slot = max(now, self._next_slot)
            if slot - now > max_wait_s:
                return False
            self._next_slot = slot + self.s.llm_min_interval_s
        if slot > now:
            time.sleep(slot - now)
        return True

    # ---- structured generation ------------------------------------------
    def json(self, purpose: str, system: str, prompt: str, schema: Type[BaseModel]) -> Optional[dict]:
        """Return a dict matching `schema`, or None (cache miss + LLM unavailable/failing)."""
        if not self.enabled:
            return None
        path = self._cache_path(purpose, self.model, system, prompt, json.dumps(schema.model_json_schema()))
        cached = self._cache_get(path)
        if cached is not None:
            return cached
        if not self.available:
            return None
        for attempt in range(self.s.llm_max_retries + 1):
            if not self._pace():
                return None
            try:
                self.stats["calls"] += 1
                raw = self._gemini_json(system, prompt, schema) if self._gemini else self._openai_json(system, prompt, schema)
                value = schema.model_validate_json(raw).model_dump()
                self._cache_put(path, value)
                self._record(True)
                return value
            except (ValidationError, ValueError) as e:
                log.warning("LLM bad output (%s): %s", purpose, e)
            except Exception as e:  # network, quota, timeout
                log.warning("LLM call failed (%s, attempt %d): %s", purpose, attempt + 1, e)
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    self._record(False)
                    self._record(False)
                    self._record(False)
                    return None
            time.sleep(0.8 * (attempt + 1))
        self._record(False)
        return None

    def _gemini_json(self, system: str, prompt: str, schema: Type[BaseModel]) -> str:
        from google.genai import types
        cfg: dict[str, Any] = dict(
            system_instruction=system, response_mime_type="application/json", response_schema=schema,
            temperature=0.2, http_options=types.HttpOptions(timeout=int(self.s.llm_timeout_s * 1000)),
        )
        if "2.5-flash" in self.model:  # older models: disable thinking for latency
            cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=0)  # latency over depth here
        resp = self._gemini.models.generate_content(model=self.model, contents=prompt,
                                                    config=types.GenerateContentConfig(**cfg))
        if not resp.text:
            raise ValueError("empty response")
        return resp.text

    def _openai_json(self, system: str, prompt: str, schema: Type[BaseModel]) -> str:
        sys = system + "\n\nRespond ONLY with JSON matching this schema:\n" + json.dumps(schema.model_json_schema())
        r = httpx.post(
            f"{self.s.openai_base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.s.openai_api_key}"},
            json={"model": self.model, "temperature": 0.2, "response_format": {"type": "json_object"},
                  "messages": [{"role": "system", "content": sys}, {"role": "user", "content": prompt}]},
            timeout=self.s.llm_timeout_s,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    # ---- embeddings ------------------------------------------------------
    def embed(self, texts: list[str]) -> Optional[list[list[float]]]:
        """Embeddings (Gemini only), cached per text. None if unavailable."""
        if not (self.enabled and self._gemini):
            return None
        out: list[Optional[list[float]]] = []
        missing: list[int] = []
        for i, t in enumerate(texts):
            v = self._cache_get(self._cache_path("embed", self.s.gemini_embed_model, t))
            out.append(v)
            if v is None:
                missing.append(i)
        if missing:
            if not self.available:
                return None
            try:
                from google.genai import types
                self.stats["embed_calls"] += 1
                resp = self._gemini.models.embed_content(
                    model=self.s.gemini_embed_model, contents=[texts[i] for i in missing],
                    config=types.EmbedContentConfig(output_dimensionality=256,
                                                    http_options=types.HttpOptions(timeout=int(self.s.llm_timeout_s * 1000))))
                for i, emb in zip(missing, resp.embeddings):
                    out[i] = list(emb.values)
                    self._cache_put(self._cache_path("embed", self.s.gemini_embed_model, texts[i]), out[i])
                self._record(True)
            except Exception as e:
                log.warning("embedding failed: %s", e)
                self._record(False)
                return None
        return out  # type: ignore[return-value]
