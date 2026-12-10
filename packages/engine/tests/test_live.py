"""Live data layer tests — fully offline: Yahoo and RBI responses are faked."""

import json

import numpy as np
import pandas as pd

from lumen.guard import manipulation as manip
from lumen.guard.manipulation import assess, infer_company
from lumen.ingest import live
from lumen.ingest.loaders import load_company_names, load_documents, load_earnings, load_prices, load_sectors
from lumen.schemas import FeedItem, SourceType

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Monetary Policy Statement, 2026-27</title><description>&lt;p&gt;The MPC decided to keep the
policy repo rate unchanged at 5.25%.&lt;/p&gt;</description><link>https://rbi.org.in/x1</link>
<pubDate>Fri, 05 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Report of the Expert Committee on Quantum Technology</title><description>x</description>
<link>https://rbi.org.in/x2</link><pubDate>Tue, 09 Dec 2026 13:00:00 GMT</pubDate></item>
</channel></rss>"""


class FakeTicker:
    def __init__(self, sym):
        self.sym = sym
        self.news = [
            {
                "id": "n1",
                "content": {
                    "title": f"{sym} wins large order",
                    "summary": "Order worth Rs 500 crore.",
                    "pubDate": "2026-12-01T10:00:00Z",
                    "provider": {"displayName": "Reuters"},
                    "canonicalUrl": {"url": "https://example.com/n1"},
                },
            }
        ]
        cols = pd.to_datetime(["2026-09-30", "2026-06-30", "2025-09-30"])
        self.quarterly_income_stmt = pd.DataFrame(
            {cols[0]: [1.2e11, 2.0e10], cols[1]: [1.1e11, 1.8e10], cols[2]: [1.0e11, 1.5e10]},
            index=["Total Revenue", "Net Income"],
        )

    def get_earnings_dates(self, limit=12):
        idx = pd.to_datetime(["2026-10-20"]).tz_localize("Asia/Kolkata")
        return pd.DataFrame({"EPS Estimate": [10.0], "Reported EPS": [11.0], "Surprise(%)": [10.0]}, index=idx)


class FakeYF:
    """Stands in for the yfinance module."""

    Ticker = FakeTicker

    @staticmethod
    def download(tickers, **kw):
        tickers = [tickers] if isinstance(tickers, str) else tickers
        dates = pd.bdate_range("2025-01-01", periods=150)
        rng = np.random.default_rng(0)
        frames = {
            t: pd.DataFrame(
                {
                    "Open": 100.0,
                    "High": 101.0,
                    "Low": 99.0,
                    "Close": 100 * np.cumprod(1 + rng.normal(0, 0.01, len(dates))),
                    "Volume": 1e5,
                },
                index=dates,
            )
            for t in tickers
        }
        return pd.concat(frames, axis=1)


UNI = [live.Stock("AAA", "Alpha Industries", "IT"), live.Stock("BBB", "Beta Realty", "Real Estate")]


def test_snapshot_roundtrip_through_loaders(tmp_path):
    m = live.fetch_snapshot(tmp_path, universe=UNI, yf=FakeYF, http_get=lambda url: RSS)
    assert m["counts"]["companies"] == 2 and not m["failures"]
    prices = load_prices(tmp_path)
    assert set(prices.company) == {"AAA", "BBB", "INDEX"}
    assert load_sectors(tmp_path) == {"AAA": "IT", "BBB": "Real Estate"}
    assert load_company_names(tmp_path)["BBB"] == "Beta Realty"
    docs = load_documents(tmp_path)
    by = {d.source_type: [x for x in docs if x.source_type == d.source_type] for d in docs}
    assert {d.company for d in by[SourceType.NEWS]} == {"AAA", "BBB"}
    fin = [d for d in by[SourceType.FILING] if d.company == "AAA"][0]
    assert (
        "revenue of Rs 12,000 crore, up 20.0% from Rs 10,000 crore a year earlier (quarter ended 30 September 2025)"
        in fin.text
    )
    macro_titles = [d.title for d in by[SourceType.MACRO]]
    assert "Monetary Policy Statement, 2026-27" in macro_titles
    assert not any("Quantum" in t for t in macro_titles)  # 'Report' must not match 'repo'
    assert all("<p>" not in d.text for d in by[SourceType.MACRO])
    assert sum("raised the policy repo rate" in d.text for d in by[SourceType.MACRO]) == 6
    e = load_earnings(tmp_path)
    assert e.surprise.iloc[0] == 0.1


def test_snapshot_fingerprints_detect_tampering(tmp_path):
    live.fetch_snapshot(tmp_path, universe=UNI, yf=FakeYF, http_get=lambda url: RSS)
    assert live.verify_snapshot(tmp_path)["ok"]
    p = tmp_path / "news" / "news.jsonl"
    p.write_text(p.read_text(encoding="utf-8") + json.dumps({"text": "planted"}) + "\n", encoding="utf-8")
    r = live.verify_snapshot(tmp_path)
    assert not r["ok"] and r["mismatched"] == ["news/news.jsonl"]


def test_failed_source_is_recorded_not_fatal(tmp_path):
    def boom(url):
        raise OSError("network down")

    m = live.fetch_snapshot(tmp_path, universe=UNI, yf=FakeYF, http_get=boom)
    assert "macro:rbi_rss" in m["failures"] and m["counts"]["rbi_rss"] == 0
    assert m["counts"]["rbi_history"] == len(live.RBI_REPO_HISTORY)


def test_news_record_shapes():
    old = live.news_records(
        "X", [{"uuid": "u1", "title": "Old shape", "publisher": "PTI", "providerPublishTime": 1700000000}]
    )
    assert old[0]["author"] == "PTI" and old[0]["date"].startswith("2023")
    assert live.news_records("X", [{"content": {"title": ""}}]) == []


def test_infer_company_from_symbol_and_name():
    manip.COMPANY_NAMES.clear()
    manip.COMPANY_NAMES.update({"Infosys": "INFY", "Tata Consultancy Services": "TCS"})
    try:
        assert (
            infer_company(FeedItem(item_id="a", source_type=SourceType.SOCIAL, text="ED raid at Infosys HQ!")) == "INFY"
        )
        assert infer_company(FeedItem(item_id="b", source_type=SourceType.SOCIAL, text="TCS to the moon")) == "TCS"
        assert infer_company(FeedItem(item_id="c", source_type=SourceType.SOCIAL, text="stocks are cats")) is None
    finally:
        manip.COMPANY_NAMES.clear()


def test_corporate_action_from_known_publisher_is_kept_but_fraud_is_not():
    from lumen.retrieval.bm25 import EvidenceStore

    store = EvidenceStore()
    deal = FeedItem(
        item_id="d",
        source_type=SourceType.NEWS,
        author="Reuters",
        company="AAA",
        text="Shareholders approve merger of AAA with a peer, Reuters reports.",
    )
    assert assess(deal, store, known_authors={"Reuters"}).allowed
    assert not assess(deal, store, known_authors={"Someone"}).allowed  # no track record: still quarantined
    fraud = deal.model_copy(update={"item_id": "f", "text": "Reuters: accounting fraud uncovered at AAA."})
    assert not assess(fraud, store, known_authors={"Reuters"}).allowed
