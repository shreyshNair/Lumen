"""Live Indian market data -> a reproducible snapshot the rest of Lumen reads.

Sources (all free, no API key), each mapped to a trust tier:
  prices      yfinance (Yahoo Finance)  NSE stocks (*.NS) + NIFTY 50 index (^NSEI)   -> PRICE   (high)
  financials  yfinance quarterly income statements, rendered as citable passages  -> FILING  (high)
  earnings    yfinance reported vs estimated EPS                                   -> earn_surprise feature
  macro       RBI press-release RSS (rbi.org.in) + RBI repo-rate decision history -> MACRO   (high)
  news        yfinance / Yahoo Finance headlines per company                       -> NEWS    (medium)

Every fetch is written as a SNAPSHOT in the folder layout ingest.loaders already understands,
plus manifest.json with the fetch time, the source of every file and its SHA-256. Forecasts and
citations always point into a frozen snapshot, so they can be re-checked after the market moves.
A failed source is recorded in the manifest and skipped; it never stops the desk.

    python scripts/fetch_live.py            # writes data/raw/ (gitignored)
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import pandas as pd

log = logging.getLogger("lumen.live")

INDEX_TICKER = "^NSEI"
RBI_RSS = "https://rbi.org.in/pressreleases_rss.xml"
USER_AGENT = "Mozilla/5.0 (compatible; Lumen-research-desk/0.1; educational)"
RBI_RELEVANT = (
    "monetary policy",
    "repo",
    "policy rate",
    "inflation",
    "liquidity",
    "mpc",
    "governor's statement",
    "interest rate",
    "crr",
    "money market",
)
RBI_RELEVANT_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in RBI_RELEVANT) + r")\b", re.I)


@dataclass(frozen=True)
class Stock:
    ticker: str  # NSE symbol, used as the company id everywhere in Lumen
    name: str
    sector: str  # matches forecast.macro.SECTOR_RATE_PRIOR keys where one exists


# Large, liquid NSE stocks across sectors, including rate-sensitive ones (realty, NBFC, auto)
# so the RBI shock has something to move. Not an official index membership list.
UNIVERSE: list[Stock] = [
    Stock("RELIANCE", "Reliance Industries", "Oil & Gas"),
    Stock("ONGC", "Oil and Natural Gas Corporation", "Oil & Gas"),
    Stock("NTPC", "NTPC", "Energy"),
    Stock("POWERGRID", "Power Grid Corporation", "Energy"),
    Stock("HDFCBANK", "HDFC Bank", "Banking"),
    Stock("ICICIBANK", "ICICI Bank", "Banking"),
    Stock("SBIN", "State Bank of India", "Banking"),
    Stock("KOTAKBANK", "Kotak Mahindra Bank", "Banking"),
    Stock("AXISBANK", "Axis Bank", "Banking"),
    Stock("BAJFINANCE", "Bajaj Finance", "NBFC"),
    Stock("SHRIRAMFIN", "Shriram Finance", "NBFC"),
    Stock("BAJAJFINSV", "Bajaj Finserv", "Financial Services"),
    Stock("HDFCLIFE", "HDFC Life Insurance", "Financial Services"),
    Stock("TCS", "Tata Consultancy Services", "IT"),
    Stock("INFY", "Infosys", "IT"),
    Stock("HCLTECH", "HCL Technologies", "IT"),
    Stock("WIPRO", "Wipro", "IT"),
    Stock("TECHM", "Tech Mahindra", "IT"),
    Stock("HINDUNILVR", "Hindustan Unilever", "FMCG"),
    Stock("ITC", "ITC", "FMCG"),
    Stock("NESTLEIND", "Nestle India", "FMCG"),
    Stock("TATACONSUM", "Tata Consumer Products", "FMCG"),
    Stock("ASIANPAINT", "Asian Paints", "Consumer Durables"),
    Stock("TITAN", "Titan Company", "Consumer Durables"),
    Stock("MARUTI", "Maruti Suzuki", "Auto"),
    Stock("M&M", "Mahindra & Mahindra", "Auto"),
    Stock("BAJAJ-AUTO", "Bajaj Auto", "Auto"),
    Stock("EICHERMOT", "Eicher Motors", "Auto"),
    Stock("SUNPHARMA", "Sun Pharmaceutical", "Pharma"),
    Stock("CIPLA", "Cipla", "Pharma"),
    Stock("DRREDDY", "Dr. Reddy's Laboratories", "Pharma"),
    Stock("APOLLOHOSP", "Apollo Hospitals", "Healthcare"),
    Stock("TATASTEEL", "Tata Steel", "Metals"),
    Stock("JSWSTEEL", "JSW Steel", "Metals"),
    Stock("HINDALCO", "Hindalco Industries", "Metals"),
    Stock("LT", "Larsen & Toubro", "Capital Goods"),
    Stock("BEL", "Bharat Electronics", "Capital Goods"),
    Stock("ULTRACEMCO", "UltraTech Cement", "Cement"),
    Stock("GRASIM", "Grasim Industries", "Cement"),
    Stock("BHARTIARTL", "Bharti Airtel", "Telecom"),
    Stock("ADANIPORTS", "Adani Ports and SEZ", "Infrastructure"),
    Stock("DLF", "DLF", "Real Estate"),
    Stock("GODREJPROP", "Godrej Properties", "Real Estate"),
]

# Past RBI policy repo-rate CHANGES (holds omitted), compiled from RBI Monetary Policy Statements.
# Lets Lumen estimate how each stock reacted to past rate moves. The RSS feed adds newer decisions.
RBI_REPO_HISTORY = [
    ("2022-05-04", 40, 4.40),
    ("2022-06-08", 50, 4.90),
    ("2022-08-05", 50, 5.40),
    ("2022-09-30", 50, 5.90),
    ("2022-12-07", 35, 6.25),
    ("2023-02-08", 25, 6.50),
    ("2025-02-07", -25, 6.25),
    ("2025-04-09", -25, 6.00),
    ("2025-06-06", -50, 5.50),
    ("2025-12-05", -25, 5.25),
]


def yahoo(ticker: str) -> str:
    return ticker if ticker.startswith("^") else f"{ticker}.NS"


# ------------------------------------------------------------------ pure transforms (unit-tested offline)
def prices_from_download(raw: pd.DataFrame, tickers: list[str]) -> pd.DataFrame:
    """yf.download(group_by='ticker') output -> long [date, company, open, high, low, close, volume]."""
    frames = []
    for t in tickers:
        y = yahoo(t)
        if isinstance(raw.columns, pd.MultiIndex):
            if y not in raw.columns.get_level_values(0):
                continue
            df = raw[y].copy()
        else:  # single ticker download
            df = raw.copy()
        df.columns = [str(c).lower() for c in df.columns]
        if "close" not in df.columns:
            continue
        df = df.dropna(subset=["close"]).reset_index()
        df = df.rename(columns={df.columns[0]: "date"})
        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
        df["company"] = "INDEX" if t == INDEX_TICKER else t
        frames.append(df[[c for c in ("date", "company", "open", "high", "low", "close", "volume") if c in df.columns]])
    if not frames:
        return pd.DataFrame(columns=["date", "company", "close"])
    return pd.concat(frames, ignore_index=True).sort_values(["company", "date"]).reset_index(drop=True)


def news_records(ticker: str, items: list[dict]) -> list[dict]:
    """yfinance Ticker.news items (old flat or new {'content': {...}} shape) -> loader records."""
    out = []
    for it in items or []:
        c = it.get("content") if isinstance(it.get("content"), dict) else it
        title = (c.get("title") or "").strip()
        summary = (c.get("summary") or c.get("description") or "").strip()
        if not title:
            continue
        provider = c.get("provider") or {}
        publisher = provider.get("displayName") if isinstance(provider, dict) else None
        publisher = publisher or c.get("publisher") or "Yahoo Finance"
        url = (c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")
        ts = c.get("pubDate") or c.get("displayTime") or c.get("providerPublishTime")
        if isinstance(ts, (int, float)):
            ts = datetime.fromtimestamp(ts, tz=UTC).isoformat()
        uid = it.get("id") or c.get("id") or c.get("uuid") or hashlib.sha1(f"{ticker}{title}".encode()).hexdigest()[:12]
        out.append(
            {
                "id": f"news/{ticker}/{uid}",
                "company": ticker,
                "date": ts,
                "title": title,
                "text": summary if summary and summary != title else title,
                "author": publisher,
                "publisher": publisher,
                "url": url,
                "source": "Yahoo Finance via yfinance",
            }
        )
    return out


def _cr(v: float) -> str:
    """Rupees -> 'Rs 1,234 crore'."""
    return f"Rs {v / 1e7:,.0f} crore"


def financials_record(stock: Stock, q: pd.DataFrame) -> dict | None:
    """Quarterly income statement (rows = line items, columns = quarter-end dates) -> one citable document.

    Each line item becomes its own short paragraph, so the chunker makes one citable passage per fact.
    """
    if q is None or q.empty:
        return None
    q = q.loc[:, sorted(q.columns, reverse=True)]
    latest = q.columns[0]
    rows = [
        (("Total Revenue", "Operating Revenue"), "revenue"),
        (("Operating Income",), "operating profit"),
        (("Net Income", "Net Income Common Stockholders"), "net profit"),
        (("Diluted EPS", "Basic EPS"), "earnings per share"),
    ]
    paras = []
    for keys, label in rows:
        key = next((k for k in keys if k in q.index and pd.notna(q.at[k, latest])), None)
        if key is None:
            continue
        eps = "EPS" in key
        fmt = (lambda x: f"Rs {x:.2f}") if eps else _cr
        v = float(q.at[key, latest])
        line = (
            f"For the quarter ended {pd.Timestamp(latest).date():%d %B %Y}, {stock.name} reported {label} of {fmt(v)}"
        )
        lt = pd.Timestamp(latest)
        year_ago = [c for c in q.columns if 330 <= (lt - pd.Timestamp(c)).days <= 400 and pd.notna(q.at[key, c])]
        prev_q = [c for c in q.columns if 80 <= (lt - pd.Timestamp(c)).days <= 100 and pd.notna(q.at[key, c])]
        ref, when = (
            (year_ago[0], "a year earlier")
            if year_ago
            else (prev_q[0], "in the previous quarter")
            if prev_q
            else (None, "")
        )
        if ref is not None and float(q.at[key, ref]) != 0:
            prev = float(q.at[key, ref])
            chg = (v - prev) / abs(prev) * 100
            line += (
                f", {'up' if chg >= 0 else 'down'} {abs(chg):.1f}% from {fmt(prev)} {when} "
                f"(quarter ended {pd.Timestamp(ref).date():%d %B %Y})"
            )
        paras.append(line + ".")
    if not paras:
        return None
    return {
        "id": f"filings/{stock.ticker}/results-{pd.Timestamp(latest).date()}",
        "company": stock.ticker,
        "date": str(pd.Timestamp(latest).date()),
        "title": f"{stock.name} — reported quarterly results",
        "text": "\n\n".join(paras),
        "source": "Reported quarterly financials via Yahoo Finance (yfinance)",
    }


def rbi_rss_records(xml_text: str) -> list[dict]:
    """RBI press-release RSS -> macro records (only policy / rates / inflation related items)."""
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for item in root.iter("item"):
        title = _plain(item.findtext("title") or "")
        desc = _plain(item.findtext("description") or "")[:1500]
        link = (item.findtext("link") or "").strip()
        when = item.findtext("pubDate")
        text = f"{title}. {desc}".strip(". ") if desc and desc != title else title
        if not title or not RBI_RELEVANT_RE.search(title):
            continue
        try:
            date = parsedate_to_datetime(when).replace(tzinfo=None).isoformat() if when else None
        except (TypeError, ValueError):
            date = None
        uid = hashlib.sha1((link or title).encode()).hexdigest()[:12]
        out.append(
            {
                "id": f"macro/rbi-rss-{uid}",
                "date": date,
                "title": title,
                "text": text,
                "url": link,
                "source": "RBI press releases RSS (rbi.org.in)",
            }
        )
    return out


def _plain(html: str) -> str:
    """Strip tags/entities from RSS HTML -> plain text."""
    import html as _html
    import re as _re

    return _re.sub(r"\s+", " ", _html.unescape(_re.sub(r"<[^>]+>", " ", html))).strip()


def rbi_history_records() -> list[dict]:
    out = []
    for day, bps, level in RBI_REPO_HISTORY:
        verb = "raised" if bps > 0 else "reduced"
        out.append(
            {
                "id": f"macro/rbi-repo-{day}",
                "date": day,
                "title": "RBI monetary policy decision",
                "text": (
                    f"The RBI Monetary Policy Committee {verb} the policy repo rate by {abs(bps)} basis points "
                    f"to {level:.2f}%."
                ),
                "source": "RBI Monetary Policy Statement (compiled history)",
            }
        )
    return out


def earnings_rows(ticker: str, df: pd.DataFrame | None) -> list[dict]:
    """Ticker.get_earnings_dates() -> [company, date, eps_actual, eps_estimate] rows (reported quarters only)."""
    if df is None or df.empty:
        return []
    d = df.copy()
    d.columns = [str(c).lower() for c in d.columns]
    act = next((c for c in d.columns if "reported" in c), None)
    est = next((c for c in d.columns if "estimate" in c), None)
    if not act or not est:
        return []
    d = d.dropna(subset=[act, est])
    return [
        {
            "company": ticker,
            "date": str(pd.Timestamp(i).tz_localize(None).date() if pd.Timestamp(i).tzinfo else pd.Timestamp(i).date()),
            "eps_actual": float(r[act]),
            "eps_estimate": float(r[est]),
        }
        for i, r in d.iterrows()
    ]


# ------------------------------------------------------------------ snapshot
def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _write_jsonl(p: Path, recs: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in recs) + ("\n" if recs else ""),
        encoding="utf-8",
    )


def _http_get(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — fixed https URL
        return r.read().decode("utf-8", errors="ignore")


SNAPSHOT_FILES = [
    "prices.csv",
    "companies.csv",
    "earnings.csv",
    "news/news.jsonl",
    "filings/financials.jsonl",
    "macro/rbi_rss.jsonl",
    "macro/rbi_history.jsonl",
    "manifest.json",
]


def fetch_snapshot(
    out_dir: Path,
    universe: list[Stock] | None = None,
    period: str = "5y",
    with_news: bool = True,
    with_financials: bool = True,
    yf=None,
    http_get: Callable[[str], str] = _http_get,
    workers: int = 6,
) -> dict:
    """Fetch every source into `out_dir` and return the manifest. Never raises for a single failed source."""
    if yf is None:
        import yfinance as yf  # noqa: PLC0415 — optional dependency, only needed for live fetches
    universe = universe or UNIVERSE
    out_dir = Path(out_dir)
    tmp = out_dir.parent / f".{out_dir.name}.tmp-{int(time.time())}"
    tmp.mkdir(parents=True, exist_ok=True)
    started = datetime.now(UTC)
    failures: dict[str, str] = {}
    tickers = [s.ticker for s in universe]

    # prices (one batched request) -------------------------------------------------------
    raw = yf.download(
        [yahoo(t) for t in tickers + [INDEX_TICKER]],
        period=period,
        interval="1d",
        group_by="ticker",
        auto_adjust=True,
        threads=True,
        progress=False,
    )
    prices = prices_from_download(raw, tickers + [INDEX_TICKER])
    if prices.empty:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("No prices returned from Yahoo Finance — check the network and try again.")
    for t in sorted(set(tickers) - set(prices.company)):  # yfinance threads sometimes drop one: retry singly
        try:
            one = prices_from_download(
                yf.download(yahoo(t), period=period, interval="1d", auto_adjust=True, threads=False, progress=False),
                [t],
            )
            prices = pd.concat([prices, one], ignore_index=True)
        except Exception:  # noqa: BLE001
            pass
    missing = sorted(set(tickers) - set(prices.company))
    for t in missing:
        failures[f"prices:{t}"] = "no data returned"
    prices.to_csv(tmp / "prices.csv", index=False)
    have = [s for s in universe if s.ticker not in missing]
    pd.DataFrame([{"company": s.ticker, "name": s.name, "sector": s.sector} for s in have]).to_csv(
        tmp / "companies.csv", index=False
    )

    # per-company news, financials, earnings (parallel, each isolated) ----------------------
    def per_stock(s: Stock):
        news, fin, earn, errs = [], None, [], {}
        tk = yf.Ticker(yahoo(s.ticker))
        if with_news:
            try:
                news = news_records(s.ticker, tk.news)
            except Exception as e:  # noqa: BLE001
                errs[f"news:{s.ticker}"] = repr(e)[:200]
        if with_financials:
            try:
                fin = financials_record(s, tk.quarterly_income_stmt)
            except Exception as e:  # noqa: BLE001
                errs[f"financials:{s.ticker}"] = repr(e)[:200]
            try:
                earn = earnings_rows(s.ticker, tk.get_earnings_dates(limit=12))
            except Exception as e:  # noqa: BLE001
                errs[f"earnings:{s.ticker}"] = repr(e)[:200]
        return news, fin, earn, errs

    news_all, fin_all, earn_all = [], [], []
    with ThreadPoolExecutor(workers) as ex:
        for news, fin, earn, errs in ex.map(per_stock, have):
            news_all += news
            fin_all += [fin] if fin else []
            earn_all += earn
            failures.update(errs)
    _write_jsonl(tmp / "news" / "news.jsonl", news_all)
    _write_jsonl(tmp / "filings" / "financials.jsonl", fin_all)
    pd.DataFrame(earn_all, columns=["company", "date", "eps_actual", "eps_estimate"]).to_csv(
        tmp / "earnings.csv", index=False
    )

    # RBI ---------------------------------------------------------------------------------
    try:
        rss = rbi_rss_records(http_get(RBI_RSS))
    except Exception as e:  # noqa: BLE001
        rss, failures["macro:rbi_rss"] = [], repr(e)[:200]
    _write_jsonl(tmp / "macro" / "rbi_rss.jsonl", rss)
    _write_jsonl(tmp / "macro" / "rbi_history.jsonl", rbi_history_records())

    files = {}
    for rel in SNAPSHOT_FILES[:-1]:
        p = tmp / rel
        files[rel] = {"sha256": _sha256(p), "bytes": p.stat().st_size}
    manifest = {
        "fetched_at": started.isoformat(timespec="seconds"),
        "as_of_market_date": str(prices[prices.company != "INDEX"].date.max().date()),
        "period": period,
        "counts": {
            "companies": len(have),
            "price_rows": int(len(prices)),
            "news": len(news_all),
            "financials": len(fin_all),
            "earnings_rows": len(earn_all),
            "rbi_rss": len(rss),
            "rbi_history": len(RBI_REPO_HISTORY),
        },
        "sources": {
            "prices": (
                f"Yahoo Finance via yfinance: NSE (*.NS) daily, {period}, adjusted; index {INDEX_TICKER} (NIFTY 50)"
            ),
            "financials": "Yahoo Finance quarterly income statements via yfinance",
            "earnings": "Yahoo Finance reported vs estimated EPS via yfinance",
            "news": "Yahoo Finance headlines via yfinance (medium trust: screened by the guard)",
            "macro": f"RBI press releases RSS ({RBI_RSS}) + RBI repo-rate decision history",
        },
        "files": files,
        "failures": failures,
    }
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # swap in atomically-ish: only our own snapshot files are replaced
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel in SNAPSHOT_FILES:
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp / rel), dst)
    shutil.rmtree(tmp, ignore_errors=True)
    return manifest


def verify_snapshot(root: Path) -> dict:
    """Re-hash every file against manifest.json -> {'ok': bool, 'mismatched': [...], 'manifest': {...}}."""
    root = Path(root)
    m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    bad = [
        rel
        for rel, info in m.get("files", {}).items()
        if not (root / rel).exists() or _sha256(root / rel) != info["sha256"]
    ]
    return {"ok": not bad, "mismatched": bad, "manifest": m}


def has_snapshot(root: Path) -> bool:
    return (Path(root) / "manifest.json").exists() and (Path(root) / "prices.csv").exists()
