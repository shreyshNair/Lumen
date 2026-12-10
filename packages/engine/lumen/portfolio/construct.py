"""Risk-managed PAPER portfolio + stress tests.

Rules (docs/BUILD_PLAN.md §10):
  universe : p >= ENTRY_P and not abstained; long-only, paper
  sizing   : weight ∝ (p − 0.5) / σ60
  caps     : ≤ MAX_POSITION per name, ≤ MAX_SECTOR per sector, ≥ MIN_CASH cash (freed weight -> cash)
  brake    : paper drawdown ≥ DD_HALVE -> halve gross; ≥ DD_FLAT -> all cash
  stress   : RBI +50 bp (company and market reaction estimated from past decisions in the dataset)
             and market −10% (60-day beta); both, combined, and the drawdown after the worst one
"""

from __future__ import annotations

from collections import defaultdict

from lumen import config
from lumen.schemas import Forecast, PortfolioReport, Position


def build(
    forecasts: list[Forecast],
    vols: dict[str, float],
    drawdown: float = 0.0,
    max_pos: float = config.MAX_POSITION,
    max_sector: float = config.MAX_SECTOR,
    min_cash: float = config.MIN_CASH,
    entry_p: float = config.ENTRY_P,
) -> PortfolioReport:
    notes: list[str] = []
    picks = [f for f in forecasts if not f.abstained and f.p_beat_index >= entry_p]
    raw = {f.company: (f.p_beat_index - 0.5) / max(vols.get(f.company, 0.3), 0.05) for f in picks}
    total = sum(raw.values())
    if not total:
        return PortfolioReport(
            positions=[],
            cash=1.0,
            gross=0.0,
            drawdown=round(drawdown, 4),
            notes=[
                f"No company cleared the {entry_p:.0%} entry bar — 100% cash. "
                "Staying out is a valid decision when the evidence is weak."
            ],
        )

    budget = 1 - min_cash
    w = {c: budget * v / total for c, v in raw.items()}
    sector_of = {f.company: f.sector or "Unknown" for f in picks}
    capped_names, capped_secs = set(), set()
    # iterate caps (position, then sector) until stable; freed weight goes to cash (conservative)
    for _ in range(10):
        changed = False
        for c, x in w.items():
            if x > max_pos + 1e-12:
                w[c], changed = max_pos, True
                capped_names.add(c)
        by_sec = defaultdict(float)
        for c, x in w.items():
            by_sec[sector_of[c]] += x
        for s, tot in by_sec.items():
            if tot > max_sector + 1e-12:
                scale = max_sector / tot
                for c in w:
                    if sector_of[c] == s:
                        w[c] *= scale
                capped_secs.add(s)
                changed = True
        if not changed:
            break
    # Drawdown brake acts on the FINAL book, after caps, so "halve" really halves gross exposure.
    brake = 1.0
    if drawdown >= config.DD_FLAT:
        brake = 0.0
        notes.append(f"Paper drawdown {drawdown:.0%} ≥ {config.DD_FLAT:.0%}: drawdown brake moved everything to cash.")
    elif drawdown >= config.DD_HALVE:
        brake = 0.5
        notes.append(f"Paper drawdown {drawdown:.0%} ≥ {config.DD_HALVE:.0%}: drawdown brake halved exposure.")
    w = {c: x * brake for c, x in w.items()}
    gross = sum(w.values())
    positions = [
        Position(
            company=f.company,
            sector=sector_of[f.company],
            weight=round(w[f.company], 4),
            p_beat_index=f.p_beat_index,
            vol=round(vols.get(f.company, 0.3), 4),
        )
        for f in sorted(picks, key=lambda f: -w[f.company])
        if w[f.company] > 0.0005
    ]
    if capped_names:
        notes.append(f"{len(capped_names)} position(s) trimmed to the {max_pos:.0%} single-name cap.")
    if capped_secs:
        notes.append(f"Sector cap ({max_sector:.0%}) applied to: {', '.join(sorted(capped_secs))}.")
    notes.append(
        f"Rules: ≤{max_pos:.0%}/name, ≤{max_sector:.0%}/sector, ≥{min_cash:.0%} cash, "
        f"brake at −{config.DD_HALVE:.0%}/−{config.DD_FLAT:.0%}. Paper trades only."
    )
    return PortfolioReport(
        positions=positions, cash=round(1 - gross, 4), gross=round(gross, 4), notes=notes, drawdown=round(drawdown, 4)
    )


def stress(
    report: PortfolioReport,
    betas: dict[str, float],
    rate_hike_impact: dict[str, float],
    market_on_hike: float | None = None,
    drawdown: float = 0.0,
    hike_bps: float = 50.0,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Portfolio return under scenarios, plus each position's contribution.

    betas            : 60-day beta vs the index per company.
    rate_hike_impact : per-company 20-day EXCESS return for a +`hike_bps` move (from past decisions
                       in the dataset); fallback −2% × beta when unknown.
    market_on_hike   : index 20-day return for the same move (fallback −1%).
    """
    mkt_hike = -0.01 if market_on_hike is None else market_on_hike
    det: dict[str, dict[str, float]] = {"market_-10%": {}, f"rbi_+{hike_bps:.0f}bp": {}, "both": {}}
    for p in report.positions:
        b = betas.get(p.company, 1.0)
        m = p.weight * b * -0.10
        h = p.weight * (b * mkt_hike + rate_hike_impact.get(p.company, -0.02 * b))
        det["market_-10%"][p.company] = round(m, 5)
        det[f"rbi_+{hike_bps:.0f}bp"][p.company] = round(h, 5)
        det["both"][p.company] = round(m + h, 5)
    out = {k: round(sum(v.values()), 4) for k, v in det.items()}
    worst = min(out.values()) if out else 0.0
    out["drawdown_now"] = round(-drawdown, 4)
    out["drawdown_after_worst"] = round(-(1 - (1 - drawdown) * (1 + worst)), 4)
    return out, det
