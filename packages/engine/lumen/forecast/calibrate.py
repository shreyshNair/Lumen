"""Turn quant signal + debate stance into a calibrated, humble probability.

p_final = clip( σ( logit(b + λ·(p_quant − b)) + tilt·stance·strength + macro_tilt ), floor, ceil )
Brier punishes overconfidence, so λ < 1 and a hard clip are features, not bugs.
λ is chosen out-of-sample and may be 0 (pure base rate) if the model has no skill.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from lumen import config

LAMBDA_GRID = np.round(np.linspace(0.0, 1.0, 21), 2)


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability(p: np.ndarray, y: np.ndarray, bins: int = 8, lo: float = 0.0, hi: float = 1.0) -> list[dict]:
    p, y = np.asarray(p), np.asarray(y)
    edges = np.linspace(lo, hi, bins + 1)
    out = []
    for i, (a, b) in enumerate(zip(edges[:-1], edges[1:], strict=True)):
        m = (p >= a) & ((p < b) if i < bins - 1 else (p <= b))
        if m.any():
            out.append(
                {"bin": f"{a:.2f}-{b:.2f}", "mean_p": float(p[m].mean()), "freq": float(y[m].mean()), "n": int(m.sum())}
            )
    return out


def expected_calibration_error(p: np.ndarray, y: np.ndarray, bins: int = 8) -> float:
    rel = reliability(p, y, bins, lo=config.P_FLOOR, hi=config.P_CEIL)
    n = sum(r["n"] for r in rel) or 1
    return float(sum(r["n"] * abs(r["mean_p"] - r["freq"]) for r in rel) / n)


@dataclass
class Calibrator:
    base_rate: float = 0.5
    lam: float = config.SHRINK_LAMBDA
    tilt: float = config.JUDGE_TILT
    floor: float = config.P_FLOOR
    ceil: float = config.P_CEIL
    model: object = None
    features: list[str] = field(default_factory=list)
    resid_sd: float = 0.08  # spread of out-of-sample (p - y) per bin, used for the band
    fit_info: dict = field(default_factory=dict)

    # ---- quant model -------------------------------------------------------
    def fit(self, train: pd.DataFrame, features: list[str]) -> Calibrator:
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        self.features = features
        self.base_rate = float(train["y"].mean())
        if train["y"].nunique() < 2:
            self.model = None
            return self
        self.model = make_pipeline(StandardScaler(), LogisticRegression(C=0.3, max_iter=1000))
        self.model.fit(train[features].values, train["y"].values)
        return self

    def p_quant(self, X: pd.DataFrame) -> np.ndarray:
        if self.model is None:
            return np.full(len(X), self.base_rate)
        return self.model.predict_proba(X[self.features].values)[:, 1]

    def shrink(self, p_raw: np.ndarray | float) -> np.ndarray | float:
        return np.clip(self.base_rate + self.lam * (np.asarray(p_raw) - self.base_rate), self.floor, self.ceil)

    # ---- final combination -------------------------------------------------
    def combine(
        self, p_quant: float, stance: float = 0.0, strength: float = 0.0, abstain: bool = False, macro_tilt: float = 0.0
    ) -> tuple[float, float, float]:
        """Returns (p, band_low, band_high).

        macro_tilt is a logit shift from an accepted macro shock, estimated (and already shrunk) from past
        events in the dataset. It is applied AFTER λ, because λ measures the quant model's skill, not the
        reliability of a verified rate decision. It still goes through the hard clip.
        """
        if abstain:
            p = self.base_rate
        else:
            stance = max(-1.0, min(1.0, stance))
            strength = max(0.0, min(1.0, strength))
            # λ shrinks only the price model (it measures the model's out-of-sample skill). The judge's verdict
            # is separate evidence: a bounded log-odds tilt (≤ ±tilt, scaled by evidence strength) on top.
            p = self.base_rate + self.lam * (p_quant - self.base_rate)
            p = _sigmoid(_logit(p) + self.tilt * stance * strength)
        if macro_tilt:
            p = _sigmoid(_logit(p) + macro_tilt)
        p = min(max(p, self.floor), self.ceil)
        # Band = uncertainty of the *estimate*: model error from the backtest, wider with weak evidence.
        half = self.resid_sd * (1.5 if abstain else (1.4 - 0.6 * max(0.0, min(1.0, strength))))
        half = min(max(half, 0.04), 0.15)
        return round(p, 3), round(max(p - half, 0.0), 3), round(min(p + half, 1.0), 3)

    def tune_lambda(
        self, p_raw: np.ndarray, y: np.ndarray, grid=LAMBDA_GRID, groups=None, overlap: float = 1.0
    ) -> float:
        """One-standard-error rule: the SMALLEST λ whose Brier is statistically tied with the best one.

        Picking the raw minimum on a small validation slice overfits (it happily trusts a noise model);
        ties go to the humbler forecast, which is what Brier rewards out-of-sample.
        Rows sharing a cut-off date move together (same market), and overlapping 20-day labels repeat
        information, so the SE is computed over per-date means (`groups`) and inflated by √overlap.
        """
        p_raw, y = np.asarray(p_raw, float), np.asarray(y, float)
        if len(y) < 10:
            self.lam = 0.0
            return self.lam
        g = np.asarray(groups) if groups is not None else np.arange(len(y))
        losses = {
            float(lam): (np.clip(self.base_rate + lam * (p_raw - self.base_rate), self.floor, self.ceil) - y) ** 2
            for lam in grid
        }
        best = min(losses, key=lambda lam: losses[lam].mean())
        for lam in sorted(losses):
            d = pd.Series(losses[lam] - losses[best]).groupby(g).mean()
            se = d.std(ddof=1) / np.sqrt(len(d)) * np.sqrt(max(overlap, 1.0)) if len(d) > 1 else 0.0
            if d.mean() <= se:
                self.lam = lam
                return self.lam
        self.lam = best
        return self.lam

    def _fit_band(self, p: np.ndarray, y: np.ndarray) -> None:
        """Typical gap between predicted p and realised hit-rate across bins of the validation set."""
        rel = reliability(p, y, bins=6, lo=self.floor, hi=self.ceil)
        if rel:
            n = sum(r["n"] for r in rel)
            gap = math.sqrt(sum(r["n"] * (r["mean_p"] - r["freq"]) ** 2 for r in rel) / n)
            se = math.sqrt(0.25 / max(n / len(rel), 1))
            self.resid_sd = float(max(gap, se, 0.04))


def _split_times(df: pd.DataFrame, frac: float, gap: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Time split with an embargo of `gap` cut-offs so overlapping 20-day labels don't leak."""
    ts = sorted(df["t"].unique())
    i = int(len(ts) * frac)
    left, right = ts[: max(i - gap, 1)], ts[i:]
    return df[df.t.isin(left)], df[df.t.isin(right)]


