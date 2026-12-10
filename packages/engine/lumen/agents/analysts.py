"""Bull / Bear / Quant-Macro analysts: retrieve evidence -> atomic claims JSON.

Analysts only *draft* claims. Nothing they say reaches the forecast until the verifier
(lumen.citations.verifier) has checked every quote against its passage.
"""

from __future__ import annotations

import json

from lumen import config
from lumen.agents import prompts
from lumen.guard.injection import sanitize
from lumen.llm.client import complete_json
from lumen.retrieval.bm25 import EvidenceStore
from lumen.schemas import Chunk, Claim, Stance

ROLES = ("bull", "bear", "quant_macro")
QUERIES = {
    "bull": "revenue growth profit margin order book guidance expansion record demand",
    "bear": "decline loss risk debt slowdown pressure weak guidance litigation impairment",
    "quant_macro": "repo rate RBI inflation interest rates monetary policy borrowing cost demand outlook",
}
STANCE = {"bull": Stance.BULL, "bear": Stance.BEAR, "quant_macro": Stance.NEUTRAL}
MAX_CLAIMS = 6
MAX_CHUNK_CHARS = 1200


def _attr(s: str) -> str:
    return s.replace('"', "'").replace("<", "‹").replace(">", "›")


def format_evidence(chunks: list[Chunk]) -> str:
    """Spotlighting: every chunk is fenced as untrusted data with its ID and trust tier.

    Invisible characters are stripped and any attempt to close the fence from inside
    the text (`</data>`) is neutralised, so data can never "escape" into instructions.
    """
    out = []
    for c in chunks:
        body = sanitize(c.text)[:MAX_CHUNK_CHARS]
        body = body.replace("<data", "‹data").replace("</data", "‹/data")
        out.append(
            f'<data id="{_attr(c.chunk_id)}" doc="{_attr(c.doc_id)}" source="{c.source_type.value}" '
            f'trust="{c.trust.value}" date="{c.date.date() if c.date else ""}">\n{body}\n</data>'
        )
    return "\n".join(out)


def retrieve(role: str, company: str, store: EvidenceStore, k: int = 8) -> list[Chunk]:
    return [c for c, _ in store.search(f"{company} {QUERIES[role]}", k=k, company=company)]


def run_analyst(role: str, company: str, store: EvidenceStore, quant: dict, k: int = 8) -> tuple[list[Claim], str]:
    """Returns (draft claims, summary). Never raises."""
    chunks = retrieve(role, company, store, k)
    if not chunks:
        return [], "No evidence found."
    prompt = prompts.ANALYST.format(
        role=role,
        role_brief=prompts.ROLES[role],
        company=company,
        quant=json.dumps(quant, default=str),
        evidence=format_evidence(chunks),
    )
    try:
        out = complete_json(config.MODEL_CHEAP, prompt, system=prompts.SYSTEM_GUARD)
    except Exception:  # noqa: BLE001 — LLM down / bad JSON: the debate degrades, the demo survives
        return [], "Analyst unavailable."
    if not isinstance(out, dict):
        return [], "Analyst returned malformed output."
    claims = []
    for c in (out.get("claims") or [])[:MAX_CLAIMS]:
        if not isinstance(c, dict):
            continue
        claims.append(
            Claim(
                text=str(c.get("text", ""))[:400],
                doc_id=str(c.get("doc_id", "")),
                chunk_id=str(c.get("chunk_id", "")),
                quote=str(c.get("quote", ""))[:600],
                stance=STANCE[role],
                agent=role,
            )
        )
    return claims, str(out.get("summary", ""))[:600]
