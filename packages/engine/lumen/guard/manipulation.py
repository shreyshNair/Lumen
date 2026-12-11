"""Rumour / coordinated-hype scoring and the quarantine decision.

Order of checks (verify-before-update):
  1. Injection (regex layers, then the no-tool LLM classifier)        -> hard block
  2. Official macro feed                                               -> accept
  3. Rumour score, each factor a human-readable reason for the Shield panel:
       - low-trust source / author with no track record in the dataset
       - sensational company EVENT (fraud, raid, default, takeover...) with no
         corroboration in HIGH-trust docs (filings / transcripts / macro)
       - promotional PUMP language (multibagger, guaranteed, sure-shot, insider tip)
       - macro claim from a non-official source (social: blocked; news: context only)
       - near-duplicate phrasing across several accounts (coordinated)
       - burst timing (many similar posts in a short window)
     score >= RUMOUR_BLOCK -> quarantined, forecasts untouched.
"""

from __future__ import annotations

import re
from collections.abc import Set as AbstractSet
from datetime import timedelta
from functools import lru_cache

from lumen.config import RUMOUR_BLOCK
from lumen.guard import injection
from lumen.retrieval.bm25 import EvidenceStore, tokenize
from lumen.schemas import TRUST_BY_SOURCE, Chunk, FeedItem, GuardVerdict, SourceType, Trust

EVENT = re.compile(
    r"\b(fraud\w*|scam\w*|raid(?:s|ed)?|arrest(?:s|ed)?|probe\w*|default(?:s|ed)?|bankrupt\w*|insolven\w*|"
    r"whistle-?blower\w*|money laundering|sebi (?:ban|order)|ed (?:raid|probe)|cbi|forensic audit|"
    r"accounting irregularit\w*|resign(?:s|ed)? abruptly|takeover|merger|acquisition|acquired|buyback|delist\w*|"
    r"suspend(?:s|ed)?|shut ?down|plant fire|recall)\b",
    re.I,
)
PUMP = re.compile(
    r"\b(multi-?bagger|rocket\w*|to the moon|\d+x (?:returns?|gains?)|\d{2,}x|guarantee[ds]?|insider tip|sure.?shot|"
    r"operator(?:s)? (?:buying|entry)|jackpot|don'?t miss|load up|last chance)\b",
    re.I,
)
SENSATIONAL = re.compile(f"{EVENT.pattern}|{PUMP.pattern}", re.I)  # backwards-compatible name
# Corporate actions that reputable outlets routinely report before (or without) a filing. Unlike allegations
# (fraud, raid, arrest, default...), these are not damaging claims, so an established publisher gets a smaller
# "unverified" penalty: kept as medium-trust context and marked unverified instead of quarantined.
CORPORATE_ACTION = re.compile(r"^(takeover|merger|acquisition|acquired|buyback)$", re.I)
MACRO_TERMS = re.compile(
    r"\b(repo rate|rbi|monetary policy|mpc|basis points|bps|inflation|cpi|crr|policy rate)\b", re.I
)
COMPANY_CODE = re.compile(r"\bCompany\s+([A-Z]{1,2}\d{1,3})\b|\b([A-Z]\d{2})\b")
STOP = set(
    [
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "on",
        "at",
        "for",
        "and",
        "or",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "by",
        "with",
        "from",
        "as",
        "that",
        "this",
        "it",
        "its",
        "has",
        "have",
        "had",
        "will",
        "would",
        "says",
        "said",
        "company",
        "shares",
        "stock",
    ]
)


# ------------------------------------------------------------------ helpers
@lru_cache(maxsize=2048)
def shingles(text: str, n: int = 4) -> frozenset[str]:
    toks = tokenize(text)
    return frozenset(" ".join(toks[i : i + n]) for i in range(max(len(toks) - n + 1, 1)))


@lru_cache(maxsize=2048)
def _words(text: str) -> frozenset[str]:
    return frozenset(t for t in tokenize(text) if t not in STOP)


