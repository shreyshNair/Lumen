"""Central settings, read from env (.env at repo root)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")

DATA_RAW = Path(os.getenv("LUMEN_DATA_DIR", ROOT / "data" / "raw"))
# Fetch a live NSE snapshot (yfinance + RBI) into DATA_RAW when no price data is there yet.
LIVE_FETCH = os.getenv("LUMEN_LIVE_FETCH", "1") == "1"
DATA_PROCESSED = ROOT / "data" / "processed"
OUTPUTS = ROOT / "outputs"
CACHE_DB = Path(os.getenv("LUMEN_CACHE_DB", ROOT / "data" / "processed" / "llm_cache.sqlite"))

# Cheap model for analysts / guard / entailment; stronger model for the judge only.
MODEL_CHEAP = os.getenv("LUMEN_MODEL_CHEAP", "gemini/gemini-2.5-flash")
MODEL_JUDGE = os.getenv("LUMEN_MODEL_JUDGE", "gemini/gemini-2.5-pro")

# Forecast knobs (A tunes these on the backtest)
HORIZON_DAYS = 20
P_FLOOR = float(os.getenv("LUMEN_P_FLOOR", 0.30))
P_CEIL = float(os.getenv("LUMEN_P_CEIL", 0.70))
SHRINK_LAMBDA = float(os.getenv("LUMEN_SHRINK_LAMBDA", 0.6))
JUDGE_TILT = float(os.getenv("LUMEN_JUDGE_TILT", 0.35))  # max logit shift from debate
MIN_VERIFIED_CLAIMS = 2
# λ selection: how strongly overlapping 20-day labels inflate the standard error (1 = full, 0 = ignore).
# Higher = humbler. 1.0 cost ≤0.0012 Brier on pure noise in synthetic tests while keeping most real skill.
LAMBDA_SE_SCALE = float(os.getenv("LUMEN_LAMBDA_SE_SCALE", 1.0))

# Portfolio limits
MAX_POSITION = 0.10
MAX_SECTOR = 0.30
MIN_CASH = 0.10
ENTRY_P = 0.55
DD_HALVE = 0.08
DD_FLAT = 0.15

# Agents (B)
REBUTTAL = os.getenv("LUMEN_REBUTTAL", "1") == "1"  # one combined rebuttal call per company
# On an accepted macro shock, re-run the full LLM debate for every company (slow, costly) instead of the
# deterministic fast path (rate tilt + each company's existing judge stance). Off for live judging.
MACRO_LLM_RERUN = os.getenv("LUMEN_MACRO_LLM_RERUN", "0") == "1"

# Guard
RUMOUR_BLOCK = 0.5
