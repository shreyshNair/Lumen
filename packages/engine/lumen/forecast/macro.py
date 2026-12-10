"""Macro (RBI rate) shocks: parse them, estimate each company's sensitivity from the dataset,
and turn an accepted live rate change into a deterministic forecast tilt + stress loss.

Deterministic on purpose: a real rate hike must visibly move forecasts even if the LLM is
slow or down during judging.

Estimation: for every past RBI hike/cut found in the macro feed, take each company's
20-day excess return after the decision, scale it to "per +25 bp", and average. Few events
means noisy estimates, so each company is shrunk toward its sector mean and the sector
toward a prior (empirical Bayes with n_events as the evidence weight).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Prior: 20-day excess return per +25 bp hike, by sector (negative = tends to lag the market).
# Only used when the dataset has no (or too few) past rate decisions. A overrides from data.
SECTOR_RATE_PRIOR = {
    "Real Estate": -0.012,
    "Realty": -0.012,
    "Auto": -0.008,
    "NBFC": -0.009,
    "Financial Services": -0.005,
    "Capital Goods": -0.006,
    "Infrastructure": -0.007,
    "Metals": -0.003,
    "Consumer Durables": -0.006,
    "Banking": 0.002,
    "Banks": 0.002,
    "IT": 0.003,
    "Pharma": 0.003,
    "Healthcare": 0.003,
    "FMCG": 0.003,
    "Energy": 0.0,
    "Oil & Gas": 0.0,
    "Telecom": -0.002,
    "Unknown": 0.0,
}
PRIOR_STRENGTH = 2.0  # prior counts as this many events
MAX_TILT = 0.4  # hard cap on the logit shift from one macro factor
MARKET_PRIOR = -0.005  # index 20-day return per +25 bp hike (prior)

BPS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:bps|basis points?|bp)\b", re.I)
PCT_BY = re.compile(r"\bby\s+(\d+(?:\.\d+)?)\s*(?:%|per\s*cent|percent(?:age)?\s*points?|pp|ppt)", re.I)
HIKE = re.compile(r"\b(hike[sd]?|rais(?:e|es|ed|ing)|increas(?:e|es|ed|ing)|tighten(?:s|ed|ing)?)\b", re.I)
CUT = re.compile(
    r"\b(cut(?:s|ting)?|lower(?:s|ed|ing)?|reduc(?:e|es|ed|ing)|eas(?:e|es|ed|ing)|slash(?:es|ed)?)\b", re.I
)
HOLD = re.compile(r"\b(unchanged|on hold|kept|keeps|maintain(?:s|ed)?|status quo|paused?)\b", re.I)
RATE = re.compile(r"\b(repo|policy rate|interest rate|benchmark rate|key rate|reverse repo)\b", re.I)


def parse_rate_change(text: str) -> float | None:
    """Change in basis points (+ hike, − cut), 0.0 for an explicit hold, None if not a rate decision."""
    if not RATE.search(text):
        return None
    # Look at the sentence that mentions the rate, so "inflation increased" elsewhere doesn't flip the sign.
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text) if RATE.search(s)] or [text]
    s = sents[0]
    hike, cut, hold = HIKE.search(s), CUT.search(s), HOLD.search(s)
    if hold and not (hike or cut):
        return 0.0
    if hike and cut:  # noqa: SIM108 - both words present: the one mentioned first is the decision
        sign = 1 if hike.start() < cut.start() else -1
    else:
        sign = 1 if hike else -1 if cut else 0
    if sign == 0:
        return 0.0
    m = BPS.search(s) or BPS.search(text)
    if m:
        size = float(m.group(1))
    else:
        p = PCT_BY.search(s)
        size = float(p.group(1)) * 100 if p else 25.0
    return sign * size


@dataclass
class RateEvent:
    date: pd.Timestamp
    bps: float
    source: str = ""


def find_rate_events(docs: Iterable) -> list[RateEvent]:
    """Past rate decisions in the dataset's macro feed (dated docs with a non-zero change)."""
    out, seen = [], set()
    for d in docs:
        if getattr(d, "date", None) is None:
            continue
        bps = parse_rate_change(d.text)
        if not bps:
            continue
        day = pd.Timestamp(d.date).normalize()
        if day in seen:
            continue
        seen.add(day)
        out.append(RateEvent(day, bps, d.doc_id))
    return sorted(out, key=lambda e: e.date)


@dataclass
class RateSensitivity:
    """Per-company 20-day excess return per +25 bp, plus how it was obtained."""

    per25: dict[str, float] = field(default_factory=dict)
    excess_sd: dict[str, float] = field(default_factory=dict)  # sd of 20d excess returns (for the logit map)
    n_events: int = 0
    source: str = "prior"
    events: list[dict] = field(default_factory=list)
    raw: dict[str, float] = field(default_factory=dict)  # unshrunk company estimates
    market_per25: float = MARKET_PRIOR  # index 20-day return per +25 bp

    def impact(self, company: str, bps: float) -> float:
        """Expected 20-day excess return for a `bps` move."""
        return self.per25.get(company, 0.0) * bps / 25.0

    def tilt(self, company: str, bps: float) -> float:
        """Logit shift for P(beat index): excess ~ N(mu, sd) -> P = Φ(mu/sd) ≈ σ(1.7·mu/sd)."""
        sd = max(self.excess_sd.get(company, 0.06), 0.02)
        raw = 1.7 * self.impact(company, bps) / sd
        return float(MAX_TILT * np.tanh(raw / MAX_TILT))  # smooth cap: keeps the ranking between companies


