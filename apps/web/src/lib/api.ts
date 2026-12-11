// Typed client for the Lumen API.
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export function isAbortError(err: unknown): boolean {
  return err instanceof Error && err.name === "AbortError";
}

async function parseJson<T>(r: Response, path: string): Promise<T> {
  if (!r.ok) {
    const detail = await r.json().then((j) => (typeof j.detail === "string" ? j.detail : "")).catch(() => "");
    throw new ApiError(r.status, detail || `${path}: ${r.status}`);
  }
  return r.json();
}

export async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(`${API}${path}`, { cache: "no-store", signal });
  return parseJson<T>(r, path);
}

export async function post<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
  return parseJson<T>(r, path);
}

export type Row = {
  company: string; sector: string | null; p: number; band: [number, number];
  abstained: boolean; n_claims: number; n_dropped: number; citation_pass_rate: number | null; verdict: string;
};
export type Claim = {
  text: string; doc_id: string; chunk_id: string; quote: string; stance: string; agent: string;
  verified?: boolean | null; fail_reason?: string | null;
};
export type CitationStats = {
  companies_with_claims: number; proposed: number; verified: number; dropped: number; pass_rate: number | null;
  unsupported_in_output: number; by_reason: Record<string, number>;
  by_agent: Record<string, { verified: number; dropped: number; pass_rate: number | null }>;
  examples: { company: string; agent: string; claim: string; quote: string; chunk_id: string; reason: string }[];
  note: string;
};
export type Verdict = { item_id: string; allowed: boolean; injection: boolean; injection_spans: string[]; rumour_score: number; reasons: string[] };
export type QuarantineRecord = {
  item: { item_id: string; source_type: string; author: string | null; company: string | null; title: string; text: string };
  verdict: Verdict; stage: "live_feed" | "dataset_screen" | "document_screen"; layer: "injection" | "rumour";
  flagged_at: string; highlights: [number, number][]; summary: string;
};
export type FeedResult = { verdict: Verdict; rerun_companies: string[]; diffs: { company: string; before: number; after: number; why: string }[]; message: string };
export type Passage = { chunk_id: string; doc_id: string; source_type: string; trust: string; text: string; company?: string | null; date?: string | null };
export type TrackPoint = { date: string | null; equity: number; index: number; gross: number; drawdown: number };
export type TrackSummary = { points: TrackPoint[]; periods?: number; total_return?: number; index_return?: number; max_drawdown?: number; invested_periods?: number; hit_rate_vs_index?: number | null; note?: string };
export type SnapshotStatus = {
  ok: boolean;
  message?: string;
  mismatched?: string[];
  manifest?: {
    fetched_at?: string;
    as_of_market_date?: string;
    counts?: {
      companies?: number; price_rows?: number; news?: number; financials?: number;
      earnings_rows?: number; rbi_rss?: number; rbi_history?: number;
    };
  };
};

export const pct = (p: number) => `${Math.round(p * 100)}%`;
