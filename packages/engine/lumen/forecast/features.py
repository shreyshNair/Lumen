"""Quant features + labels from prices. OWNER: A.

All features are computed once for every (date, company) with trailing windows only, so
`features_at(t)` uses data up to and including t (no look-ahead) and the rolled-back
training set costs one pass instead of one pivot per cut-off.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

FEATURES = ["mom_20", "mom_60", "rs_20", "vol_60", "vol_spike", "dist_high_60", "earn_surprise"]
EARN_DECAY_DAYS = 60  # a results surprise is "news" for ~one quarter, fading linearly


def wide_close(prices: pd.DataFrame) -> pd.DataFrame:
    return prices[prices.company != "INDEX"].pivot(index="date", columns="company", values="close").sort_index()


def build_index(prices: pd.DataFrame) -> pd.Series:
    """Daily index returns: the dataset's INDEX series if present, else equal-weight of all companies."""
    close = wide_close(prices)
    if "INDEX" in set(prices["company"]):
        s = prices[prices.company == "INDEX"].set_index("date")["close"].sort_index()
        return s.reindex(close.index).ffill().pct_change()
    return close.pct_change().mean(axis=1)


def _compound(r: pd.DataFrame | pd.Series, window: int) -> pd.DataFrame | pd.Series:
    """Trailing compounded return over `window` periods."""
    return np.expm1(np.log1p(r.fillna(0.0)).rolling(window, min_periods=1).sum())


def _earnings_panel(earnings: Optional[pd.DataFrame], dates: pd.DatetimeIndex, cols: pd.Index) -> pd.DataFrame:
    out = pd.DataFrame(0.0, index=dates, columns=cols)
    if earnings is None or earnings.empty:
        return out
    for co, g in earnings.groupby("company"):
        if co not in out.columns:
            continue
        s = g.set_index("date")["surprise"].clip(-1, 1).sort_index()
        s = s[~s.index.duplicated(keep="last")]
        last = s.reindex(dates, method="ffill")  # most recent surprise known at each date
        when = pd.Series(s.index, index=s.index).reindex(dates, method="ffill")
        age = (dates.to_series() - when).dt.days
        decay = (1 - age / EARN_DECAY_DAYS).clip(lower=0)
        out[co] = (last * decay).fillna(0.0).values
    return out


def feature_panel(prices: pd.DataFrame, earnings: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """MultiIndex (date, company) -> FEATURES, trailing-window only."""
    close = wide_close(prices)
    rets = close.pct_change()
    idx = build_index(prices)
    f = {
        "mom_20": close / close.shift(20) - 1,
        "mom_60": close / close.shift(60) - 1,
        "vol_60": rets.rolling(60, min_periods=10).std() * np.sqrt(252),
        "dist_high_60": close / close.rolling(60, min_periods=1).max() - 1,
    }
    f["rs_20"] = f["mom_20"].sub(_compound(idx, 20), axis=0)
    if "volume" in prices.columns and prices["volume"].notna().any():
        vol = prices[prices.company != "INDEX"].pivot(index="date", columns="company", values="volume").sort_index()
        vol = vol.reindex(close.index)
        f["vol_spike"] = vol.rolling(5, min_periods=1).mean() / vol.rolling(60, min_periods=20).mean().replace(0, np.nan) - 1
    else:
        f["vol_spike"] = close * 0.0
    f["earn_surprise"] = _earnings_panel(earnings, close.index, close.columns)
    panel = pd.concat({k: v.stack(future_stack=True) for k, v in f.items()}, axis=1)
    panel.index.names = ["date", "company"]
    return panel.replace([np.inf, -np.inf], np.nan).fillna(0.0)[FEATURES]


def features_at(prices: pd.DataFrame, t: pd.Timestamp, panel: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """One row per company using data up to and including t."""
    panel = panel if panel is not None else feature_panel(prices.loc[prices.date <= t])
    return panel.xs(t, level="date")


def forward_excess(prices: pd.DataFrame, horizon: int = 20) -> pd.DataFrame:
    """date x company: company return over (t, t+h] minus index return over the same days. NaN at the tail."""
    close = wide_close(prices)
    idx = build_index(prices)
    fwd = close.shift(-horizon) / close - 1
    idx_fwd = np.expm1(np.log1p(idx.fillna(0.0)).rolling(horizon).sum().shift(-horizon))
    idx_fwd.iloc[len(idx_fwd) - horizon:] = np.nan
    return fwd.sub(idx_fwd, axis=0)


def label_at(prices: pd.DataFrame, t: pd.Timestamp, horizon: int = 20) -> pd.Series:
    """1 if the company beats the index over the next `horizon` trading days after t."""
    ex = forward_excess(prices, horizon).loc[t].dropna()
    return (ex > 0).astype(int)


def training_set(prices: pd.DataFrame, horizon: int = 20, step: int = 5, warmup: int = 65,
                 earnings: Optional[pd.DataFrame] = None, panel: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Roll the cut-off back through visible history -> (t, company, features..., y, excess)."""
    dates = wide_close(prices).index
    if len(dates) <= warmup + horizon:
        return pd.DataFrame()
    panel = panel if panel is not None else feature_panel(prices, earnings)
    ex = forward_excess(prices, horizon)
    ts = dates[warmup : len(dates) - horizon : step]
    X = panel.loc[panel.index.get_level_values("date").isin(ts)]
    e = ex.loc[ts].stack().rename("excess")
    e.index.names = ["date", "company"]
    df = X.join(e, how="inner").dropna(subset=["excess"])
    df["y"] = (df["excess"] > 0).astype(int)
    return df.reset_index().rename(columns={"date": "t"})
