"""Part A (data, forecast, portfolio) tests — deterministic, SYNTHETIC data only."""

import json

import numpy as np
import pandas as pd
import pytest

from lumen.forecast import features as F
from lumen.forecast.calibrate import Calibrator, fit_production, walk_forward
from lumen.forecast.macro import RateEvent, estimate_rate_sensitivity, find_rate_events, parse_rate_change
from lumen.forecast.research import run_research
from lumen.ingest.loaders import load_documents, load_earnings, load_prices, load_sectors
from lumen.portfolio.construct import build, stress
from lumen.schemas import Document, Forecast, SourceType, Trust


def regime_prices(n_days=400, n_co=16, seed=1, persist=True):
    """SYNTHETIC: each company has a drift that persists for 60-day regimes, so momentum carries signal."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    rows = []
    for k in range(n_co):
        drift = np.repeat(rng.normal(0, 0.003, n_days // 60 + 1), 60)[:n_days] if persist else np.zeros(n_days)
        px = 100 * np.cumprod(1 + rng.normal(drift, 0.012))
        rows += [
            {"date": d, "company": f"T{k:02d}", "close": p, "volume": 1e5 * (1 + rng.random())}
            for d, p in zip(dates, px, strict=True)
        ]
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- loaders
def test_loader_wide_prices_aliases_and_index(tmp_path):
    d = pd.bdate_range("2025-01-01", periods=5)
    pd.DataFrame({"Date": d, "A01": range(5), "B02": range(10, 15), "NIFTY50": range(100, 105)}).to_csv(
        tmp_path / "close_prices.csv", index=False
    )
    df = load_prices(tmp_path)
    assert set(df.company) == {"A01", "B02", "INDEX"} and len(df) == 15
    assert list(df.columns[:3]) == ["date", "company", "close"]


def test_loader_per_company_files_and_sectors(tmp_path):
    (tmp_path / "prices").mkdir()
    for c in ("A01", "A02"):
        pd.DataFrame(
            {"Trade_Date": pd.bdate_range("2025-01-01", periods=3), "Adj Close": [1, 2, 3], "Volume": [5, 5, 5]}
        ).to_csv(tmp_path / "prices" / f"{c}.csv", index=False)
    pd.DataFrame({"Ticker": ["A01", "A02"], "Industry": ["IT", "Auto"]}).to_csv(tmp_path / "companies.csv", index=False)
    df = load_prices(tmp_path)
    assert set(df.company) == {"A01", "A02"} and "volume" in df.columns
    assert load_sectors(tmp_path) == {"A01": "IT", "A02": "Auto"}


def test_loader_documents_from_tables_and_folders(tmp_path):
    (tmp_path / "news").mkdir()
    (tmp_path / "filings" / "A07").mkdir(parents=True)
    pd.DataFrame(
        {
            "headline": ["A03 wins order"],
            "body": ["Company A03 won a Rs 50 crore order."],
            "ticker": ["A03"],
            "published_at": ["2025-02-01"],
        }
    ).to_csv(tmp_path / "news" / "feed.csv", index=False)
    (tmp_path / "filings" / "A07" / "q2.txt").write_text("Revenue rose 10%.")
    (tmp_path / "rbi.jsonl").write_text(json.dumps({"date": "2025-02-07", "text": "RBI cut the repo rate by 25 bps."}))
    docs = {d.source_type: d for d in load_documents(tmp_path)}
    assert docs[SourceType.NEWS].company == "A03" and "A03 wins order" in docs[SourceType.NEWS].text
    assert docs[SourceType.NEWS].date == pd.Timestamp("2025-02-01")
    assert docs[SourceType.FILING].company == "A07" and docs[SourceType.FILING].trust == Trust.HIGH
    assert docs[SourceType.MACRO].company is None


def test_earnings_surprise_table(tmp_path):
    pd.DataFrame({"company": ["A01"], "date": ["2025-01-03"], "eps_actual": [11.0], "eps_estimate": [10.0]}).to_csv(
        tmp_path / "earnings.csv", index=False
    )
    e = load_earnings(tmp_path)
    assert e.surprise.iloc[0] == pytest.approx(0.1)


# ---------------------------------------------------------------- features
def test_features_have_no_lookahead():
    prices = regime_prices(n_days=200)
    t = F.wide_close(prices).index[120]
    full = F.feature_panel(prices).xs(t, level="date")
    cut = F.feature_panel(prices[prices.date <= t]).xs(t, level="date")
    pd.testing.assert_frame_equal(full, cut)


def test_labels_match_manual_computation():
    prices = regime_prices(n_days=120)
    close = F.wide_close(prices)
    idx = close.pct_change().mean(axis=1)
    t = close.index[50]
    fwd = close.iloc[70] / close.iloc[50] - 1
    idx_fwd = (1 + idx.iloc[51:71]).prod() - 1
    pd.testing.assert_series_equal(F.label_at(prices, t), (fwd > idx_fwd).astype(int), check_names=False)
    assert F.label_at(prices, close.index[-5]).empty  # tail has no label


def test_training_set_shape():
    prices = regime_prices(n_days=200)
    tr = F.training_set(prices)
    assert set(F.FEATURES + ["y", "t", "company", "excess"]) <= set(tr.columns)
    assert tr["t"].max() <= F.wide_close(prices).index[-21]


# ---------------------------------------------------------------- calibration
def test_model_learns_signal_and_stays_humble():
    prices = regime_prices(seed=6)
    res = walk_forward(F.training_set(prices), F.FEATURES)
    assert res["lambda"] > 0 and res["brier"] < res["brier_base_rate"], res  # momentum regimes are learnable
    assert all(0.30 <= r["mean_p"] <= 0.70 for r in res["reliability"])


def test_no_skill_shrinks_to_base_rate():
    for seed in (2, 3, 4, 5):
        res = walk_forward(F.training_set(regime_prices(persist=False, seed=seed)), F.FEATURES)
        assert res["brier"] <= res["brier_base_rate"] + 0.002, (seed, res["lambda"])  # never much worse than b
    prices = regime_prices(persist=False, seed=3)
    cal = fit_production(F.training_set(prices), F.FEATURES)
    assert cal.lam <= 0.2  # random walk: little or no trust in the model
    assert cal.fit_info["lambda"] == cal.lam


def test_macro_tilt_survives_shrink_but_not_clip():
    cal = Calibrator(base_rate=0.5, lam=0.0)
    assert cal.combine(0.9)[0] == 0.5
    assert cal.combine(0.9, macro_tilt=-0.4)[0] < 0.42
    assert cal.combine(0.9, macro_tilt=-5)[0] == 0.30


# ---------------------------------------------------------------- macro
@pytest.mark.parametrize(
    "text,bps",
    [
        ("RBI raises repo rate by 50 bps to 7.0%.", 50),
        ("The MPC hiked the policy rate by 0.25 percentage points.", 25),
        ("RBI cut the repo rate by 25 basis points to 6.25%.", -25),
        ("The repo rate was kept unchanged at 6.50%. Inflation increased slightly.", 0),
        ("RBI raised the repo rate.", 25),
        ("Inflation rose to 6% in March.", None),
    ],
)
def test_parse_rate_change(text, bps):
    assert parse_rate_change(text) == bps


def test_rate_sensitivity_recovers_planted_effect():
    prices = regime_prices(persist=False, n_co=12, seed=5)
    dates = pd.bdate_range("2023-01-02", periods=400)
    events = [RateEvent(dates[i], 25.0) for i in (80, 160, 240, 320)]
    # plant: T00..T03 fall 6% vs others in the 20 days after each hike
    prices = prices.copy()
    for e in events:
        win = (prices.date > e.date) & (prices.date <= e.date + pd.tseries.offsets.BDay(20))
        for c in ("T00", "T01", "T02", "T03"):
            m = prices.company == c
            steps = win[m].cumsum().clip(upper=20)
            prices.loc[m, "close"] = prices.loc[m, "close"] * (1 - 0.003 * steps.where(steps > 0, 0)).values
    sectors = {f"T{k:02d}": ("Realty" if k < 4 else "IT") for k in range(12)}
    sens = estimate_rate_sensitivity(prices, events, sectors)
    assert sens.n_events == 4
    assert np.mean([sens.per25[c] for c in ("T00", "T01")]) < np.mean([sens.per25[c] for c in ("T08", "T09")]) - 0.02
    assert sens.tilt("T00", 50) < 0 and -0.4 <= sens.tilt("T00", 500) <= 0.4


def test_find_rate_events_ignores_holds_and_undated():
    docs = [
        Document(
            doc_id="a",
            source_type=SourceType.MACRO,
            trust=Trust.HIGH,
            date=pd.Timestamp("2024-02-01"),
            text="RBI hikes repo rate by 25 bps.",
        ),
        Document(
            doc_id="b",
            source_type=SourceType.MACRO,
            trust=Trust.HIGH,
            date=pd.Timestamp("2024-04-01"),
            text="Repo rate unchanged.",
        ),
        Document(doc_id="c", source_type=SourceType.MACRO, trust=Trust.HIGH, text="RBI hikes repo rate by 25 bps."),
    ]
    ev = find_rate_events(docs)
    assert [(e.source, e.bps) for e in ev] == [("a", 25.0)]


# ---------------------------------------------------------------- portfolio
def _fs(n=10, p=0.62):
    return [
        Forecast(
            company=f"C{i}", sector="Bank" if i < 6 else "IT", p_beat_index=p, band_low=0.5, band_high=0.7, p_quant=0.6
        )
        for i in range(n)
    ]


def test_drawdown_brake():
    vols = {f"C{i}": 0.2 for i in range(10)}
    full = build(_fs(), vols, drawdown=0.0).gross
    assert build(_fs(), vols, drawdown=0.09).gross == pytest.approx(full / 2, abs=0.01)
    assert build(_fs(), vols, drawdown=0.2).gross == 0.0


def test_stress_scenarios_and_post_stress_drawdown():
    rep = build(_fs(), {f"C{i}": 0.2 for i in range(10)})
    out, detail = stress(
        rep, {f"C{i}": 1.0 for i in range(10)}, {f"C{i}": -0.02 for i in range(10)}, market_on_hike=-0.01, drawdown=0.05
    )
    assert out["market_-10%"] == pytest.approx(-0.10 * rep.gross, abs=1e-3)
    assert out["rbi_+50bp"] == pytest.approx(-0.03 * rep.gross, abs=1e-3)
    assert out["both"] < out["market_-10%"] and out["drawdown_after_worst"] < -0.05
    assert set(detail["both"]) == {p.company for p in rep.positions}


def test_research_end_to_end_with_paper_track():
    prices = regime_prices()
    r = run_research(prices, [], {f"T{k:02d}": "IT" if k % 2 else "Auto" for k in range(16)})
    s = r.summary()
    json.dumps(s, default=str)  # JSON-safe for /evals
    t = s["paper_track"]
    assert t["periods"] >= 2 and t["points"][0]["equity"] == 1.0
    assert 0 <= t["max_drawdown"] < 1 and "rate_sensitivity" in s
    assert set(r.vols) == set(r.betas) == set(F.wide_close(prices).columns)


# ---------------------------------------------------------------- citation audit trail
def test_pipeline_keeps_dropped_claims_and_reports_pass_rate(monkeypatch):
    import lumen.agents.debate as D
    from lumen.citations.verifier import verify_all
    from lumen.ingest.chunker import chunk_document
    from lumen.pipeline import Desk
    from lumen.retrieval.bm25 import EvidenceStore
    from lumen.schemas import Claim

    prices = regime_prices(n_days=200, n_co=4)
    doc = Document(
        doc_id="filings/T00",
        company="T00",
        source_type=SourceType.FILING,
        trust=Trust.HIGH,
        text="Revenue from operations rose 14.2% year on year to Rs 1,240 crore in Q2.",
    )
    store = EvidenceStore(chunk_document(doc))
    cid = store.chunks[0].chunk_id
    proposed = [
        Claim(
            text="Revenue grew 14.2%",
            doc_id=doc.doc_id,
            chunk_id=cid,
            agent="bull",
            quote="Revenue from operations rose 14.2% year on year",
        ),
        Claim(
            text="Revenue grew 18%",
            doc_id=doc.doc_id,
            chunk_id=cid,
            agent="bull",
            quote="Revenue from operations rose 14.2% year on year",
        ),
        Claim(
            text="Debt doubled", doc_id=doc.doc_id, chunk_id="nope:p1:0", agent="bear", quote="debt doubled in the year"
        ),
    ]

    def fake_debate(company, store_, quant):
        kept, dropped = verify_all(proposed, store_, use_llm=False)
        return {
            "claims": kept,
            "dropped": dropped,
            "judge": {"stance": 0.2, "evidence_strength": 0.5, "abstain": False, "thesis": "t", "risks": []},
        }

    monkeypatch.setattr(D, "debate", fake_debate)
    r = run_research(prices, [doc], {})
    desk = Desk(prices=prices, store=store, sectors={}, calibrator=r.calibrator, research=r, use_llm=True)
    f = desk.run_company("T00")
    assert len(f.claims) == 1 and len(f.dropped_claims) == 2 and f.citation_pass_rate == pytest.approx(1 / 3, abs=1e-3)
    s = desk.citation_stats()
    assert (s["proposed"], s["verified"], s["dropped"]) == (3, 1, 2)
    assert s["by_reason"] == {"numbers not in quote": 1, "cited passage does not exist": 1}
    assert s["by_agent"]["bear"]["pass_rate"] == 0.0 and s["unsupported_in_output"] == 0
    json.dumps(s, default=str)


def test_citation_stats_empty_without_llm():
    from lumen.citations.verifier import citation_stats

    f = Forecast(company="X", p_beat_index=0.5, band_low=0.4, band_high=0.6, p_quant=0.5)
    assert citation_stats([f])["pass_rate"] is None


def test_verifier_ignores_digits_inside_company_codes():
    from lumen.citations.verifier import _nums, verify_claim
    from lumen.ingest.chunker import chunk_document
    from lumen.retrieval.bm25 import EvidenceStore
    from lumen.schemas import Claim

    assert _nums("Company A17's revenue rose 14.2% to Rs 1,240 crore in Q2 FY24") == {"14.2", "1240"}
    doc = Document(
        doc_id="f/A17",
        company="A17",
        source_type=SourceType.FILING,
        trust=Trust.HIGH,
        text="Revenue from operations rose 14.2% year on year to Rs 1,240 crore in Q2.",
    )
    s = EvidenceStore(chunk_document(doc))
    c = Claim(
        text="Company A17's revenue rose 14.2%",
        doc_id="f/A17",
        chunk_id=s.chunks[0].chunk_id,
        quote="Revenue from operations rose 14.2% year on year",
    )
    assert verify_claim(c, s, use_llm=False).verified
