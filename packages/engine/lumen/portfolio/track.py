"""Walk-forward PAPER track record of the portfolio rules.

Uses only out-of-sample quant forecasts (from calibrate.walk_forward): at each non-overlapping
20-day rebalance date the rules in construct.build() pick weights from that day's forecasts,
the drawdown brake sees the equity so far, and the next 20 days of returns are booked.
No LLM is involved, so this measures the rules + quant model honestly and for free.
Its final drawdown is what the live desk's drawdown brake uses.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from lumen import config
from lumen.forecast.features import build_index, wide_close
from lumen.portfolio.construct import build
from lumen.schemas import Forecast


def paper_track(prices: pd.DataFrame, preds: pd.DataFrame, sectors: dict[str, str], horizon: int = 20) -> dict:
    """preds: rows (t, company, p, vol_60, ...) from walk_forward(return_predictions=True)."""
    if preds is None or preds.empty:
        return {"points": [], "note": "Not enough history for a paper track record."}
    close = wide_close(prices)
    idx = build_index(prices)
    fwd = close.shift(-horizon) / close - 1
    idx_fwd = np.expm1(np.log1p(idx.fillna(0.0)).rolling(horizon).sum().shift(-horizon))

    ts = sorted(preds["t"].unique())
    rebal, last = [], None
    for t in ts:  # non-overlapping holding periods
        i = close.index.get_loc(t)
        if last is None or i - last >= horizon:
            rebal.append(t)
            last = i

    equity, peak, bench = 1.0, 1.0, 1.0
    max_dd, hits, invested_periods = 0.0, 0, 0
    points = [
        {
            "date": str(pd.Timestamp(rebal[0]).date()) if rebal else None,
            "equity": 1.0,
            "index": 1.0,
            "gross": 0.0,
            "drawdown": 0.0,
        }
    ]
    for t in rebal:
        if pd.isna(idx_fwd.loc[t]):
            continue
        dd = 1 - equity / peak
        day = preds[preds.t == t]
        fs = [
            Forecast(
                company=r.company,
                sector=sectors.get(r.company),
                p_beat_index=float(r.p),
                band_low=float(r.p),
                band_high=float(r.p),
                p_quant=float(r.p),
            )
            for r in day.itertuples()
        ]
        vols = dict(zip(day.company, day.vol_60, strict=True)) if "vol_60" in day else {}
        rep = build(fs, vols, drawdown=dd)
        r = sum(p.weight * float(fwd.loc[t, p.company]) for p in rep.positions if pd.notna(fwd.loc[t, p.company]))
        ri = float(idx_fwd.loc[t])
        equity *= 1 + r
        bench *= 1 + ri
        peak = max(peak, equity)
        max_dd = max(max_dd, 1 - equity / peak)
        if rep.gross > 0:
            invested_periods += 1
            hits += int(r > ri * rep.gross)  # beat the same exposure held in the index
        end = close.index[min(close.index.get_loc(t) + horizon, len(close.index) - 1)]
        points.append(
            {
                "date": str(pd.Timestamp(end).date()),
                "equity": round(equity, 4),
                "index": round(bench, 4),
                "gross": round(rep.gross, 3),
                "drawdown": round(1 - equity / peak, 4),
            }
        )

    n = len(points) - 1
    return {
        "points": points,
        "periods": n,
        "total_return": round(equity - 1, 4),
        "index_return": round(bench - 1, 4),
        "max_drawdown": round(max_dd, 4),
        "current_drawdown": round(1 - equity / peak, 4),
        "invested_periods": invested_periods,
        "hit_rate_vs_index": round(hits / invested_periods, 3) if invested_periods else None,
        "rules": {
            "entry_p": config.ENTRY_P,
            "max_position": config.MAX_POSITION,
            "max_sector": config.MAX_SECTOR,
            "min_cash": config.MIN_CASH,
            "dd_halve": config.DD_HALVE,
            "dd_flat": config.DD_FLAT,
        },
        "note": (
            "Out-of-sample paper simulation of the portfolio rules using quant-only forecasts "
            f"(no LLM), rebalanced every {horizon} trading days, cash earns 0. Past simulated results "
            "do not predict future returns."
        ),
    }
