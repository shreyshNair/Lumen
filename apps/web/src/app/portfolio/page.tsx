"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ApiError, get, isAbortError, pct, TrackSummary } from "@/lib/api";

type PortfolioReport = {
  positions: { company: string; sector: string; weight: number; p_beat_index: number; vol: number }[];
  cash: number;
  gross: number;
  stress: Record<string, number>;
  notes: string[];
  track?: TrackSummary;
};

const stressLabels: Record<string, string> = {
  "market_-10%": "Market falls 10%",
  both: "Market fall and rate hike",
  drawdown_now: "Current drawdown",
  drawdown_after_worst: "Drawdown after worst shock",
};

const stressPercent = new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero" });
const drawdownPercent = new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: 2 });

function stressLabel(key: string) {
  const rate = /^rbi_\+(\d+)bp$/.exec(key);
  return rate ? `RBI raises rates by ${rate[1]} bp` : stressLabels[key] ?? key.replaceAll("_", " ");
}

export default function Portfolio() {
  const [report, setReport] = useState<PortfolioReport | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);

  const load = useCallback((signal?: AbortSignal) => {
    get<PortfolioReport>("/portfolio", signal)
      .then((data) => {
        setErrorStatus(null);
        setReport(data);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setErrorStatus(err instanceof ApiError ? err.status : 0);
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  if (!report) {
    if (errorStatus !== null) {
      return (
        <div className="text-muted" role="status">
          {errorStatus === 503
            ? "The research desk is warming up. Click Retry in a few seconds."
            : "Couldn’t load portfolio. Click Retry when the API is ready."}{" "}
          <button type="button" className="ml-2 text-accent underline" onClick={() => load()}>Retry</button>
        </div>
      );
    }
    return <p className="text-muted" role="status">Loading portfolio…</p>;
  }

  const track = report.track;
  const points = track?.points ?? [];
  const hasTrack = points.length >= 2;
  const W = 640;
  const H = 220;
  const padX = 16;
  const padY = 16;
  const values = points.flatMap((pt) => [pt.equity, pt.index]);
  const minVal = hasTrack ? Math.min(...values) : 1;
  const maxVal = hasTrack ? Math.max(...values) : 1;
  const span = maxVal - minVal || 1;
  const toX = (i: number) => padX + (i / Math.max(1, points.length - 1)) * (W - padX * 2);
  const toY = (v: number) => padY + (1 - (v - minVal) / span) * (H - padY * 2);
  const equityPoints = points.map((pt, i) => `${toX(i).toFixed(1)},${toY(pt.equity).toFixed(1)}`).join(" ");
  const indexPoints = points.map((pt, i) => `${toX(i).toFixed(1)},${toY(pt.index).toFixed(1)}`).join(" ");
  const showBaseline = minVal <= 1 && maxVal >= 1;

  return (
    <section>
      <header className="page-heading"><h1>Paper portfolio</h1></header>
      <div className="portfolio-overview">
        <div>
          <p className="eyebrow">CURRENT ALLOCATION</p>
          <p className="portfolio-cash">{pct(report.cash)} <span>in cash</span></p>
          <ul className="mt-4 max-w-2xl space-y-2 text-sm text-muted">
            {report.notes.map(note => <li key={note}>{note}</li>)}
          </ul>
        </div>
        <dl>
          <div><dt>Invested</dt><dd>{pct(report.gross)}</dd></div>
          <div><dt>Open positions</dt><dd>{report.positions.length}</dd></div>
        </dl>
      </div>
      <div className="portfolio-details">
        <section>
          <h2 className="section-title">Stress tests</h2>
          <dl className="stress-list">
            {Object.entries(report.stress).map(([key, value]) => (
              <div key={key}><dt>{stressLabel(key)}</dt><dd>{stressPercent.format(value)}</dd></div>
            ))}
          </dl>
        </section>
        <section>
          <h2 className="section-title">Positions</h2>
          {report.positions.length ? (
            <div className="report-table mt-4">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted"><tr><th>Company</th><th>Sector</th><th>Weight</th><th>P(beat)</th><th>Volatility</th></tr></thead>
                <tbody>{report.positions.map(position => (
                  <tr key={position.company} className="border-t border-line">
                    <td className="font-mono">{position.company}</td><td>{position.sector}</td><td>{pct(position.weight)}</td><td>{pct(position.p_beat_index)}</td><td>{pct(position.vol)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : (
            <div className="report-table mt-4 p-5">
              <p className="text-muted">There are no open paper positions in this snapshot.</p>
              <Link href="/desk" className="mt-3 inline-block text-accent">View company forecasts <span aria-hidden="true">↗</span></Link>
            </div>
          )}
        </section>
      </div>

      <section className="track-panel" aria-labelledby="track-title">
        <h2 id="track-title" className="section-title">Walk-forward paper track</h2>
        {track?.note && <p className="mt-2 max-w-3xl text-sm text-muted">{track.note}</p>}

        <dl className="track-kpis">
          <div>
            <dt>Portfolio return</dt>
            <dd>{track?.total_return != null ? stressPercent.format(track.total_return) : "—"}</dd>
          </div>
          <div>
            <dt>NIFTY 50 return</dt>
            <dd>{track?.index_return != null ? stressPercent.format(track.index_return) : "—"}</dd>
          </div>
          <div>
            <dt>Max drawdown</dt>
            <dd>{track?.max_drawdown != null ? drawdownPercent.format(track.max_drawdown) : "—"}</dd>
          </div>
          <div>
            <dt>Rebalance periods</dt>
            <dd>{track?.periods != null ? String(track.periods) : "—"}</dd>
          </div>
        </dl>

        {hasTrack ? (
          <>
            <div className="track-chart">
              <svg
                viewBox={`0 0 ${W} ${H}`}
                className="h-auto w-full"
                role="img"
                aria-label={`Walk-forward paper equity curve compared to NIFTY 50 over ${points.length} checkpoints`}
              >
                {showBaseline && (
                  <line
                    x1={padX}
                    y1={toY(1)}
                    x2={W - padX}
                    y2={toY(1)}
                    stroke="var(--line)"
                    strokeWidth="1"
                    strokeDasharray="3 3"
                  />
                )}
                <polyline
                  fill="none"
                  stroke="var(--muted)"
                  strokeWidth="2"
                  strokeDasharray="6 4"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={indexPoints}
                />
                <polyline
                  fill="none"
                  stroke="var(--accent)"
                  strokeWidth="2.5"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={equityPoints}
                />
              </svg>
              <div className="track-legend">
                <span className="track-legend-item">
                  <span className="track-swatch" aria-hidden="true" /> Portfolio
                </span>
                <span className="track-legend-item">
                  <span className="track-swatch track-swatch-index" aria-hidden="true" /> NIFTY 50
                </span>
                {points[0]?.date && points[points.length - 1]?.date && (
                  <span className="ml-auto font-mono text-xs text-muted">
                    {points[0].date} → {points[points.length - 1].date}
                  </span>
                )}
              </div>
            </div>
            <details className="mt-4">
              <summary className="cursor-pointer text-xs uppercase tracking-widest text-muted">
                Walk-forward period data ({points.length})
              </summary>
              <div className="report-table mt-3">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-muted">
                    <tr><th>Date</th><th>Equity</th><th>Index</th><th>Gross</th><th>Drawdown</th></tr>
                  </thead>
                  <tbody>
                    {points.map((pt, i) => (
                      <tr key={`${pt.date ?? "point"}-${i}`} className="border-t border-line font-mono text-xs">
                        <td>{pt.date ?? "—"}</td>
                        <td>{pt.equity.toFixed(4)}</td>
                        <td>{pt.index.toFixed(4)}</td>
                        <td>{pct(pt.gross)}</td>
                        <td>{drawdownPercent.format(pt.drawdown)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </>
        ) : (
          <p className="mt-4 text-sm text-muted">{track?.note ?? "Not enough history for a paper track record."}</p>
        )}
      </section>
    </section>
  );
}
