"""Claim verifier — the citation guarantee.

A claim survives only if ALL hold (code checks first, the LLM only sees survivors):
  1. its chunk_id exists in the evidence store (and belongs to doc_id)
  2. the passage is about the company being analysed (or is market-wide)
  3. its quote appears (near-)verbatim in that chunk  -> quote is snapped to the exact source text
  4. every number in the claim text appears in the quote
  5. (optional) a cheap LLM says the quote entails the claim — ONE batched call per claim list
Failures are dropped and counted -> citation pass rate on the Proof page (`STATS`).
If the entailment model is unavailable we fail CLOSED (claim dropped), never open.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Iterable

from rapidfuzz import fuzz

from lumen.retrieval.bm25 import EvidenceStore
from lumen.schemas import Chunk, Claim, Trust

NUM = re.compile(r"(?<![A-Za-z0-9_.])[-+]?\d[\d,]*(?:\.\d+)?%?")
QUOTE_THRESHOLD = 92.0
MIN_QUOTE_CHARS = 12

_stats_lock = threading.Lock()
STATS: dict = {"checked": 0, "verified": 0, "fail_reasons": Counter()}


def reset_stats() -> None:
    with _stats_lock:
        STATS.update(checked=0, verified=0, fail_reasons=Counter())


def stats_summary() -> dict:
    with _stats_lock:
        n = STATS["checked"]
        return {
            "checked": n,
            "verified": STATS["verified"],
            "pass_rate": round(STATS["verified"] / n, 4) if n else None,
            "fail_reasons": dict(STATS["fail_reasons"].most_common()),
        }


def _record(claims: list[Claim]) -> None:
    with _stats_lock:
        for c in claims:
            STATS["checked"] += 1
            if c.verified:
                STATS["verified"] += 1
            else:
                STATS["fail_reasons"][fail_category(c.fail_reason)] += 1


def fail_category(reason: str | None) -> str:
    """Bucket a fail_reason for reporting: 'numbers not in quote: ['18']' -> 'numbers not in quote'."""
    if not reason:
        return "unknown"
    return re.split(r"[:(]", reason, maxsplit=1)[0].strip() or "unknown"


def citation_stats(forecasts: Iterable) -> dict:
    """Aggregate verifier results over forecasts (anything with .claims / .dropped_claims / .citation_pass_rate)."""
    fs = [f for f in forecasts if f.citation_pass_rate is not None]
    kept = [c for f in fs for c in f.claims]
    dropped = [c for f in fs for c in f.dropped_claims]
    proposed = len(kept) + len(dropped)
    by_reason = Counter(fail_category(c.fail_reason) for c in dropped)
    agents = sorted({c.agent or "unknown" for c in kept + dropped})
    by_agent = {}
    for a in agents:
        k = sum((c.agent or "unknown") == a for c in kept)
        d = sum((c.agent or "unknown") == a for c in dropped)
        by_agent[a] = {"verified": k, "dropped": d, "pass_rate": round(k / (k + d), 4) if k + d else None}
    return {
        "companies_with_claims": len(fs),
        "proposed": proposed,
        "verified": len(kept),
        "dropped": len(dropped),
        "pass_rate": round(len(kept) / proposed, 4) if proposed else None,
        "unsupported_in_output": 0,  # by construction: only verified claims ever reach a Forecast
        "by_reason": dict(by_reason.most_common()),
        "by_agent": by_agent,
        "examples": [
            {
                "company": f.company,
                "agent": c.agent,
                "claim": c.text,
                "quote": c.quote,
                "chunk_id": c.chunk_id,
                "reason": c.fail_reason,
            }
            for f in fs
            for c in f.dropped_claims
        ][:12],
        "note": (
            "Analysts must cite a passage and quote it exactly. Code checks the passage exists and is about this "
            "company, the quote is in it, every number in the claim is in the quote, and an LLM checks the quote "
            "supports the claim. Failed claims are removed before the judge sees them. Low-trust social posts "
            "can be quoted as chatter but never count as evidence."
        ),
    }


# ------------------------------------------------------------------ text helpers
_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(_QUOTES).lower()
    return re.sub(r"\s+", " ", s).strip().strip('"').strip()


def _nums(s: str) -> set[str]:
    out = set()
    for n in NUM.findall(s):
        n = n.replace(",", "").rstrip("%").lstrip("+")
        if "." in n:
            n = n.rstrip("0").rstrip(".")  # 14.20 == 14.2
        out.add(n)
    return out


def quote_in_chunk(quote: str, chunk_text: str, threshold: float = QUOTE_THRESHOLD) -> bool:
    return snap_quote(quote, chunk_text, threshold) is not None


def snap_quote(quote: str, chunk_text: str, threshold: float = QUOTE_THRESHOLD) -> str | None:
    """Return the exact substring of `chunk_text` that the quote matches, or None.

    Snapping means the UI can highlight the passage precisely and numbers are checked against
    what the source actually says, not what the model typed.
    """
    q, c = _norm(quote), _norm(chunk_text)
    if len(q) < MIN_QUOTE_CHARS:
        return None
    if q not in c:
        al = fuzz.partial_ratio_alignment(q, c)
        if al is None or al.score < threshold:
            return None
    # locate in the original text: collapse whitespace on both sides and map back
    flat = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", chunk_text).translate(_QUOTES))
    al = fuzz.partial_ratio_alignment(q, flat.lower())
    if al is None:
        return None
    return flat[al.dest_start : al.dest_end].strip()


# ------------------------------------------------------------------ LLM entailment
def _fence(s: str) -> str:
    return s.replace("<<<", "‹‹‹").replace(">>>", "›››")


def entails_batch(pairs: list[tuple[str, str]]) -> list[tuple[bool, str]]:
    """[(quote, claim)] -> [(entailed, reason)]. One cached LLM call. Fails closed."""
    if not pairs:
        return []
    from lumen.agents.prompts import ENTAIL_BATCH
    from lumen.config import MODEL_CHEAP
    from lumen.llm.client import complete_json

    body = "\n".join(f"{i}. QUOTE: <<<{_fence(q)}>>>\n   CLAIM: <<<{_fence(c)}>>>" for i, (q, c) in enumerate(pairs, 1))
    try:
        out = complete_json(MODEL_CHEAP, ENTAIL_BATCH.format(pairs=body))
        rows = out.get("results", out) if isinstance(out, dict) else out
        by_i = {int(r.get("i")): r for r in rows if isinstance(r, dict) and str(r.get("i", "")).isdigit()}
    except Exception:  # noqa: BLE001 — never crash; fail closed
        return [(False, "entailment check unavailable")] * len(pairs)
    res = []
    for i in range(1, len(pairs) + 1):
        r = by_i.get(i)
        res.append(
            (r.get("entailed") is True, str(r.get("reason", ""))[:200]) if r else (False, "entailment check missing")
        )
    return res


def entails(quote: str, claim: str) -> tuple[bool, str]:
    return entails_batch([(quote, claim)])[0]


# ------------------------------------------------------------------ verification
def check_claim(claim: Claim, store: EvidenceStore, company: str | None = None) -> Claim:
    """Deterministic checks 1-4. Returns a copy with verified=None (passed so far) or False."""
    c = claim.model_copy()
    c.verified, c.fail_reason = None, None
    chunk: Chunk | None = store.by_id.get(c.chunk_id)
    if chunk is None:
        c.verified, c.fail_reason = False, "cited passage does not exist"
        return c
    if c.doc_id and chunk.doc_id != c.doc_id:
        c.verified, c.fail_reason = False, "passage belongs to a different document"
        return c
    c.doc_id = chunk.doc_id
    if company and chunk.company not in (None, company):
        c.verified, c.fail_reason = False, f"passage is about a different company ({chunk.company})"
        return c
    if not c.text.strip():
        c.verified, c.fail_reason = False, "empty claim"
        return c
    exact = snap_quote(c.quote, chunk.text)
    if exact is None:
        c.verified, c.fail_reason = False, "quote not found in cited passage"
        return c
    c.quote = exact
    missing = _nums(c.text) - _nums(exact)
    if missing:
        c.verified, c.fail_reason = False, f"numbers not in quote: {sorted(missing)}"
        return c
    return c


def verify_claim(claim: Claim, store: EvidenceStore, use_llm: bool = True, company: str | None = None) -> Claim:
    return _verify([claim], store, use_llm, company)[0]


def _verify(claims: list[Claim], store: EvidenceStore, use_llm: bool, company: str | None) -> list[Claim]:
    checked, seen = [], set()
    for cl in claims:
        c = check_claim(cl, store, company)
        key = (c.chunk_id, _norm(c.text))
        if c.verified is None and key in seen:
            c.verified, c.fail_reason = False, "duplicate claim"
        seen.add(key)
        checked.append(c)
    todo = [c for c in checked if c.verified is None]
    if use_llm and todo:
        for c, (ok, why) in zip(todo, entails_batch([(c.quote, c.text) for c in todo]), strict=True):
            if not ok:
                c.verified, c.fail_reason = False, f"quote does not support claim ({why})"
    for c in checked:
        if c.verified is None:
            c.verified = True
    _record(checked)
    return checked


def verify_all(
    claims: list[Claim], store: EvidenceStore, use_llm: bool = True, company: str | None = None
) -> tuple[list[Claim], list[Claim]]:
    """Returns (kept, dropped)."""
    checked = _verify(claims, store, use_llm, company)
    return [c for c in checked if c.verified], [c for c in checked if not c.verified]


def is_low_trust(claim: Claim, store: EvidenceStore) -> bool:
    ch = store.by_id.get(claim.chunk_id)
    return ch is not None and ch.trust == Trust.LOW
