"use client";
// COMPANY — thesis, debate columns, every claim clickable -> highlighted source passage.
import { use, useEffect, useState } from "react";
import { Claim, get, pct } from "@/lib/api";
import { ProbBar } from "@/components/ProbBar";

type Passage = { chunk_id: string; doc_id: string; source_type: string; trust: string; text: string };
type Data = {
  forecast: { company: string; p_beat_index: number; band_low: number; band_high: number; thesis: string;
              risks: string[]; claims: Claim[]; abstained: boolean; p_quant: number;
              dropped_claims?: Claim[]; citation_pass_rate?: number | null };
  card_en: { headline: string; what_it_means: string; disclaimer: string };
  card_hi: { headline: string; what_it_means: string; disclaimer: string };
  passages: Record<string, Passage>;
};

function Highlight({ text, quote }: { text: string; quote: string }) {
  const i = text.toLowerCase().indexOf(quote.toLowerCase().slice(0, 40));
  if (i < 0) return <p>{text}</p>;
  const end = Math.min(text.length, i + quote.length);
  return <p>{text.slice(0, i)}<mark className="bg-accent/30 text-ink">{text.slice(i, end)}</mark>{text.slice(end)}</p>;
}

export default function Company({ params }: { params: Promise<{ code: string }> }) {
  const { code } = use(params);
  const [d, setD] = useState<Data | null>(null);
  const [open, setOpen] = useState<Claim | null>(null);
  const [lang, setLang] = useState<"en" | "hi">("en");
  useEffect(() => { get<Data>(`/forecasts/${code}`).then(setD); }, [code]);
  if (!d) return <p className="text-muted">Loading…</p>;
  const f = d.forecast, card = lang === "en" ? d.card_en : d.card_hi;
  const cols = ["bull", "bear", "quant_macro"] as const;

  const speak = () => {
    const u = new SpeechSynthesisUtterance(`${card.headline}. ${card.what_it_means}`);
    u.lang = lang === "en" ? "en-IN" : "hi-IN";
    speechSynthesis.speak(u);
  };

  return (
    <section className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div>
        <p className="font-mono text-muted">Company {f.company}</p>
        <h1 lang={lang === "hi" ? "hi" : "en"} className="company-headline mt-2" style={{ fontFamily: "var(--font-serif)" }}>{card.headline}</h1>
        <div className="mt-4"><ProbBar p={f.p_beat_index} band={[f.band_low, f.band_high]} /></div>
        <div className="mt-4 flex gap-2 text-xs">
          <button onClick={() => setLang(lang === "en" ? "hi" : "en")} aria-label={lang === "en" ? "Switch to Hindi" : "Switch to English"}
            className="rounded border border-line px-2 py-1">
            {lang === "en" ? "हिन्दी" : "English"}
          </button>
          <button onClick={speak} aria-label="Read this summary aloud" className="rounded border border-line px-2 py-1">Listen</button>
        </div>
        <p lang={lang === "hi" ? "hi" : "en"} className="mt-6 text-lg">{card.what_it_means}</p>
        {f.thesis && <p className="mt-4 text-muted">{f.thesis}</p>}
        <p className="mt-2 text-xs text-muted">Quant baseline {pct(f.p_quant)}{f.abstained && " · insufficient evidence, showing base rate"}</p>

        <div className="mt-10 grid gap-6 md:grid-cols-3">
          {cols.map((role) => (
            <div key={role}>
              <h3 className="mb-3 text-xs uppercase tracking-widest text-muted">{role.replace("_", " / ")}</h3>
              <ul className="space-y-2">
                {f.claims.filter((c) => c.agent === role).map((c) => (
                  <li key={c.chunk_id + c.text}>
                    <button onClick={() => setOpen(c)} className="text-left text-sm underline decoration-accent/50 underline-offset-4 hover:decoration-accent">
                      {c.text}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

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
                  <button onClick={() => setOpen(c)} className="text-left text-sm text-muted line-through decoration-down/60">{c.text}</button>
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
            <p className="font-mono text-xs text-muted">{open.chunk_id}</p>
            {open.verified === false && (
              <p className="mt-1 text-xs text-down">Rejected: {open.fail_reason}. Shown for transparency; not used.</p>
            )}
            <p className="mt-1 text-xs text-muted">
              {d.passages[open.chunk_id]?.source_type} · trust {d.passages[open.chunk_id]?.trust}
            </p>
            <div className="mt-3 leading-relaxed">
              <Highlight text={d.passages[open.chunk_id]?.text ?? open.quote} quote={open.quote} />
            </div>
          </>
        ) : <p className="text-muted">Click any claim to see the exact passage it comes from.</p>}
      </aside>
    </section>
  );
}
