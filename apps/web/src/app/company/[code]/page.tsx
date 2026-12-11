"use client";
// COMPANY — thesis, debate columns or indexed evidence passages, clickable -> highlighted source passage.
import Link from "next/link";
import { use, useCallback, useEffect, useState } from "react";
import { ApiError, Claim, get, isAbortError, Passage, pct } from "@/lib/api";
import { ProbBar } from "@/components/ProbBar";

type Data = {
  forecast: {
    company: string; p_beat_index: number; band_low: number; band_high: number; thesis: string;
    risks: string[]; claims: Claim[]; abstained: boolean; p_quant: number;
    dropped_claims?: Claim[]; citation_pass_rate?: number | null;
  };
  card_en: { headline: string; what_it_means: string; disclaimer: string };
  card_hi: { headline: string; what_it_means: string; disclaimer: string };
  passages: Record<string, Passage>;
  evidence_ids?: string[];
  llm_enabled: boolean;
};

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function Highlight({ text, quote }: { text: string; quote: string }) {
  const trimmed = quote.trim();
  if (trimmed.length === 0) return <p>{text}</p>;
  const pattern = trimmed.split(/\s+/).map(escapeRegExp).join("\\s+");
  const match = new RegExp(pattern, "i").exec(text);
  if (!match) return <p>{text}</p>;
  const start = match.index;
  const end = start + match[0].length;
  return (
    <p>
      {text.slice(0, start)}
      <mark className="bg-accent/30 text-ink">{text.slice(start, end)}</mark>
      {text.slice(end)}
    </p>
  );
}

