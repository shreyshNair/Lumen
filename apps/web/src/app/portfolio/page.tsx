"use client";
// PORTFOLIO — paper positions, caps, stress tests.
import { useEffect, useState } from "react";
import { get, pct } from "@/lib/api";

type P = { positions: { company: string; sector: string; weight: number; p_beat_index: number; vol: number }[];
           cash: number; gross: number; stress: Record<string, number>; notes: string[]; disclaimer: string };

export default function Portfolio() {
  const [p, setP] = useState<P | null>(null);
  useEffect(() => { get<P>("/portfolio").then(setP); }, []);
  if (!p) return <p className="text-muted">Loading…</p>;
  return (
    <section>
      <h1 className="text-4xl" style={{ fontFamily: "var(--font-serif)" }}>Paper portfolio</h1>
      <p className="mt-2 text-sm text-muted">{p.notes.join(" ")}</p>
      <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
        {[["Invested", pct(p.gross)], ["Cash", pct(p.cash)], ...Object.entries(p.stress).map(([k, v]) => [k, pct(v)])].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-line bg-panel p-4">
            <p className="text-xs text-muted">{k}</p><p className="mt-1 font-mono text-2xl">{v}</p>
          </div>
        ))}
      </div>
      <table className="mt-8 w-full text-left text-sm">
        <thead className="text-xs text-muted"><tr><th>Company</th><th>Sector</th><th>Weight</th><th>P(beat)</th><th>Volatility</th></tr></thead>
        <tbody>{p.positions.map((x) => (
          <tr key={x.company} className="border-t border-line">
            <td className="py-2 font-mono">{x.company}</td><td>{x.sector}</td><td>{pct(x.weight)}</td><td>{pct(x.p_beat_index)}</td><td>{pct(x.vol)}</td>
          </tr>))}</tbody>
      </table>
      <p className="mt-8 text-xs text-muted">{p.disclaimer}</p>
    </section>
  );
}
