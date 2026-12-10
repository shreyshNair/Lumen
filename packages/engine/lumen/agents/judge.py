"""Judge: verified claims -> stance + thesis + "what could go wrong".

The judge never outputs a probability. Its stance is clamped and its evidence strength is
capped by code from the number of *solid* (medium/high-trust, verified) claims, so a
confident-sounding model cannot move the forecast on thin evidence.
"""

from __future__ import annotations

import json
import math
import re

from lumen import config
from lumen.agents import prompts
from lumen.llm.client import complete_json
from lumen.schemas import Claim

ABSTAIN_THESIS = "There isn't enough verified evidence to lean either way, so Lumen shows the long-run base rate."
GENERIC_RISKS = [
    "Over four weeks, share prices are driven mostly by noise and market-wide moves.",
    "A surprise RBI rate decision or inflation print could move the whole market.",
    "New company news (results, management changes) could change the picture quickly.",
]
SOLID_FOR_FULL_STRENGTH = 6  # verified medium/high-trust claims needed for evidence_strength = 1

# Guardrail 08: no buy/sell language reaches a first-time investor. Sentences that give advice are
# dropped whole (rewriting words inside them produces nonsense); "sell-off" and "buyback" are fine.
ADVICE = re.compile(
    r"\b(buy|accumulate)\b|\bsell\b(?!-off)|\bhold (the|this|your|on to)\b|"
    r"\b(you|investors) should (invest|own|exit)\b|"
    r"\bbook (your )?profits?\b|\bguarantee[ds]?\b|\btarget price\b",
    re.I,
)


def scrub_advice(text: str) -> str:
    sents = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(s for s in sents if s and not ADVICE.search(s)).strip()


def _f(x, lo: float, hi: float, default: float = 0.0) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    if math.isnan(v) or math.isinf(v):
        return default
    return max(lo, min(hi, v))


def fmt_claims(cs: list[Claim]) -> str:
    return json.dumps([{"claim": c.text, "source": c.chunk_id} for c in cs], ensure_ascii=False)


def sanitize_judge(raw: dict | None, n_solid: int, bear_claims: list[Claim]) -> dict:
    """Clamp, cap and fill the judge's output so downstream code can trust its shape."""
    raw = raw if isinstance(raw, dict) else {}
    stance = _f(raw.get("stance"), -1.0, 1.0)
    cap = min(1.0, n_solid / SOLID_FOR_FULL_STRENGTH)
    strength = min(_f(raw.get("evidence_strength"), 0.0, 1.0), cap)
    abstain = bool(raw.get("abstain")) or n_solid < config.MIN_VERIFIED_CLAIMS or not raw
    thesis = scrub_advice(str(raw.get("thesis") or ""))[:800] or (
        "The verified evidence for and against is listed below; read it alongside the probability."
    )
    risks = [r for r in (scrub_advice(str(x))[:240] for x in (raw.get("risks") or [])) if r][:3]
    for c in bear_claims:  # fill "what could go wrong" from verified bear claims first
        if len(risks) >= 3:
            break
        t = scrub_advice(c.text)
        if t and t not in risks:
            risks.append(t)
    for g in GENERIC_RISKS:
        if len(risks) >= 3:
            break
        risks.append(g)
    if abstain:
        stance, strength, thesis = 0.0, 0.0, thesis if raw.get("thesis") else ABSTAIN_THESIS
    return {
        "stance": round(stance, 3),
        "evidence_strength": round(strength, 3),
        "abstain": abstain,
        "thesis": thesis,
        "risks": risks,
    }


def run_judge(
    company: str,
    quant: dict,
    kept: dict[str, list[Claim]],
    chatter: list[Claim],
    rebuttals: dict[str, str],
    n_solid: int,
) -> dict:
    """Never raises: on LLM failure returns an abstaining, base-rate verdict."""
    try:
        raw = complete_json(
            config.MODEL_JUDGE,
            prompts.JUDGE.format(
                quant=json.dumps(quant, default=str),
                bull=fmt_claims(kept["bull"]),
                bear=fmt_claims(kept["bear"]),
                qm=fmt_claims(kept["quant_macro"]),
                chatter=fmt_claims(chatter),
                rebuttals=json.dumps(rebuttals, ensure_ascii=False),
            ),
            system=prompts.SYSTEM_GUARD,
        )
    except Exception:  # noqa: BLE001
        raw = None
    out = sanitize_judge(raw, n_solid, kept["bear"])
    if raw is None:
        out["thesis"] = "Analysis unavailable right now; showing the base rate."
    return out
