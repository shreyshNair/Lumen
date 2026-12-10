"use client";
// DESK — every company, its probability of beating the index in ~4 weeks.
import Link from "next/link";
import { useEffect, useState } from "react";
import { get, Row } from "@/lib/api";
import { ProbBar } from "@/components/ProbBar";

export default function Desk() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { get<Row[]>("/companies").then(setRows).catch((e) => setErr(String(e))); }, []);

  return (
    <section>
      <h1 className="text-5xl leading-tight" style={{ fontFamily: "var(--font-serif)" }}>
        Will it beat the market<br /><span className="text-muted">in the next four weeks?</span>
      </h1>
      <p className="mt-4 max-w-xl text-muted">
        Every number is a calibrated probability, every claim links to its source, and planted rumours are kept out.
      </p>
      {err && <p className="mt-8 text-down">API unreachable: {err}</p>}
      <div className="mt-10 divide-y divide-line border-y border-line">
        {(rows ?? []).map((r) => (
          <Link key={r.company} href={`/company/${r.company}`}
            className="grid grid-cols-[6rem_1fr_14rem_10rem] items-center gap-4 py-3 hover:bg-panel">
            <span className="font-mono">{r.company}</span>
            <span className="text-sm text-muted">{r.sector ?? "—"}</span>
            <ProbBar p={r.p} band={r.band} />
            <span className="text-right text-xs text-muted">{r.verdict} · {r.n_claims} sources</span>
          </Link>
        ))}
        {!rows && !err && <p className="py-6 text-muted">Loading desk…</p>}
      </div>
    </section>
  );
}