def _overlap(df: pd.DataFrame, horizon: int = config.HORIZON_DAYS) -> float:
    """How many cut-offs share each 20-day label window (e.g. step 5 -> 4)."""
    ts = pd.Series(sorted(df["t"].unique()))
    if len(ts) < 2:
        return 1.0
    step_days = max(float(ts.diff().dt.days.median()) * 5 / 7, 1.0)  # calendar -> trading days
    return max(1.0 + config.LAMBDA_SE_SCALE * (horizon / step_days - 1.0), 1.0)


def fit_production(train: pd.DataFrame, features: list[str], gap: int = 4) -> Calibrator:
    """Fit for the live desk: tune λ and the band out-of-sample on the latest 30%, then refit on all data."""
    if train.empty or train["t"].nunique() < 8:
        return Calibrator().fit(train, features) if len(train) else Calibrator()
    fit, val = _split_times(train, 0.7, gap)
    cal = Calibrator().fit(fit, features)
    cal.tune_lambda(cal.p_quant(val), val["y"].values, groups=val["t"].values, overlap=_overlap(val))
    cal._fit_band(cal.shrink(cal.p_quant(val)), val["y"].values)
    lam, band = cal.lam, cal.resid_sd
    final = Calibrator().fit(train, features)
    final.lam, final.resid_sd = lam, band
    final.fit_info = {
        "lambda": lam,
        "band_sd": round(band, 4),
        "n_train": int(len(train)),
        "base_rate": round(final.base_rate, 4),
        "coefs": _coefs(final),
    }
    return final


def _coefs(cal: Calibrator) -> dict[str, float]:
    if cal.model is None:
        return {}
    lr = cal.model[-1]
    return {f: round(float(c), 4) for f, c in zip(cal.features, lr.coef_[0], strict=True)}


def _verdict(b_model: float, b_base: float, lam: float) -> str:
    skill = 1 - b_model / max(b_base, 1e-9)
    if skill >= 0.005:
        return f"Model beats the base rate out-of-sample (Brier skill {skill:+.1%})."
    return (
        f"No meaningful skill over the base rate (Brier skill {skill:+.1%}); λ={lam:.2f} keeps forecasts "
        "close to it — the honest default."
    )


def walk_forward(
    train: pd.DataFrame, features: list[str], split: float = 0.7, gap: int = 4, return_predictions: bool = False
) -> dict:
    """Backtest on visible history: fit on early cut-offs, tune λ on a later slice, score on the last 30%.

    An embargo of `gap` cut-offs (5 trading days each) separates the slices because 20-day labels overlap.
    """
    tr, te = _split_times(train, split, gap)
    fit, val = _split_times(tr, 0.7, gap)
    cal = Calibrator().fit(fit, features)
    cal.tune_lambda(cal.p_quant(val), val["y"].values, groups=val["t"].values, overlap=_overlap(val))
    cal._fit_band(cal.shrink(cal.p_quant(val)), val["y"].values)
    # refit the model on all pre-test data (λ stays as tuned out-of-sample)
    lam, band = cal.lam, cal.resid_sd
    cal = Calibrator().fit(tr, features)
    cal.lam, cal.resid_sd = lam, band
    p_raw = cal.p_quant(te)
    p = np.array([cal.combine(x)[0] for x in p_raw])
    y = te["y"].values
    b_half = np.full(len(y), 0.5)
    res = {
        "brier": brier(p, y),
        "brier_base_rate": brier(np.full(len(y), cal.base_rate), y),
        "brier_coin_flip": brier(b_half, y),
        "brier_raw_model": brier(p_raw, y),
        "skill_vs_base_rate": 1 - brier(p, y) / max(brier(np.full(len(y), cal.base_rate), y), 1e-9),
        "log_loss": log_loss(p, y),
        "ece": expected_calibration_error(p, y),
        "base_rate": cal.base_rate,
        "test_hit_rate": float(np.mean(y)) if len(y) else float("nan"),
        "lambda": cal.lam,
        "band_sd": cal.resid_sd,
        "n_train": int(len(tr)),
        "n_test": int(len(y)),
        "test_start": str(pd.Timestamp(te["t"].min()).date()) if len(te) else None,
        "test_end": str(pd.Timestamp(te["t"].max()).date()) if len(te) else None,
        "coefs": _coefs(cal),
        "reliability": reliability(p, y, bins=8, lo=cal.floor, hi=cal.ceil),
        "verdict": _verdict(brier(p, y), brier(np.full(len(y), cal.base_rate), y), cal.lam),
    }
    if return_predictions:
        res["_predictions"] = te.assign(p=p, p_raw=p_raw)
        res["_calibrator"] = cal
    return res
