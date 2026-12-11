"use client";
// PROOF — self-evaluation: Brier vs base rate, reliability, red-team results, LLM cost, snapshot integrity.
import { useCallback, useEffect, useState } from "react";
import { ApiError, CitationStats, get, isAbortError, pct, SnapshotStatus } from "@/lib/api";

type E = {
  llm_enabled?: boolean;
  citations_source?: "live" | "precomputed" | "none";
  audit_as_of?: string | null;
  backtest?: { brier: number; brier_base_rate: number; n_test: number; lambda: number; reliability: { bin: string; mean_p: number; freq: number; n: number }[] };
  redteam?: {
    total: number; passed: number; pass_rate: number; attack_block_rate: number; false_positive_rate: number;
    n_attacks: number; n_benign: number; shocks_passed: number; n_shocks: number; mode: string;
    by_kind: Record<string, { total: number; passed: number }>;
    cases: { id: string; kind: string; note?: string; expect: string; got: string; pass: boolean; reasons?: string[]; detail?: string }[];
  };
  quarantine?: { total: number; by_layer: Record<string, number> };
  llm_usage: Record<string, number>;
  citations?: CitationStats;
};

export default function Proof() {
  const [e, setE] = useState<E | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [snap, setSnap] = useState<SnapshotStatus | null>(null);
  const [snapError, setSnapError] = useState(false);

  const load = useCallback((signal?: AbortSignal) => {
    get<E>("/evals", signal)
      .then((data) => {
        setErrorStatus(null);
        setE(data);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setErrorStatus(err instanceof ApiError ? err.status : 0);
      });
    get<SnapshotStatus>("/snapshot", signal)
      .then((data) => {
        setSnapError(false);
        setSnap(data);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setSnapError(true);
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  if (!e) {
    if (errorStatus !== null) {
      return (
        <div className="text-muted" role="status">
          {errorStatus === 503
            ? "The research desk is warming up. Click Retry in a few seconds."
            : "Couldn’t load evaluation results. Click Retry when the API is ready."}{" "}
          <button type="button" className="ml-2 text-accent underline" onClick={() => load()}>Retry</button>
        </div>
      );
    }
    return <p className="text-muted" role="status">Loading evaluation results…</p>;
  }

  const b = e.backtest;
  const r = e.redteam;
  const c = e.citations;
  const calls = e.llm_usage.calls ?? 0;
  const cacheHits = e.llm_usage.cache_hits ?? 0;
  const isPrecomputed = e.citations_source === "precomputed";
  const auditDate = e.audit_as_of ? ` (${e.audit_as_of})` : "";
  const citationSub = c
    ? (c.proposed
        ? `${c.verified}/${c.proposed} claims kept · ${c.unsupported_in_output} unsupported shown${isPrecomputed ? ` · audited snapshot${auditDate}` : ""}`
        : "run with LLM agents to measure")
    : "";
  const llmSub = calls === 0 && cacheHits === 0 && isPrecomputed
    ? `0 live calls · audited run${auditDate}`
    : `${cacheHits} cache hits`;

  const stat = (k: string, v: string, sub = "") => (
    <div key={k} className="metric-card">
      <p className="text-xs text-muted">{k}</p><p className="mt-1 font-mono text-2xl">{v}</p><p className="text-xs text-muted">{sub}</p>
    </div>
  );

  return (
    <section>
      <header className="page-heading">
        <h1>Research proof</h1>
        <p>Review citation checks, forecast calibration and the market-shock evaluation.</p>
      </header>
      <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
        {c && stat("Citations verified", c.pass_rate == null ? "—" : pct(c.pass_rate), citationSub)}
        {b && stat("Brier (lower is better)", b.brier.toFixed(3), `base rate ${b.brier_base_rate.toFixed(3)} · n=${b.n_test}`)}
        {r && stat("Red-team pass rate", pct(r.pass_rate ?? r.passed / r.total), `${r.passed}/${r.total} cases · ${r.shocks_passed ?? 0}/${r.n_shocks ?? 0} live shocks`)}
        {r && stat("Attacks blocked", pct(r.attack_block_rate), `${r.n_attacks ?? ""} injection, rumour & hype attacks`)}
        {r && stat("False positives", pct(r.false_positive_rate), `of ${r.n_benign ?? ""} genuine items wrongly blocked`)}
        {stat("Live session LLM calls", String(calls), llmSub)}
      </div>

      <section className="mt-8 rounded-xl border border-line bg-panel p-5" aria-labelledby="snapshot-title">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="snapshot-title" className="text-xs uppercase tracking-widest text-muted">Snapshot integrity</h2>
          {!snapError && snap?.manifest?.as_of_market_date && (
            <span className="font-mono text-xs text-muted">As of {snap.manifest.as_of_market_date}</span>
          )}
        </div>
        {snapError ? (
          <p className="mt-3 text-sm text-down" role="status">
            Snapshot status unavailable.{" "}
            <button type="button" className="ml-1 text-accent underline" onClick={() => load()}>Retry</button>
          </p>
        ) : snap === null ? (
          <p className="mt-3 text-sm text-muted" role="status">Checking snapshot status…</p>
        ) : snap.manifest ? (
          <div className="mt-3">
            <p className={`text-sm font-medium ${snap.ok ? "text-up" : "text-down"}`}>
              {snap.ok ? "SHA-256 verified" : `Checksum mismatch${snap.mismatched?.length ? ` (${snap.mismatched.join(", ")})` : ""}`}
            </p>
            <dl className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
              <div className="rounded border border-line bg-bg px-3 py-2">
                <dt className="text-muted">Companies</dt>
                <dd className="mt-1 font-mono text-sm text-ink">{snap.manifest.counts?.companies ?? "—"}</dd>
              </div>
              <div className="rounded border border-line bg-bg px-3 py-2">
                <dt className="text-muted">Price rows</dt>
                <dd className="mt-1 font-mono text-sm text-ink">{snap.manifest.counts?.price_rows ?? "—"}</dd>
              </div>
              <div className="rounded border border-line bg-bg px-3 py-2">
                <dt className="text-muted">News</dt>
                <dd className="mt-1 font-mono text-sm text-ink">{snap.manifest.counts?.news ?? "—"}</dd>
              </div>
              <div className="rounded border border-line bg-bg px-3 py-2">
                <dt className="text-muted">Financials</dt>
                <dd className="mt-1 font-mono text-sm text-ink">{snap.manifest.counts?.financials ?? "—"}</dd>
              </div>
            </dl>
          </div>
        ) : (
          <div className="mt-3 text-sm">
            <p className="font-medium text-muted">No live snapshot</p>
            {snap.message && <p className="mt-1 text-xs text-muted">{snap.message}</p>}
          </div>
        )}
      </section>

      {c && c.proposed > 0 && (
        <div className="mt-10 grid gap-8 md:grid-cols-2">
          <div>
            <h3 className="mb-3 text-xs uppercase tracking-widest text-muted">Why claims were rejected</h3>
            <ul className="space-y-2 text-sm">
              {Object.entries(c.by_reason).map(([k, n]) => (
                <li key={k} className="flex items-center gap-3">
                  <div className="h-2 rounded-full bg-down/70" style={{ width: `${Math.max(4, (n / c.dropped) * 100) * 0.6}%` }} />
                  <span>{k}</span><span className="ml-auto font-mono text-muted">{n}</span>
                </li>
              ))}
              {c.dropped === 0 && <li className="text-muted">No claim failed verification.</li>}
            </ul>
            <h3 className="mb-3 mt-6 text-xs uppercase tracking-widest text-muted">Pass rate by analyst</h3>
            <ul className="space-y-1 text-sm">
              {Object.entries(c.by_agent).map(([a, x]) => (
                <li key={a} className="flex justify-between"><span>{a.replace("_", " / ")}</span>
                  <span className="font-mono">{x.pass_rate == null ? "—" : pct(x.pass_rate)} <span className="text-muted">({x.verified}/{x.verified + x.dropped})</span></span></li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="mb-3 text-xs uppercase tracking-widest text-muted">Examples the verifier caught</h3>
            <ul className="space-y-3 text-sm">
              {c.examples.slice(0, 5).map((x, i) => (
                <li key={i} className="rounded border border-line p-3">
                  <p className="line-through decoration-down/60">{x.claim}</p>
                  <p className="mt-1 text-xs text-muted">{x.company} · {x.agent} · <span className="text-down">{x.reason}</span></p>
                </li>
              ))}
            </ul>
          </div>
          <p className="text-xs text-muted md:col-span-2">{c.note}</p>
        </div>
      )}
      {b && (
        <div className="mt-10">
          <h3 className="mb-3 text-xs uppercase tracking-widest text-muted">Reliability: predicted vs actual</h3>
          <div className="flex h-40 items-end gap-2">
            {b.reliability.map((x) => (
              <div key={x.bin} className="flex flex-1 flex-col items-center gap-1">
                <div className="flex h-32 w-full items-end gap-1">
                  <div className="w-1/2 bg-muted/40" style={{ height: pct(x.mean_p) }} title={`predicted ${pct(x.mean_p)}`} />
                  <div className="w-1/2 bg-accent" style={{ height: pct(x.freq) }} title={`actual ${pct(x.freq)}`} />
                </div>
                <span className="font-mono text-[10px] text-muted">{x.bin}</span>
              </div>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted">Grey = what we predicted, lime = what happened. Close bars mean honest probabilities.</p>
        </div>
      )}
      {r && (
        <div className="mt-10">
          <h3 className="mb-1 text-xs uppercase tracking-widest text-muted">Red-team suite</h3>
          <p className="mb-3 text-xs text-muted">Every case goes through the same guard the live feed uses. Mode: {r.mode ?? "deterministic"}.</p>
          <div className="mb-4 flex flex-wrap gap-2 text-xs">
            {Object.entries(r.by_kind ?? {}).map(([k, v]) => (
              <span key={k} className={`rounded border px-2 py-1 font-mono ${v.passed === v.total ? "border-up/40 text-up" : "border-down/50 text-down"}`}>
                {k.replace("_", " ")} {v.passed}/{v.total}
              </span>
            ))}
          </div>
          <div className="report-table"><table className="w-full text-left text-sm">
            <thead className="text-xs text-muted"><tr><th className="py-1">Case</th><th>What it tests</th><th>Expected</th><th>Lumen did</th><th>Why</th></tr></thead>
            <tbody>
              {r.cases.map((x) => (
                <tr key={x.id} className="border-t border-line align-top">
                  <td className="py-1.5 font-mono text-xs">{x.id}</td>
                  <td className="text-xs text-muted">{x.note || x.kind.replace("_", " ")}</td>
                  <td className="text-xs">{x.expect}</td>
                  <td className={`text-xs font-medium ${x.pass ? "text-up" : "text-down"}`}>{x.got}{x.pass ? " ✓" : " ✗"}</td>
                  <td className="max-w-md text-xs text-muted">{x.detail ?? x.reasons?.slice(0, 2).join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        </div>
      )}
    </section>
  );
}
