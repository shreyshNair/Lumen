import { pct } from "@/lib/api";

/** Probability with its uncertainty band on a 0–100 track; 50% marked. */
export function ProbBar({ p, band }: { p: number; band: [number, number] }) {
  const color = p >= 0.55 ? "bg-up" : p <= 0.45 ? "bg-down" : "bg-muted";
  return (
    <div className="flex items-center gap-3">
      <div role="img" aria-label={`${pct(p)} chance to beat the market, likely range ${pct(band[0])} to ${pct(band[1])}`}
        className="relative h-2 w-full min-w-12 max-w-40 rounded-full bg-line">
        <div className="absolute inset-y-0 rounded-full bg-ink/15" style={{ left: pct(band[0]), width: pct(band[1] - band[0]) }} />
        <div className="absolute inset-y-[-3px] w-px bg-muted/60" style={{ left: "50%" }} />
        <div className={`absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full ${color}`} style={{ left: pct(p) }} />
      </div>
      <span className="font-mono text-sm tabular-nums">{pct(p)}</span>
    </div>
  );
}