def estimate_rate_sensitivity(
    prices: pd.DataFrame, events: list[RateEvent], sectors: dict[str, str], horizon: int = 20
) -> RateSensitivity:
    from lumen.forecast.features import forward_excess, wide_close

    close = wide_close(prices)
    ex = forward_excess(prices, horizon)
    excess_sd = ex.std().fillna(0.06).to_dict()
    companies = list(close.columns)
    prior = {c: SECTOR_RATE_PRIOR.get(sectors.get(c) or "Unknown", 0.0) for c in companies}

    from lumen.forecast.features import build_index

    idx = build_index(prices)
    idx_fwd = np.expm1(np.log1p(idx.fillna(0.0)).rolling(horizon).sum().shift(-horizon))
    samples: dict[str, list[float]] = {c: [] for c in companies}
    mkt: list[float] = []
    used = []
    for e in events:
        # last close on/before the announcement; the 20-day window starts the next session
        pos = close.index.searchsorted(e.date, side="right") - 1
        if pos < 0 or pos + horizon >= len(close.index):
            continue
        t = close.index[pos]
        row = ex.loc[t]
        scale = 25.0 / e.bps  # per +25 bp; a cut counts with flipped sign
        for c in companies:
            if pd.notna(row.get(c)):
                samples[c].append(float(row[c]) * scale)
        if pd.notna(idx_fwd.loc[t]):
            mkt.append(float(idx_fwd.loc[t]) * scale)
        used.append({"date": str(e.date.date()), "bps": e.bps, "source": e.source})

    if not used:
        return RateSensitivity(
            per25=prior, excess_sd=excess_sd, n_events=0, source="prior (no past rate decisions in dataset)"
        )

    raw = {c: float(np.mean(v)) for c, v in samples.items() if v}
    n = {c: len(v) for c, v in samples.items()}
    # sector means of raw estimates, shrunk to the sector prior
    by_sec: dict[str, list[float]] = {}
    for c, v in raw.items():
        by_sec.setdefault(sectors.get(c) or "Unknown", []).append(v)
    sec_mean = {}
    for s, vals in by_sec.items():
        k = len(vals) * len(used)
        p0 = SECTOR_RATE_PRIOR.get(s, 0.0)
        sec_mean[s] = (k * float(np.mean(vals)) + PRIOR_STRENGTH * p0) / (k + PRIOR_STRENGTH)
    per25 = {}
    for c in companies:
        target = sec_mean.get(sectors.get(c) or "Unknown", prior[c])
        if c in raw:
            per25[c] = (n[c] * raw[c] + PRIOR_STRENGTH * target) / (n[c] + PRIOR_STRENGTH)
        else:
            per25[c] = target
    market = (sum(mkt) + PRIOR_STRENGTH * MARKET_PRIOR) / (len(mkt) + PRIOR_STRENGTH)
    return RateSensitivity(
        per25={c: round(v, 5) for c, v in per25.items()},
        excess_sd=excess_sd,
        n_events=len(used),
        source=f"estimated from {len(used)} past rate decision(s)",
        events=used,
        raw={c: round(v, 5) for c, v in raw.items()},
        market_per25=round(market, 5),
    )


def rate_tilt(sector: str | None, bps: float, overrides: dict[str, float] | None = None) -> float:
    """Backwards-compatible sector-level logit tilt (used only when no RateSensitivity is available)."""
    per25 = (overrides or {}).get(sector or "Unknown", SECTOR_RATE_PRIOR.get(sector or "Unknown", 0.0))
    return float(MAX_TILT * np.tanh(1.7 * per25 * bps / 25.0 / 0.06 / MAX_TILT))


def describe(company: str, sector: str | None, sens: RateSensitivity, bps: float) -> str:
    """One plain-English 'why' line for the shock diff table."""
    imp = sens.impact(company, bps)
    direction = "up" if bps > 0 else "down"
    who = f"{company}" + (f" ({sector})" if sector else "")
    if sens.n_events:
        basis = f"after {sens.n_events} past rate decision(s) in the data"
    else:
        basis = "based on how its sector usually reacts"
    if abs(imp) < 0.002:
        return f"Rates {direction} {abs(bps):.0f} bp: {who} has barely reacted to rate moves {basis}."
    verb = "lagged" if imp < 0 else "outpaced"
    return (
        f"Rates {direction} {abs(bps):.0f} bp: {who} has typically {verb} the market by "
        f"~{abs(imp) * 100:.1f}% over 4 weeks {basis}."
    )
