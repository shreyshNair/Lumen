"""Fetch a fresh live snapshot of NSE market data into data/raw/ (gitignored).

    python scripts/fetch_live.py                # 5 years of prices + news + financials + RBI
    python scripts/fetch_live.py --period 2y --no-news
    python scripts/fetch_live.py --verify       # re-hash the current snapshot against its manifest

Sources: Yahoo Finance via yfinance (prices, quarterly financials, EPS surprises, headlines) and the
RBI press-release RSS feed. See lumen/ingest/live.py.
"""

import argparse
import json
import sys
import time

from lumen.config import DATA_RAW
from lumen.ingest.live import fetch_snapshot, verify_snapshot

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", default="5y")
    ap.add_argument("--no-news", action="store_true")
    ap.add_argument("--no-financials", action="store_true")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if a.verify:
        r = verify_snapshot(DATA_RAW)
        print("Snapshot intact." if r["ok"] else f"Changed since fetch: {r['mismatched']}")
        sys.exit(0 if r["ok"] else 1)
    t = time.time()
    m = fetch_snapshot(DATA_RAW, period=a.period, with_news=not a.no_news, with_financials=not a.no_financials)
    print(f"Snapshot written to {DATA_RAW} in {time.time() - t:.0f}s (market date {m['as_of_market_date']})")
    print(json.dumps(m["counts"], indent=2))
    if m["failures"]:
        print(f"{len(m['failures'])} source(s) failed and were skipped (see manifest.json): {list(m['failures'])[:8]}")
