"""Plain-language explainer cards (EN + HI)."""

from __future__ import annotations

from lumen.schemas import DISCLAIMER, Forecast


def verdict_label(f: Forecast) -> str:
    if f.abstained:
        return "Not enough evidence"
    if f.p_beat_index >= 0.58:
        return "Leaning ahead of market"
    if f.p_beat_index <= 0.42:
        return "Leaning behind market"
    return "Coin-flip territory"


def card_en(f: Forecast) -> dict:
    pct = round(f.p_beat_index * 100)
    return {
        "headline": f"Company {f.company}: {pct}% chance to beat the market over ~4 weeks",
        "verdict": verdict_label(f),
        "band": f"Likely range of our estimate: {round(f.band_low * 100)}–{round(f.band_high * 100)}%",
        "what_it_means": (
            f"Out of 100 situations like this, we'd expect Company {f.company} to do better than the "
            f"overall market in about {pct}. That still means it does worse in about {100 - pct}."
        ),
        "thesis": f.thesis,
        "what_could_go_wrong": f.risks,
        "sources": [{"chunk_id": c.chunk_id, "quote": c.quote, "claim": c.text} for c in f.claims],
        "disclaimer": DISCLAIMER,
    }


def card_hi(f: Forecast) -> dict:
    """Template Hindi; thesis translated via LLM (prompts.EXPLAIN_HI) by C if time permits."""
    pct = round(f.p_beat_index * 100)
    return {
        "headline": f"कंपनी {f.company}: अगले ~4 हफ्तों में बाज़ार से बेहतर करने की संभावना {pct}%",
        "what_it_means": (
            f"ऐसी 100 स्थितियों में से लगभग {pct} में कंपनी {f.company} बाज़ार से बेहतर कर सकती है, "
            f"और लगभग {100 - pct} में खराब। यह पक्का नहीं है।"
        ),
        "disclaimer": "Lumen केवल शिक्षा के लिए है, निवेश सलाह नहीं। सभी ट्रेड काग़ज़ी (paper) हैं। कोई रिटर्न की गारंटी नहीं।",
    }
