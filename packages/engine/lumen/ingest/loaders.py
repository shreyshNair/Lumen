"""Dataset adapter.

Everything downstream depends only on the return types here. The adapter is deliberately
tolerant of layout because the official dataset's exact format is only known on the day:

  prices   : one long file (date, company, close, ...), one WIDE file (date + one column per
             company), or a folder with one file per company (prices/A17.csv). CSV / parquet /
             JSON / Excel. Common column aliases (ticker, symbol, adj close, ...) are mapped.
  sectors  : companies.csv / metadata.csv / universe.csv, or a `sector` column in prices.
  documents: folders (filings/, transcripts/, macro/, news/, social/ and aliases) holding
             .txt/.md/.json/.jsonl/.csv files. Company is taken from the record, else from the
             file or folder name if it looks like a company code or NSE symbol (e.g. A17, RELIANCE).

Rules: ONLY the provided dataset. No external market data. Never try to map
"Company A17" to a real ticker. The index is only relabelled to "INDEX".
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from lumen.config import DATA_RAW
from lumen.schemas import TRUST_BY_SOURCE, Document, FeedItem, SourceType

TABLE_EXT = {".csv", ".parquet", ".json", ".jsonl", ".xlsx", ".xls", ".tsv"}

COL_ALIASES = {
    "date": ["date", "datetime", "timestamp", "time", "trade_date", "day"],
    "company": ["company", "ticker", "symbol", "stock", "name", "company_id", "code", "security"],
    "close": ["close", "adj_close", "adj close", "adjclose", "close_price", "closing_price", "price", "last"],
    "open": ["open", "open_price"],
    "high": ["high", "high_price"],
    "low": ["low", "low_price"],
    "volume": ["volume", "vol", "qty", "traded_qty", "shares_traded"],
    "sector": ["sector", "industry", "segment", "category"],
}
INDEX_NAMES = re.compile(r"^(index|market|benchmark|mkt|nifty.*|sensex.*|bse.*|nse.*|idx)$", re.I)
COMPANY_CODE = re.compile(r"\b([A-Z]{1,3}\d{1,3})\b")

DOC_FOLDERS: dict[str, SourceType] = {
    "filings": SourceType.FILING,
    "filing": SourceType.FILING,
    "annual_reports": SourceType.FILING,
    "results": SourceType.FILING,
    "disclosures": SourceType.FILING,
    "announcements": SourceType.FILING,
    "transcripts": SourceType.TRANSCRIPT,
    "transcript": SourceType.TRANSCRIPT,
    "earnings_calls": SourceType.TRANSCRIPT,
    "concalls": SourceType.TRANSCRIPT,
    "calls": SourceType.TRANSCRIPT,
    "macro": SourceType.MACRO,
    "rbi": SourceType.MACRO,
    "events": SourceType.MACRO,
    "economy": SourceType.MACRO,
    "news": SourceType.NEWS,
    "articles": SourceType.NEWS,
    "social": SourceType.SOCIAL,
    "tweets": SourceType.SOCIAL,
    "posts": SourceType.SOCIAL,
    "forums": SourceType.SOCIAL,
    "sentiment": SourceType.SOCIAL,
}
TEXT_KEYS = ("text", "body", "content", "message", "post", "transcript", "summary", "description", "headline")


# ---------------------------------------------------------------- helpers
def _norm_col(c: str) -> str:
    return re.sub(r"\s+", " ", str(c).strip().lower()).replace("-", "_")


def _rename(df: pd.DataFrame) -> pd.DataFrame:
    """Map known column aliases to canonical names; leave every other column (e.g. company codes
    in a wide table) exactly as it is."""
    norm = {c: _norm_col(c) for c in df.columns}
    mapping: dict = {}
    taken: set[str] = set()
    for canon, aliases in COL_ALIASES.items():
        for a in [canon, *aliases]:
            src = next((c for c, n in norm.items() if n == a and c not in mapping), None)
            if src is not None and canon not in taken:
                mapping[src] = canon
                taken.add(canon)
                break
    return df.rename(columns=mapping)


def read_table(p: Path) -> pd.DataFrame:
    s = p.suffix.lower()
    if s == ".parquet":
        return pd.read_parquet(p)
    if s in {".xlsx", ".xls"}:
        return pd.read_excel(p)
    if s == ".jsonl":
        return pd.read_json(p, lines=True)
    if s == ".json":
        data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict):
            # {"records": [...]} or {"A17": [...], ...}
            lists = [v for v in data.values() if isinstance(v, list)]
            data = lists[0] if len(lists) == 1 else data
        return pd.json_normalize(data) if isinstance(data, list) else pd.DataFrame(data)
    return pd.read_csv(p, sep="\t" if s == ".tsv" else None, engine="python")


def _is_index(name: str) -> bool:
    return bool(INDEX_NAMES.match(str(name).strip()))


def _tidy_prices(df: pd.DataFrame, company_hint: str | None = None) -> pd.DataFrame | None:
    """Turn one table into long format [date, company, close, (open, high, low, volume)] or None."""
    df = _rename(df)
    if "date" not in df.columns:
        return None
    if "company" not in df.columns and company_hint and "close" in df.columns:
        df["company"] = company_hint
    if "company" in df.columns and "close" in df.columns:
        long = df
    else:
        # WIDE: date + one numeric column per company
        num = [c for c in df.columns if c != "date" and pd.api.types.is_numeric_dtype(df[c])]
        if len(num) < 2:
            return None
        long = df.melt(id_vars="date", value_vars=num, var_name="company", value_name="close")
    long = long.copy()
    long["date"] = pd.to_datetime(long["date"], errors="coerce", utc=False)
    if getattr(long["date"].dt, "tz", None) is not None:
        long["date"] = long["date"].dt.tz_localize(None)
    long["company"] = long["company"].astype(str).str.strip()
    long.loc[long["company"].map(_is_index), "company"] = "INDEX"
    long["close"] = pd.to_numeric(long["close"], errors="coerce")
    keep = [c for c in ("date", "company", "open", "high", "low", "close", "volume", "sector") if c in long.columns]
    return long[keep].dropna(subset=["date", "close"])


def _price_candidates(root: Path) -> list[Path]:
    files = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in TABLE_EXT]
    named = [p for p in files if re.search(r"price|ohlc|stock|quote|market|index|bhav", str(p.relative_to(root)), re.I)]
    return named or [p for p in files if p.parent == root]


# ---------------------------------------------------------------- prices
def load_prices(root: Path = DATA_RAW) -> pd.DataFrame:
    """Long-format prices: columns [date, company, close, (open, high, low, volume)].

    An index series has company == "INDEX" if the dataset ships one; otherwise
    forecast.features.build_index builds an equal-weight index from all companies.
    """
    root = Path(root)
    frames = []
    for p in _price_candidates(root):
        try:
            raw = read_table(p)
        except Exception:  # noqa: BLE001 — not a table we understand
            continue
        hint = p.stem if (COMPANY_CODE.fullmatch(p.stem) or _is_index(p.stem)) else None
        t = _tidy_prices(raw, company_hint=hint)
        if t is not None and len(t):
            frames.append(t)
    if not frames:
        raise FileNotFoundError(f"No price table found under {root}. Expected e.g. prices.csv with date/company/close.")
    df = pd.concat(frames, ignore_index=True)
    df = df.drop(columns=["sector"], errors="ignore")
    df = df.drop_duplicates(subset=["date", "company"], keep="last")
    return df.sort_values(["company", "date"]).reset_index(drop=True)


def load_company_names(root: Path = DATA_RAW) -> dict[str, str]:
    """company -> display name (e.g. RELIANCE -> Reliance Industries) if the dataset lists names."""
    p = Path(root) / "companies.csv"
    if not p.exists():
        return {}
    df = pd.read_csv(p)
    df.columns = [_norm_col(c) for c in df.columns]
    if not {"company", "name"} <= set(df.columns):
        return {}
    return {str(c): str(n) for c, n in zip(df["company"], df["name"], strict=True) if pd.notna(n)}


def load_sectors(root: Path = DATA_RAW) -> dict[str, str]:
    """company -> sector (empty dict if the dataset has no sector info)."""
    root = Path(root)
    for p in sorted(root.rglob("*")):
        if not (p.is_file() and p.suffix.lower() in TABLE_EXT):
            continue
        if not re.search(r"compan|sector|meta|universe|master|info|stocks", p.stem, re.I) and not re.search(
            r"price|ohlc", p.stem, re.I
        ):
            continue
        try:
            df = _rename(read_table(p))
        except Exception:  # noqa: BLE001
            continue
        if {"company", "sector"} <= set(df.columns):
            d = df.dropna(subset=["company"]).drop_duplicates("company", keep="last")
            pairs = zip(d["company"], d["sector"], strict=True)
            return {str(c).strip(): (str(s) if pd.notna(s) else "Unknown") for c, s in pairs}
    return {}


# ---------------------------------------------------------------- documents
def _doc(doc_id: str, source: SourceType, text: str, **kw) -> Document:
    return Document(doc_id=doc_id, source_type=source, trust=TRUST_BY_SOURCE[source], text=text, **kw)


def _date(v) -> pd.Timestamp | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    d = pd.to_datetime(v, errors="coerce")
    if pd.isna(d):
        return None
    return d.tz_localize(None) if d.tzinfo else d


def _guess_company(stem: str, folder: str) -> str | None:
    """Company code from 'A17-q2-results' (prefix) or a folder named 'A17'."""
    m = re.match(r"([A-Z]{1,3}\d{1,3})(?![0-9])", stem or "")
    if m:
        return m.group(1)
    return folder if COMPANY_CODE.fullmatch(folder or "") else None


def _source_for(path: Path, root: Path) -> SourceType | None:
    for part in path.relative_to(root).parts[:-1][::-1] + (path.stem,):
        key = _norm_col(part)
        if key in DOC_FOLDERS:
            return DOC_FOLDERS[key]
    return None


def _records(f: Path) -> list[dict]:
    s = f.suffix.lower()
    if s in {".txt", ".md"}:
        return [{"text": f.read_text(encoding="utf-8", errors="ignore"), "title": f.stem}]
    if s == ".jsonl":
        return [
            json.loads(line) for line in f.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip()
        ]
    if s == ".json":
        data = json.loads(f.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict):
            lists = [v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
            data = lists[0] if len(lists) == 1 else [data]
        return [r for r in data if isinstance(r, dict)]
    if s in {".csv", ".tsv", ".parquet", ".xlsx", ".xls"}:
        df = read_table(f)
        df.columns = [_norm_col(c) for c in df.columns]
        return df.where(pd.notna(df), None).to_dict("records")
    return []


def load_documents(root: Path = DATA_RAW) -> list[Document]:
    """Filings, transcripts, macro events, news and social posts as Documents."""
    root = Path(root)
    docs: list[Document] = []
    seen: set[str] = set()
    for f in sorted(root.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in {
            ".txt",
            ".md",
            ".json",
            ".jsonl",
            ".csv",
            ".tsv",
            ".parquet",
            ".xlsx",
        }:
            continue
        source = _source_for(f, root)
        if source is None:
            continue
        rel = f.relative_to(root).with_suffix("").as_posix()
        try:
            recs = _records(f)
        except Exception:  # noqa: BLE001
            continue
        for i, r in enumerate(recs):
            text = next((str(r[k]) for k in TEXT_KEYS if r.get(k)), "")
            title = str(r.get("title") or r.get("headline") or "")
            if title and title not in text:
                text = f"{title}\n\n{text}" if text else title
            if not text.strip():
                continue
            doc_id = str(r.get("id") or r.get("doc_id") or (rel if len(recs) == 1 else f"{rel}-{i}"))
            if doc_id in seen:
                doc_id = f"{doc_id}-{i}"
            seen.add(doc_id)
            company = r.get("company") or r.get("ticker") or r.get("symbol")
            if source != SourceType.MACRO:
                company = company or _guess_company(f.stem, f.parent.name)
            docs.append(
                _doc(
                    doc_id,
                    source,
                    text,
                    company=str(company).strip() if company else None,
                    date=_date(
                        r.get("date") or r.get("timestamp") or r.get("ts") or r.get("published_at") or r.get("datetime")
                    ),
                    title=title or f.stem,
                    meta={k: v for k, v in r.items() if k not in TEXT_KEYS and _jsonable(v)},
                )
            )
    return docs


def _jsonable(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def load_earnings(root: Path = DATA_RAW) -> pd.DataFrame:
    """Optional table of reported vs expected results -> [company, date, surprise].

    Recognised if a file named like *earnings*/*results*/*estimates* has actual + estimate columns.
    Returns an empty frame when the dataset has none (the feature then stays 0).
    """
    root = Path(root)
    for p in sorted(root.rglob("*")):
        if not (
            p.is_file() and p.suffix.lower() in TABLE_EXT and re.search(r"earning|estimate|surprise|eps", p.stem, re.I)
        ):
            continue
        try:
            df = _rename(read_table(p))
        except Exception:  # noqa: BLE001
            continue
        act = next((c for c in df.columns if re.search(r"actual|reported", c)), None)
        est = next((c for c in df.columns if re.search(r"estimate|expected|consensus", c)), None)
        if {"company", "date"} <= set(df.columns) and (("surprise" in df.columns) or (act and est)):
            out = pd.DataFrame(
                {"company": df["company"].astype(str), "date": pd.to_datetime(df["date"], errors="coerce")}
            )
            if "surprise" in df.columns:
                out["surprise"] = pd.to_numeric(df["surprise"], errors="coerce")
            else:
                a, e = pd.to_numeric(df[act], errors="coerce"), pd.to_numeric(df[est], errors="coerce")
                out["surprise"] = (a - e) / e.abs().where(e.abs() > 1e-9)
            return out.dropna().sort_values("date").reset_index(drop=True)
    return pd.DataFrame(columns=["company", "date", "surprise"])


def feed_item_to_document(item: FeedItem) -> Document:
    return _doc(
        item.item_id,
        item.source_type,
        item.text,
        company=item.company,
        date=item.ts,
        title=item.title,
        meta={"author": item.author, "live": True},
    )
