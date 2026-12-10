"""Lumen API — thin FastAPI wrapper over the engine. OWNER: C (A helps with deploy).

    uvicorn apps.api.main:app --reload --port 8000     (from repo root)
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from lumen.config import OUTPUTS
from lumen.explain.cards import card_en, card_hi
from lumen.llm.client import STATS
from lumen.pipeline import Desk
from lumen.schemas import DISCLAIMER, FeedItem, SourceType

app = FastAPI(title="Lumen API", description="Educational AI research desk. Not investment advice.")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("LUMEN_CORS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])

_desk: Optional[Desk] = None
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
    return [{"company": f.company, "sector": f.sector, "p": f.p_beat_index, "band": [f.band_low, f.band_high],
             "abstained": f.abstained, "n_claims": len(f.claims), "n_dropped": len(f.dropped_claims),
             "citation_pass_rate": f.citation_pass_rate, "verdict": card_en(f)["verdict"]}
            for f in sorted(d.forecasts.values(), key=lambda f: -f.p_beat_index)]


@app.get("/forecasts/{company}")
def forecast(company: str):
    d = desk()
    f = d.forecasts.get(company)
    if not f:
        raise HTTPException(404, "unknown company")
    passages = {c.chunk_id: d.store.by_id[c.chunk_id].model_dump(mode="json")
                for c in f.claims + f.dropped_claims if c.chunk_id in d.store.by_id}
    return {"forecast": f.model_dump(mode="json"), "card_en": card_en(f), "card_hi": card_hi(f), "passages": passages}


@app.get("/portfolio")
def portfolio():
    return desk().portfolio().model_dump(mode="json") | {"disclaimer": DISCLAIMER}


class FeedIn(BaseModel):
    source_type: SourceType = SourceType.NEWS
    text: str
    company: Optional[str] = None
    author: Optional[str] = None
    title: str = ""


@app.post("/feed")
def add_feed(body: FeedIn):
    """Judges add an item here and the desk re-runs live."""
    item = FeedItem(item_id=f"live-{uuid.uuid4().hex[:8]}", ts=datetime.now(), **body.model_dump())
    with _lock:
        res = desk().apply_feed_item(item)
    return res.model_dump(mode="json")


@app.get("/quarantine")
def quarantine():
    """Newest first. Each record: item, verdict, stage, layer, flagged_at, highlights [[start, end], ...]."""
    return desk().quarantine.to_json()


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