export default function Company({ params }: { params: Promise<{ code: string }> }) {
  const { code } = use(params);
  const [d, setD] = useState<Data | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [open, setOpen] = useState<{ chunkId: string; claim?: Claim } | null>(null);
  const [lang, setLang] = useState<"en" | "hi">("en");
  const [speaking, setSpeaking] = useState(false);

  const load = useCallback((signal?: AbortSignal) => {
    get<Data>(`/forecasts/${code}`, signal)
      .then((data) => {
        setErrorStatus(null);
        setD(data);
        setOpen(null);
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return;
        setErrorStatus(err instanceof ApiError ? err.status : 0);
      });
  }, [code]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  useEffect(() => {
    return () => {
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
      setSpeaking(false);
    };
  }, [code]);

  if (!d) {
    if (errorStatus === 404) {
      return (
        <section className="rounded-lg border border-line bg-panel p-6" role="status">
          <h1 className="section-title">Company {code} was not found.</h1>
          <p className="mt-2 text-sm text-muted">Check the symbol or browse covered NIFTY 50 companies on the desk.</p>
          <Link href="/desk" className="primary-link mt-4">Back to research desk <span aria-hidden="true">↗</span></Link>
        </section>
      );
    }
    if (errorStatus === 503) {
      return (
        <div className="text-muted" role="status">
          The research desk is warming up. Try again shortly.{" "}
          <button type="button" className="ml-2 text-accent underline" onClick={() => load()}>Retry</button>
        </div>
      );
    }
    if (errorStatus !== null) {
      return (
        <div className="text-muted" role="status">
          Couldn’t load forecast for {code}.{" "}
          <button type="button" className="ml-2 text-accent underline" onClick={() => load()}>Retry</button>
        </div>
      );
    }
    return <p className="text-muted" role="status">Loading…</p>;
  }

  const f = d.forecast;
  const card = lang === "en" ? d.card_en : d.card_hi;
  const cols = ["bull", "bear", "quant_macro"] as const;
  const evidencePassages = (d.evidence_ids ?? [])
    .map((id) => d.passages[id])
    .filter((passage): passage is Passage => Boolean(passage));

  const toggleLang = () => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setSpeaking(false);
    setLang((prev) => (prev === "en" ? "hi" : "en"));
  };

  const toggleSpeak = () => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(`${card.headline}. ${card.what_it_means}`);
    u.lang = lang === "en" ? "en-IN" : "hi-IN";
    u.onend = () => setSpeaking(false);
    u.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(u);
  };

  const activePassage = open ? d.passages[open.chunkId] : undefined;

  return (
    <section className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div>
        <p className="font-mono text-muted">Company {f.company}</p>
        <h1 lang={lang === "hi" ? "hi" : "en"} className="company-headline mt-2" style={{ fontFamily: "var(--font-serif)" }}>{card.headline}</h1>
        <div className="mt-4"><ProbBar p={f.p_beat_index} band={[f.band_low, f.band_high]} /></div>
        <div className="mt-4 flex gap-2 text-xs">
          <button
            type="button"
            onClick={toggleLang}
            aria-label={lang === "en" ? "Switch to Hindi" : "Switch to English"}
            className="rounded border border-line px-2 py-1"
          >
            {lang === "en" ? "हिन्दी" : "English"}
          </button>
          <button
            type="button"
            onClick={toggleSpeak}
            aria-label={speaking ? "Stop reading aloud" : "Read this summary aloud"}
            className="rounded border border-line px-2 py-1"
          >
            {speaking ? "Stop" : "Listen"}
          </button>
        </div>
        <p lang={lang === "hi" ? "hi" : "en"} className="mt-6 text-lg">{card.what_it_means}</p>
        {f.thesis && <p className="mt-4 text-muted">{f.thesis}</p>}
        <p className="mt-2 text-xs text-muted">Quant baseline {pct(f.p_quant)}{f.abstained && " · insufficient evidence, showing base rate"}</p>

        {d.llm_enabled === false ? (
          <div className="mt-8">
            <div className="rounded-lg border border-line bg-panel p-4 text-sm text-muted">
              Live multi-agent debate is off on this free-tier server (LUMEN_USE_LLM=0). Showing the calibrated quant baseline and verified source passages indexed for this company.
            </div>
            <h2 className="mb-3 mt-6 text-xs uppercase tracking-widest text-muted">Indexed source passages</h2>
            {evidencePassages.length > 0 ? (
              <ul className="space-y-3">
                {evidencePassages.map((passage) => {
                  const selected = open?.chunkId === passage.chunk_id && !open.claim;
                  return (
                    <li key={passage.chunk_id}>
                      <button
                        type="button"
                        onClick={() => setOpen({ chunkId: passage.chunk_id })}
                        aria-pressed={selected}
                        className={`w-full rounded-lg border p-4 text-left transition-colors ${
                          selected ? "border-accent bg-panel" : "border-line bg-panel/60 hover:border-accent/60"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                          <span className="font-mono uppercase">{passage.source_type} · trust {passage.trust}</span>
                          {passage.date && <span className="font-mono">{passage.date.slice(0, 10)}</span>}
                        </div>
                        <p className="mt-2 line-clamp-3 text-sm text-ink">{passage.text}</p>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-sm text-muted">No company-specific passages indexed in this snapshot.</p>
            )}
          </div>
        ) : (
          <div className="mt-10 grid gap-6 md:grid-cols-3">
            {cols.map((role) => (
              <div key={role}>
                <h3 className="mb-3 text-xs uppercase tracking-widest text-muted">{role.replace("_", " / ")}</h3>
                <ul className="space-y-2">
                  {f.claims.filter((c) => c.agent === role).map((c) => (
                    <li key={c.chunk_id + c.text}>
                      <button
                        type="button"
                        onClick={() => setOpen({ chunkId: c.chunk_id, claim: c })}
                        className="text-left text-sm underline decoration-accent/50 underline-offset-4 hover:decoration-accent"
                      >
                        {c.text}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}

        {f.citation_pass_rate != null && (
          <p className="mt-6 text-xs text-muted">
            Verifier kept {f.claims.length} of {f.claims.length + (f.dropped_claims?.length ?? 0)} claims
            ({pct(f.citation_pass_rate)}). Only kept claims reached the judge.
          </p>
        )}
        {(f.dropped_claims?.length ?? 0) > 0 && (
          <details className="mt-3">
            <summary className="cursor-pointer text-xs uppercase tracking-widest text-muted">
              Rejected by the verifier ({f.dropped_claims!.length})
            </summary>
            <ul className="mt-3 space-y-2">
              {f.dropped_claims!.map((c, i) => (
                <li key={i}>
                  <button
                    type="button"
                    onClick={() => setOpen({ chunkId: c.chunk_id, claim: c })}
                    className="text-left text-sm text-muted line-through decoration-down/60"
                  >
                    {c.text}
                  </button>
                  <span className="ml-2 text-xs text-down">{c.fail_reason}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {f.risks.length > 0 && (
          <div className="mt-10">
            <h3 className="mb-2 text-xs uppercase tracking-widest text-muted">What could go wrong</h3>
            <ul className="list-disc pl-5 text-sm">{f.risks.map((r) => <li key={r}>{r}</li>)}</ul>
          </div>
        )}
        <p className="mt-10 text-xs text-muted">{card.disclaimer}</p>
      </div>

      <aside aria-live="polite" aria-label="Source passage" className="h-fit rounded-lg border border-line bg-panel p-5 text-sm lg:sticky lg:top-24">
        {open ? (
          <>
            <p className="font-mono text-xs text-muted">{open.chunkId}</p>
            {open.claim?.verified === false && (
              <p className="mt-1 text-xs text-down">Rejected: {open.claim.fail_reason}. Shown for transparency; not used.</p>
            )}
            <p className="mt-1 text-xs text-muted">
              {activePassage?.source_type} · trust {activePassage?.trust}
              {activePassage?.date ? ` · ${activePassage.date.slice(0, 10)}` : ""}
            </p>
            <div className="mt-3 leading-relaxed">
              <Highlight text={activePassage?.text ?? open.claim?.quote ?? ""} quote={open.claim?.quote ?? ""} />
            </div>
          </>
        ) : <p className="text-muted">Click any claim or evidence passage to inspect the full source text.</p>}
      </aside>
    </section>
  );
}
