"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { get, pct } from "@/lib/api";

type PortfolioReport = {
  positions: { company: string; sector: string; weight: number; p_beat_index: number; vol: number }[];
  cash: number;
  gross: number;
  stress: Record<string, number>;
  notes: string[];
};

const stressLabels: Record<string, string> = {
  "market_-10%": "Market falls 10%",
  both: "Market fall and rate hike",
  drawdown_now: "Current drawdown",
  drawdown_after_worst: "Drawdown after worst shock",
};

const stressPercent = new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero" });

function stressLabel(key: string) {
  const rate = /^rbi_\+(\d+)bp$/.exec(key);
  return rate ? `RBI raises rates by ${rate[1]} bp` : stressLabels[key] ?? key.replaceAll("_", " ");
}

export default function Portfolio() {
  const [report, setReport] = useState<PortfolioReport | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => { get<PortfolioReport>("/portfolio").then(setReport).catch(() => setFailed(true)); }, []);
  if (!report) return <p className="text-muted" role="status">{failed ? "Couldn’t load portfolio. Refresh when the API is ready." : "Loading portfolio…"}</p>;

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
    </section>
  );
}
