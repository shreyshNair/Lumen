"""Lumen API — thin FastAPI wrapper over the engine.

uvicorn apps.api.main:app --reload --port 8000     (from repo root)

Production notes (see docs/DEPLOY.md):
- Run ONE worker: the desk lives in process memory. Feed items and rate limits are stored in SQLite
  (LUMEN_STATE_DB) and replayed on start, so restarts and redeploys keep state.
- The desk loads in a background thread at startup. /health is always 200 (liveness); /ready is 503 until loaded.
- LUMEN_FEED_KEY (optional) requires an X-Lumen-Key header on POST /feed.
- LUMEN_ADMIN_KEY enables POST /admin/refresh (X-Admin-Key header): fetch a fresh snapshot and reload the desk.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from apps.api.state import State
from lumen import config
from lumen.explain.cards import card_en, card_hi
from lumen.llm.client import STATS
from lumen.pipeline import Desk
from lumen.schemas import DISCLAIMER, FeedItem, SourceType, Trust

logging.basicConfig(
    level=os.getenv("LUMEN_LOG_LEVEL", "INFO"),
    format='{"time": "%(asctime)s", "level": "%(levelname)s", "logger": "%(name)s", "msg": %(message)s}',
)
log = logging.getLogger("lumen.api")

FEED_MAX_CHARS = int(os.getenv("LUMEN_FEED_MAX_CHARS", "5000"))
FEED_RATE = int(os.getenv("LUMEN_FEED_RATE", "10"))  # feed items per client per minute
FEED_KEY = os.getenv("LUMEN_FEED_KEY", "")
ADMIN_KEY = os.getenv("LUMEN_ADMIN_KEY", "")
PRELOAD = os.getenv("LUMEN_PRELOAD", "1") == "1"

_desk: Desk | None = None
_lock = threading.RLock()
_status: dict = {"loading": False, "error": None, "loaded_at": None, "last_refresh": None, "replayed": 0}
_state: State | None = None


def state() -> State:
    global _state
    if _state is None:
        _state = State()
    return _state


def _build_desk(fetch: bool = False) -> Desk:
    """Load (optionally re-fetching the live snapshot), score every company, replay stored feed items."""
    if fetch:
        from lumen.ingest.live import fetch_snapshot

        fetch_snapshot(config.DATA_RAW)
    d = Desk.load(use_llm=os.getenv("LUMEN_USE_LLM", "1") == "1")
    d.run_all()
    items = state().feed_items()
    for item in items:
        d.apply_feed_item(item)
    _status["replayed"] = len(items)
    return d


def _load_in_background(fetch: bool = False) -> None:
    """Build a new desk off the request path and swap it in atomically; on failure keep serving the old one."""

    def run() -> None:
        global _desk
        _status.update(loading=True, error=None)
        t = time.time()
        try:
            d = _build_desk(fetch=fetch)
            with _lock:
                _desk = d
            _status["loaded_at"] = datetime.now().isoformat(timespec="seconds")
            if fetch:
                _status["last_refresh"] = _status["loaded_at"]
            log.info(json.dumps(f"desk ready in {time.time() - t:.0f}s, replayed {_status['replayed']} feed items"))
        except Exception as e:  # noqa: BLE001 - report, keep the previous desk serving
            log.exception(json.dumps("desk load failed"))
            _status["error"] = f"{type(e).__name__}: {e}"
        finally:
            _status["loading"] = False

    threading.Thread(target=run, name="desk-loader", daemon=True).start()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if PRELOAD and _desk is None:
        _load_in_background()
    yield


app = FastAPI(title="Lumen API", description="Educational AI research desk. Not investment advice.", lifespan=lifespan)
# Only the site itself (and local dev) may call the API from a browser. Override with LUMEN_CORS=a,b,c.
DEFAULT_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000,https://tanmaymahajan26.github.io"
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("LUMEN_CORS", DEFAULT_ORIGINS).split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Lumen-Key", "X-Admin-Key"],
)


@app.middleware("http")
async def headers_and_logging(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    t = time.perf_counter()
    resp = await call_next(request)
    ms = (time.perf_counter() - t) * 1000
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Request-ID"] = rid
    if request.url.path not in ("/health", "/ready"):
        log.info(
            json.dumps(
                {
                    "request_id": rid,
                    "method": request.method,
                    "path": request.url.path,
                    "status": resp.status_code,
                    "ms": round(ms, 1),
                    "client": request.client.host if request.client else None,
                }
            )
        )
    return resp


def _check_key(given: str | None, expected: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def _rate_limit(client: str) -> None:
    """Sliding one-minute window per client: each feed item can trigger paid LLM calls."""
    if not state().hit(client, FEED_RATE):
        raise HTTPException(429, f"Too many feed items: at most {FEED_RATE} per minute. Try again shortly.")


def desk() -> Desk:
    if _desk is not None:
        return _desk
    if not _status["loading"] and _status["error"] is None and not PRELOAD:
        with _lock:  # no background preload (e.g. local scripts): load on first use
            if _desk is None:
                globals()["_desk"] = _build_desk()
            return _desk
    detail = f"Desk failed to load: {_status['error']}" if _status["error"] else "Desk is loading; try again shortly."
    raise HTTPException(503, detail)


@app.get("/health")
def health():
    """Liveness: always 200 while the process runs. Use /ready for readiness."""
    return {"ok": True, "ready": _desk is not None, **_status, "disclaimer": DISCLAIMER}


@app.get("/ready")
def ready():
    if _desk is None and not PRELOAD and not _status["loading"] and _status["error"] is None:
        desk()
    if _desk is None:
        raise HTTPException(503, _status["error"] or "loading")
    return {"ready": True, "as_of": str(_desk.as_of.date()), "companies": len(_desk.forecasts), **_status}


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


def _company_evidence_ids(d: Desk, company: str, limit: int = 8) -> list[str]:
    """Return up to `limit` high/medium-trust chunk IDs for `company`, prioritizing live feed and high trust."""
    eligible = sorted(
        (c for c in d.store.chunks if c.company == company and c.trust != Trust.LOW),
        key=lambda c: (
            not c.doc_id.startswith("live-"),
            0 if c.trust == Trust.HIGH else 1,
            -(c.date.timestamp() if c.date else 0.0),
            c.chunk_id,
        ),
    )
    return list(dict.fromkeys(c.chunk_id for c in eligible))[:limit]


@app.get("/forecasts/{company}")
def forecast(company: str):
    d = desk()
    f = d.forecasts.get(company)
    if not f:
        raise HTTPException(404, "unknown company")
    evidence_ids = _company_evidence_ids(d, company)
    wanted_ids = [c.chunk_id for c in f.claims + f.dropped_claims] + evidence_ids
    passages = {
        cid: d.store.by_id[cid].model_dump(mode="json") for cid in dict.fromkeys(wanted_ids) if cid in d.store.by_id
    }
    return {
        "forecast": f.model_dump(mode="json"),
        "card_en": card_en(f),
        "card_hi": card_hi(f),
        "passages": passages,
        "evidence_ids": evidence_ids,
        "llm_enabled": d.use_llm,
    }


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
def add_feed(body: FeedIn, request: Request, x_lumen_key: str | None = Header(default=None)):
    """Add an item; the desk verifies it and re-runs live. Optional key, size-capped, rate-limited, persisted."""
    if FEED_KEY and not _check_key(x_lumen_key, FEED_KEY):
        raise HTTPException(401, "A valid X-Lumen-Key header is required to add feed items.")
    _rate_limit(request.client.host if request.client else "unknown")
    if not body.text.strip():
        raise HTTPException(422, "text is empty")
    d = desk()
    item = FeedItem(item_id=f"live-{uuid.uuid4().hex[:8]}", ts=datetime.now(), **body.model_dump())
    with _lock:
        res = d.apply_feed_item(item)
        state().save_feed(item)
    return res.model_dump(mode="json")


@app.post("/admin/refresh", status_code=202)
def admin_refresh(x_admin_key: str | None = Header(default=None)):
    """Fetch a fresh market snapshot and rebuild the desk in the background (the old desk keeps serving)."""
    if not ADMIN_KEY:
        raise HTTPException(404, "Not found")
    if not _check_key(x_admin_key, ADMIN_KEY):
        raise HTTPException(401, "Invalid admin key")
    if _status["loading"]:
        return {"started": False, "message": "A load or refresh is already running."}
    _load_in_background(fetch=True)
    return {"started": True, "message": "Refreshing: fetching a new snapshot and rebuilding the desk."}


@app.get("/quarantine")
def quarantine():
    """Newest first. Each record: item, verdict, stage, layer, flagged_at, highlights [[start, end], ...]."""
    return desk().quarantine.to_json()


@app.get("/snapshot")
def snapshot():
    """Where today's data came from: sources, fetch time, file fingerprints, and whether they still match."""
    from lumen.ingest.live import has_snapshot, verify_snapshot

    if not has_snapshot(config.DATA_RAW):
        return {"ok": False, "message": "No live snapshot found; the desk is running on local files."}
    return verify_snapshot(config.DATA_RAW)


@app.get("/evals")
def evals():
    d = desk()
    citations = d.citation_stats()
    citations_p = config.OUTPUTS / "citations.json"
    audit_as_of: str | None = None
    if citations.get("pass_rate") is not None:
        citations_source = "live"
    elif citations_p.exists():  # LLM-off server: show the precomputed run
        citations = json.loads(citations_p.read_text(encoding="utf-8"))
        citations_source = "precomputed"
        manifest_p = config.OUTPUTS / "snapshot_manifest.json"
        if manifest_p.exists():
            audit_as_of = json.loads(manifest_p.read_text(encoding="utf-8")).get("as_of_market_date")
    else:
        citations_source = "none"

    out = {
        "llm_enabled": d.use_llm,
        "llm_usage": STATS,
        "quarantine": d.quarantine.stats(),
        "citations": citations,
        "citations_source": citations_source,
        "audit_as_of": audit_as_of,
    }
    for name in ("backtest.json", "redteam.json"):
        p = config.OUTPUTS / name
        if p.exists():
            out[name.removesuffix(".json")] = json.loads(p.read_text(encoding="utf-8"))
    return out
