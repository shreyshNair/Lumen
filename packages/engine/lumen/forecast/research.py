"""Part A in one call: features, calibrated quant model, backtest, rate sensitivity, paper track.

Shared by the live desk (pipeline.Desk.load), the backtest script and the tests so the
numbers on the Proof and Portfolio pages are exactly the ones the desk uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from lumen.forecast import features as F
from lumen.forecast.calibrate import Calibrator, fit_production, walk_forward
from lumen.forecast.macro import RateSensitivity, estimate_rate_sensitivity, find_rate_events
from lumen.portfolio.track import paper_track
from lumen.schemas import Document, SourceType


@dataclass
class QuantResearch:
    panel: pd.DataFrame
    calibrator: Calibrator
    backtest: dict
    rate: RateSensitivity
    track: dict
    vols: dict[str, float] = field(default_factory=dict)
    betas: dict[str, float] = field(default_factory=dict)

    def summary(self) -> dict:
        """JSON-safe summary for outputs/backtest.json and the /evals endpoint."""
        return self.backtest | {
            "production": self.calibrator.fit_info,
            "rate_sensitivity": {
                "source": self.rate.source,
                "n_events": self.rate.n_events,
                "events": self.rate.events,
                "market_per25bp": self.rate.market_per25,
                "per25bp": dict(sorted(self.rate.per25.items(), key=lambda kv: kv[1])),
            },
            "paper_track": self.track,
        }


def risk_stats(prices: pd.DataFrame, window: int = 60) -> tuple[dict[str, float], dict[str, float]]:
    """Annualised 60-day volatility and 60-day beta vs the index, as of the last date."""
    close = F.wide_close(prices)
    rets = close.pct_change().iloc[-window:]
    idx = F.build_index(prices).iloc[-window:]
    vols = (rets.std() * (252**0.5)).fillna(0.3).to_dict()
    var = idx.var()
    betas = {c: (float(rets[c].cov(idx) / var) if var and pd.notna(rets[c].cov(idx)) else 1.0) for c in rets.columns}
    return vols, betas


def run_research(
    prices: pd.DataFrame,
    docs: list[Document],
    sectors: dict[str, str],
    earnings: pd.DataFrame | None = None,
    horizon: int = 20,
) -> QuantResearch:
    panel = F.feature_panel(prices, earnings)
    train = F.training_set(prices, horizon=horizon, panel=panel)
    if len(train) and train["t"].nunique() >= 8:
        bt = walk_forward(train, F.FEATURES, return_predictions=True)
        preds = bt.pop("_predictions")
        bt.pop("_calibrator", None)
        cal = fit_production(train, F.FEATURES)
    else:
        bt, preds = {"note": "Not enough history for a backtest."}, None
        cal = Calibrator().fit(train, F.FEATURES) if len(train) else Calibrator()
    events = find_rate_events(d for d in docs if d.source_type == SourceType.MACRO)
    rate = estimate_rate_sensitivity(prices, events, sectors, horizon)
    track = paper_track(prices, preds, sectors, horizon) if preds is not None else {"points": []}
    vols, betas = risk_stats(prices)
    return QuantResearch(panel=panel, calibrator=cal, backtest=bt, rate=rate, track=track, vols=vols, betas=betas)