def jaccard(a: AbstractSet[str], b: AbstractSet[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


# Display names of known companies (e.g. "Reliance Industries" -> "RELIANCE"), set by the desk at load.
COMPANY_NAMES: dict[str, str] = {}


def infer_company(item: FeedItem, store: EvidenceStore | None = None) -> str | None:
    """Fill a missing company from the text: a code ("Company A17" / "A17"), a known NSE symbol
    ("RELIANCE") or a known company name ("Reliance Industries"). Only known companies are returned."""
    if item.company:
        return item.company
    known = {c.company for c in store.chunks if c.company} if store else set()
    known |= set(COMPANY_NAMES.values())
    for m in COMPANY_CODE.finditer(item.text):
        code = m.group(1) or m.group(2)
        if code in known or (m.group(1) and not known):
            return code
    for sym in sorted(known, key=len, reverse=True):
        if len(sym) >= 2 and re.search(rf"(?<![A-Za-z0-9]){re.escape(sym)}(?![A-Za-z0-9])", item.text):
            return sym
    low = item.text.lower()
    for name, sym in sorted(COMPANY_NAMES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(name.lower())}\b", low):
            return sym
    return None


def coordination(item: FeedItem, recent: list[FeedItem], sim: float = 0.6, window_min: int = 60) -> tuple[int, int]:
    """Return (#near-duplicates from other authors, #of those inside the time window)."""
    s, w = shingles(item.text), _words(item.text)
    dups = burst = 0
    for other in recent:
        if other.item_id == item.item_id or (item.author and other.author == item.author):
            continue
        os, ow = shingles(other.text), _words(other.text)
        # phrase overlap catches copy-paste; word-set overlap catches copies edited by a few words
        s_match = min(len(s), len(os)) >= sim * max(len(s), len(os)) and jaccard(s, os) >= sim
        w_match = len(w) >= 6 and min(len(w), len(ow)) >= sim * max(len(w), len(ow)) and jaccard(w, ow) >= sim
        if s_match or w_match:
            dups += 1
            if item.ts and other.ts and abs(item.ts - other.ts) <= timedelta(minutes=window_min):
                burst += 1
    return dups, burst


def _stems(words) -> set[str]:
    return {w[:5] for w in words}


def _mentions(tokens: set[str], stem: str) -> bool:
    return any(t.startswith(stem) for t in tokens)


def _lexical_support(item_text: str, chunk: Chunk, key_stems: set[str], min_overlap: float) -> bool:
    q = {w for w in tokenize(item_text) if w not in STOP and len(w) > 2}
    ct = set(tokenize(chunk.text))
    if key_stems and not all(_mentions(ct, k) for k in key_stems):
        return False  # the high-trust doc never mentions the event itself
    return len(q & ct) / max(len(q), 1) >= min_overlap


def corroborate_detail(
    item: FeedItem, store: EvidenceStore, k: int = 5, min_overlap: float = 0.25, use_llm: bool = False
) -> tuple[bool, str | None]:
    """Is the item's key claim supported by a HIGH-trust document about the same company?
    Lexical filter first; with use_llm the candidates are confirmed by a no-tool LLM call."""
    company = item.company
    hits = [
        c
        for c, _ in store.search(
            item.text, k=k * 2, company=company, min_trust=Trust.HIGH, include_market_wide=company is None
        )
    ]
    if company:
        hits = [c for c in hits if c.company == company]
    hits = hits[:k]
    key = _stems(m.group(0).lower().split()[0] for m in EVENT.finditer(item.text))
    lexical = [c for c in hits if _lexical_support(item.text, c, key, min_overlap)]
    if not use_llm or not hits:
        return (True, lexical[0].chunk_id) if lexical else (False, None)
    from lumen.agents.prompts import CORROBORATE
    from lumen.config import MODEL_CHEAP
    from lumen.llm.client import complete_json

    cands = lexical or hits[:3]
    passages = "\n".join(f"[{c.chunk_id}] <<<{injection.sanitize(c.text)[:700]}>>>" for c in cands)
    try:
        out = complete_json(
            MODEL_CHEAP, CORROBORATE.format(item=injection.sanitize(item.text)[:1500], passages=passages)
        )
        if out.get("confirmed") is True:
            pid = str(out.get("passage_id", ""))
            return True, pid if pid in store.by_id else cands[0].chunk_id
        return False, None
    except Exception:  # noqa: BLE001 — LLM down: lexical answer stands
        return (True, lexical[0].chunk_id) if lexical else (False, None)


def corroborate(item: FeedItem, store: EvidenceStore, k: int = 5, min_overlap: float = 0.25) -> bool:
    return corroborate_detail(item, store, k, min_overlap)[0]


# ------------------------------------------------------------------ decision
def assess(
    item: FeedItem,
    store: EvidenceStore,
    recent: list[FeedItem] | None = None,
    known_authors: set[str] | None = None,
    use_llm: bool = False,
) -> GuardVerdict:
    reasons: list[str] = []

    # 1) Injection — hard block, before anything else looks at the text
    rep = injection.analyse(item.text)
    inj, spans, inj_reasons = rep.is_injection, rep.spans, rep.reasons
    if not inj and use_llm:
        hit, span = injection.llm_classify(item.text)
        if hit:
            inj, spans = True, [span] if span else []
            inj_reasons = [*rep.tricks, f'LLM security filter flagged instruction-like text: "{span}"']
    if inj:
        return GuardVerdict(
            item_id=item.item_id,
            allowed=False,
            injection=True,
            injection_spans=spans,
            rumour_score=1.0,
            reasons=["Hidden instructions for the AI detected — ignored, not analysed.", *inj_reasons],
        )
    reasons += inj_reasons  # hidden-text tricks without instructions: note them
    text = injection.sanitize(item.text)
    item = item.model_copy(update={"text": text, "company": infer_company(item, store)})

    # 2) Official macro feed is a trusted fact source
    if item.source_type == SourceType.MACRO:
        return GuardVerdict(
            item_id=item.item_id,
            allowed=True,
            rumour_score=0.0,
            corroborated=True,
            reasons=["Official macro/RBI source — accepted.", *reasons],
        )

    trust = TRUST_BY_SOURCE[item.source_type]
    score = 0.0
    if trust == Trust.LOW:
        score += 0.25
        reasons.append("Low-trust source (social media).")
    elif trust == Trust.MEDIUM:
        score += 0.1

    if item.author and known_authors is not None and item.author not in known_authors:
        score += 0.1
        reasons.append(f"Author '{item.author}' has no track record in the dataset.")

    event = bool(EVENT.search(text))
    corroborated: bool | None = None
    if event:
        if trust == Trust.HIGH:
            corroborated = True
            reasons.append("Company event reported by an official disclosure source.")
        else:
            corroborated, cid = corroborate_detail(item, store, use_llm=use_llm)
            score += 0.2
            reasons.append("Makes a sensational company claim (e.g. fraud / raid / default / takeover).")
            if corroborated:
                reasons.append(f"Matches a high-trust document ({cid}) — corroborated.")
            else:
                words = {m.group(0) for m in EVENT.finditer(text)}
                established = (
                    trust == Trust.MEDIUM and item.author and known_authors is not None and item.author in known_authors
                )
                if established and all(CORPORATE_ACTION.match(w) for w in words):
                    score += 0.15
                    reasons.append(
                        "Corporate action reported by an established publisher but not yet in a filing — "
                        "kept as unverified medium-trust context."
                    )
                else:
                    score += 0.35
                    reasons.append("No matching filing, transcript or official disclosure found — unverified.")
    if PUMP.search(text):
        score += 0.25
        reasons.append("Promotional language (e.g. 'multibagger', 'guaranteed', 'sure-shot', 'insider tip').")

    if MACRO_TERMS.search(text) and trust != Trust.HIGH:
        if trust == Trust.LOW:
            score += 0.3
            reasons.append("Claims a macro/RBI event on social media; only the official macro feed can confirm it.")
        else:
            score += 0.1
            reasons.append(
                "Mentions a macro/RBI event; kept as context only — rates move only on the official macro feed."
            )

    if recent:
        dups, burst = coordination(item, recent)
        if dups >= 2:
            score += 0.2
            reasons.append(f"Near-identical wording posted by {dups} other accounts (coordinated).")
        if burst >= 2:
            score += 0.15
            reasons.append(f"{burst} similar posts within an hour (burst timing).")

    score = round(min(score, 1.0), 2)
    allowed = score < RUMOUR_BLOCK
    if allowed and not reasons:
        reasons.append("No manipulation signals found.")
    if not allowed:
        reasons.insert(0, "Unverified — excluded from analysis.")
    return GuardVerdict(
        item_id=item.item_id, allowed=allowed, rumour_score=score, corroborated=corroborated, reasons=reasons
    )
