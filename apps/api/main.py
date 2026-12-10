"""Lumen API — thin FastAPI wrapper over the engine.

uvicorn apps.api.main:app --reload --port 8000     (from repo root)
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from lumen.config import OUTPUTS
from lumen.explain.cards import card_en, card_hi
from lumen.llm.client import STATS
from lumen.pipeline import Desk
from lumen.schemas import DISCLAIMER, FeedItem, SourceType

app = FastAPI(title="Lumen API", description="Educational AI research desk. Not investment advice.")
# Only the site itself (and local dev) may call the API from a browser. Override with LUMEN_CORS=a,b,c.
DEFAULT_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000,https://tanmaymahajan26.github.io"
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("LUMEN_CORS", DEFAULT_ORIGINS).split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

FEED_MAX_CHARS = int(os.getenv("LUMEN_FEED_MAX_CHARS", "5000"))
FEED_RATE = int(os.getenv("LUMEN_FEED_RATE", "10"))  # feed items per client per minute
_hits: dict[str, deque] = defaultdict(deque)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


def _rate_limit(client: str) -> None:
    """Sliding one-minute window per client: each feed item can trigger paid LLM calls."""
    now = time.monotonic()
    q = _hits[client]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= FEED_RATE:
        raise HTTPException(429, f"Too many feed items: at most {FEED_RATE} per minute. Try again shortly.")
    q.append(now)


_desk: Desk | None = None
_lock = threading.RLock()


def desk() -> Desk:
    global _desk
    if _desk is None:
        with _lock:
            if _desk is None:
                use_llm = os.getenv("LUMEN_USE_LLM", "1") == "1"
                d = Desk.load(use_llm=use_llm)
                d.run_all()  # cached after first run
                _desk = d
    return _desk


@app.get("/health")
def health():
    return {"ok": True, "disclaimer": DISCLAIMER}


@app.get("/companies")
def companies():
    d = desk()
    return [
        {
            "company": f.company,
            "sector": f.sector,
            "p": f.p_beat_index,
            "band": [f.band_low, f.band_high],
            "abstained": f.abstained,
            "n_claims": len(f.claims),
            "n_dropped": len(f.dropped_claims),
            "citation_pass_rate": f.citation_pass_rate,
            "verdict": card_en(f)["verdict"],
        }
        for f in sorted(d.forecasts.values(), key=lambda f: -f.p_beat_index)
    ]


@app.get("/forecasts/{company}")
def forecast(company: str):
    d = desk()
    f = d.forecasts.get(company)
    if not f:
        raise HTTPException(404, "unknown company")
    passages = {
        c.chunk_id: d.store.by_id[c.chunk_id].model_dump(mode="json")
        for c in f.claims + f.dropped_claims
        if c.chunk_id in d.store.by_id
    }
    return {"forecast": f.model_dump(mode="json"), "card_en": card_en(f), "card_hi": card_hi(f), "passages": passages}


@app.get("/portfolio")
def portfolio():
    return desk().portfolio().model_dump(mode="json") | {"disclaimer": DISCLAIMER}


class FeedIn(BaseModel):
    source_type: SourceType = SourceType.NEWS
    text: str = Field(min_length=1, max_length=FEED_MAX_CHARS)
    company: str | None = Field(default=None, max_length=40, pattern=r"^[A-Za-z0-9&\-_. ]*$")
    author: str | None = Field(default=None, max_length=80)
    title: str = Field(default="", max_length=300)


@app.post("/feed")
def add_feed(body: FeedIn, request: Request):
    """Judges add an item here and the desk re-runs live. Size-capped and rate-limited per client."""
    _rate_limit(request.client.host if request.client else "unknown")
    if not body.text.strip():
        raise HTTPException(422, "text is empty")
    item = FeedItem(item_id=f"live-{uuid.uuid4().hex[:8]}", ts=datetime.now(), **body.model_dump())
    with _lock:
        res = desk().apply_feed_item(item)
    return res.model_dump(mode="json")


@app.get("/quarantine")
def quarantine():
    """Newest first. Each record: item, verdict, stage, layer, flagged_at, highlights [[start, end], ...]."""
    return desk().quarantine.to_json()


@app.get("/snapshot")
def snapshot():
    """Where today's data came from: sources, fetch time, file fingerprints, and whether they still match."""
    from lumen.config import DATA_RAW
    from lumen.ingest.live import has_snapshot, verify_snapshot

    if not has_snapshot(DATA_RAW):
        return {"ok": False, "message": "No live snapshot found; the desk is running on local files."}
    return verify_snapshot(DATA_RAW)


@app.get("/evals")
def evals():
    d = desk()
    out = {"llm_usage": STATS, "quarantine": d.quarantine.stats(), "citations": d.citation_stats()}
    for name in ("backtest.json", "redteam.json"):
        p = OUTPUTS / name
        if p.exists():
            out[name.removesuffix(".json")] = json.loads(p.read_text(encoding="utf-8"))
    p = OUTPUTS / "citations.json"
    if out["citations"].get("pass_rate") is None and p.exists():  # LLM-off server: show the precomputed run
        out["citations"] = json.loads(p.read_text(encoding="utf-8"))
    return out
