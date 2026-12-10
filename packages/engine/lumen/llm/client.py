"""Provider-agnostic LLM client with a SQLite disk cache.

Uses LiteLLM so any provider works by changing the model string in .env, e.g.
  gemini/gemini-2.5-flash, groq/llama-3.3-70b-versatile, openai/gpt-4o-mini
Every call is cached on (model, system, prompt, temperature) so live re-runs are cheap.

Design rules
- Never crash the live demo: callers catch `LLMError` and fall back to deterministic behaviour.
- `LUMEN_USE_LLM=0` disables network calls entirely (cache hits still served).
- Tests / offline evals inject a fake model with `set_backend(fn)`; no network needed.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from typing import Any

from lumen.config import CACHE_DB

_lock = threading.Lock()
_con: sqlite3.Connection | None = None
_backend: Callable[[str, str, str], str] | None = None  # (model, system, prompt) -> text

STATS: dict[str, float] = {
    "calls": 0,
    "cache_hits": 0,
    "errors": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "cost_usd": 0.0,
}
TIMEOUT_S = float(os.getenv("LUMEN_LLM_TIMEOUT", 60))


class LLMError(RuntimeError):
    """Raised when the model is unavailable, disabled or returns unusable output."""


RETRIES = int(os.getenv("LUMEN_LLM_RETRIES", "6"))


def set_backend(fn: Callable[[str, str, str], str] | None) -> None:
    """Route completions to `fn(model, system, prompt) -> text` (tests, offline evals). None = LiteLLM."""
    global _backend
    _backend = fn


def llm_enabled() -> bool:
    return _backend is not None or os.getenv("LUMEN_USE_LLM", "1") == "1"


def reset_stats() -> None:
    for k in STATS:
        STATS[k] = 0


def _db() -> sqlite3.Connection:
    global _con
    if _con is None:
        CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
        _con = sqlite3.connect(CACHE_DB, check_same_thread=False, timeout=30)
        _con.execute("PRAGMA journal_mode=WAL")
        _con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, ts REAL)")
    return _con


def _key(model: str, system: str, prompt: str, temperature: float) -> str:
    return hashlib.sha256(json.dumps([model, system, prompt, temperature]).encode()).hexdigest()


def _cache_get(k: str) -> str | None:
    with _lock:
        row = _db().execute("SELECT v FROM cache WHERE k=?", (k,)).fetchone()
    return row[0] if row else None


def _cache_put(k: str, v: str) -> None:
    with _lock:
        con = _db()
        con.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (k, v, time.time()))
        con.commit()


REASONING_MODELS = ("gpt-oss", "o3", "o4-mini", "qwen3", "deepseek-r1")


def _reasoning_kw(model: str, max_tokens: int) -> dict:
    """Reasoning models spend hidden tokens before answering: keep effort low and leave room for the JSON."""
    if not any(m in model for m in REASONING_MODELS):
        return {}
    return {"reasoning_effort": os.getenv("LUMEN_REASONING_EFFORT", "low"), "max_tokens": max_tokens * 3}


def _call_litellm(model: str, system: str, prompt: str, temperature: float, max_tokens: int) -> str:
    import litellm  # lazy: tests and --no-llm runs never import it

    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            kw = {"max_tokens": max_tokens, **_reasoning_kw(model, max_tokens)}
            resp = litellm.completion(model=model, messages=msgs, temperature=temperature, timeout=TIMEOUT_S, **kw)
            break
        except Exception as e:  # noqa: BLE001 — rate limits, timeouts, provider hiccups
            last = e
            if attempt < RETRIES - 1:
                # Free tiers limit tokens per minute: wait out a rate limit instead of failing the company.
                rate_limited = "rate" in str(e).lower() or "429" in str(e)
                time.sleep(min(60, 10 * (attempt + 1)) if rate_limited else 2**attempt)
    else:
        raise LLMError(f"{model} failed after retries: {last}")
    usage = getattr(resp, "usage", None)
    if usage:
        STATS["prompt_tokens"] += getattr(usage, "prompt_tokens", 0) or 0
        STATS["completion_tokens"] += getattr(usage, "completion_tokens", 0) or 0
    with contextlib.suppress(Exception):  # unknown model pricing (e.g. free tiers): cost stays 0
        STATS["cost_usd"] += float(litellm.completion_cost(completion_response=resp) or 0.0)
    return resp.choices[0].message.content or ""


def complete(model: str, prompt: str, system: str = "", temperature: float = 0.0, max_tokens: int = 1500) -> str:
    k = _key(model, system, prompt, temperature)
    hit = _cache_get(k)
    if hit is not None:
        STATS["cache_hits"] += 1
        return hit
    if not llm_enabled():
        raise LLMError("LLM disabled (LUMEN_USE_LLM=0) and no cached answer")
    try:
        text = (
            _backend(model, system, prompt)
            if _backend
            else _call_litellm(model, system, prompt, temperature, max_tokens)
        )
    except LLMError:
        STATS["errors"] += 1
        raise
    except Exception as e:  # noqa: BLE001
        STATS["errors"] += 1
        raise LLMError(str(e)) from e
    STATS["calls"] += 1
    if text.strip():
        _cache_put(k, text)
    return text


# ---------------------------------------------------------------- JSON handling
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def _balanced(body: str) -> str | None:
    """First balanced {...} or [...] block, string-aware."""
    starts = [i for i in (body.find("{"), body.find("[")) if i >= 0]
    if not starts:
        return None
    i = min(starts)
    stack, in_str, esc = [], False, False
    for j in range(i, len(body)):
        ch = body[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack or stack.pop() != ch:
                return None
            if not stack:
                return body[i : j + 1]
    return None


def extract_json(text: str) -> Any:
    m = _FENCE.search(text)
    body = m.group(1) if m else text
    block = _balanced(body) or body.strip()
    try:
        return json.loads(block)
    except json.JSONDecodeError:
        repaired = re.sub(r",\s*([}\]])", r"\1", block)  # trailing commas
        repaired = re.sub(r"\bTrue\b", "true", re.sub(r"\bFalse\b", "false", repaired))
        try:
            return json.loads(repaired)
        except json.JSONDecodeError as e:
            raise LLMError(f"model did not return valid JSON: {e}") from e


def complete_json(model: str, prompt: str, system: str = "", **kw) -> Any:
    """complete() + parse. One retry with a stricter suffix (different cache key) on bad JSON."""
    try:
        return extract_json(complete(model, prompt, system=system, **kw))
    except LLMError as e:
        if "valid JSON" not in str(e):
            raise
    return extract_json(complete(model, prompt + "\n\nReturn ONLY valid minified JSON. No prose.", system=system, **kw))
