"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ApiError, get, isAbortError, Row } from "@/lib/api";
import { ProbBar } from "@/components/ProbBar";

export default function Desk() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [err, setErr] = useState("");
  const [query, setQuery] = useState("");
  const load = useCallback((signal?: AbortSignal) => {
    get<Row[]>("/companies", signal)
      .then((d) => { setErr(""); setRows(d); })
      .catch((error: unknown) => {
        if (isAbortError(error)) return;
        const status = error instanceof ApiError ? error.status : 0;
        setErr(
          status === 503
            ? "The research desk is warming up. Click Retry in a few seconds."
            : "Couldn’t load forecasts. The research desk may still be starting.",
        );
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const search = query.trim().toLowerCase();
  const visible = rows?.filter((row) => [row.company, row.sector].some((value) => value?.toLowerCase().includes(search)));

  return (
    <section>
      <div className="desk-hero">
        <div>
          <p className="eyebrow">INDIAN EQUITIES / NIFTY 50</p>
          <h1>Market research desk</h1>
          <p className="hero-summary">Explore which companies could beat the NIFTY 50 over the next four weeks, and inspect the evidence behind each forecast.</p>
          <Link href="/shield" className="primary-link">Test a market shock <span aria-hidden="true">↗</span></Link>
        </div>
        <dl className="hero-stats">
          <div><dt>Companies covered</dt><dd>{rows?.length ?? "—"}</dd></div>
          <div><dt>Trading-day horizon</dt><dd>20</dd></div>
        </dl>
      </div>

      <div className="forecast-panel">
        <div className="forecast-toolbar">
          <h2>Company forecasts</h2>
          <input type="search" aria-label="Search companies or sectors" placeholder="Search symbol or sector" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        <div className="forecast-labels" aria-hidden="true"><span>Symbol</span><span>Sector</span><span>Chance of beating index</span><span>Verdict</span><span /></div>
        {visible?.map((row) => (
          <Link key={row.company} href={`/company/${row.company}`} className="forecast-row">
            <strong className="font-mono">{row.company}</strong>
            <span className="forecast-sector">{row.sector ?? "—"}</span>
            <ProbBar p={row.p} band={row.band} />
            <span className="forecast-verdict">{row.verdict} · {row.n_claims} {row.n_claims === 1 ? "claim" : "claims"}</span>
            <span className="forecast-arrow" aria-hidden="true">↗</span>
          </Link>
        ))}
        {!rows && !err && <p className="forecast-message" role="status">Loading forecasts…</p>}
        {visible?.length === 0 && <p className="forecast-message">No forecasts match your search.</p>}
        {err && <div className="forecast-message" role="status">{err} <button type="button" className="ml-2 text-accent underline" onClick={() => load()}>Retry</button></div>}
      </div>
    </section>
  );
}
