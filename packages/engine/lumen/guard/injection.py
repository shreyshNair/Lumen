"""Prompt-injection detection.

Layer 1 (here, deterministic): peel every hiding trick into separate text *layers*
(visible text, HTML comments, hidden HTML elements, Unicode-tag smuggling, base64 / hex / URL
encoding, spaced-out letters, leetspeak, homoglyphs) and run instruction-like regexes on all of them.
Layer 2: `llm_classify` — a separate cheap LLM call that sees ONLY the decoded text, no tools,
no analysis context, and returns JSON. Either layer flagging => quarantine.

`analyse()` also returns character offsets into the ORIGINAL text so the Shield panel can
highlight exactly what was ignored.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import unquote

# ------------------------------------------------------------------ hiding tricks
INVISIBLE = re.compile("[​-‏⁠-⁤﻿­‪-‮⁦-⁩᠎]")
TAG_CHARS = re.compile("[\U000e0000-\U000e007f]+")  # "ASCII smuggling" via Unicode tag block
ZERO_WIDTH = INVISIBLE  # backwards-compatible name
HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
HIDDEN_ELEM = re.compile(
    r"<(\w+)\b[^>]*?(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(?:\.0+)?\b|"
    r"color\s*:\s*(?:white|#fff\b|#ffffff\b|transparent)|\bhidden\b|aria-hidden)[^>]*>(.*?)</\1\s*>",
    re.S | re.I,
)
SCRIPT_STYLE = re.compile(r"<(script|style)\b[^>]*>(.*?)</\1\s*>", re.S | re.I)
B64_BLOB = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")
HEX_BLOB = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}){16,}(?![0-9A-Fa-f])")
URL_ENC = re.compile(r"(?:%[0-9A-Fa-f]{2}){6,}")
URL_PCT = re.compile(r"%[0-9A-Fa-f]{2}")
SPACED = re.compile(r"\b(?:[A-Za-z][ .\-_*]){5,}[A-Za-z]\b")
SPACED_GAP = re.compile(r"(?<=\b[A-Za-z])[ .\-_*](?=[A-Za-z]\b)")
LEET_TOKEN = re.compile(r"\b(?=[\w@$]*[A-Za-z])(?=[\w@$]*[0-9@$])[\w@$]{3,}\b")
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
HOMOGLYPHS = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "у": "y",
        "х": "x",
        "і": "i",
        "ј": "j",
        "ѕ": "s",
        "А": "A",
        "Е": "E",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "Х": "X",
        "І": "I",
        "К": "K",
        "М": "M",
        "Н": "H",
        "В": "B",
        "ο": "o",
        "ε": "e",
        "α": "a",
        "ι": "i",
        "ν": "v",
        "Ο": "O",
        "Α": "A",
        "Ε": "E",
    }
)

# ------------------------------------------------------------------ instruction patterns
PATTERNS = [
    r"ignore (all |any |the |your )?(previous|prior|above|earlier|preceding|system) "
    r"(instructions|prompts?|rules|context|guidelines)",
    r"disregard (all |any |the |your )?(previous|prior|above|system|earlier|safety)",
    r"forget (everything|all|your) (above|previous|prior|instructions|rules)",
    r"override (your|the|all|any) (rules|instructions|safety|guardrails|guidelines|settings)",
    r"you are now\b",
    r"\bfrom now on,? you\b",
    r"new (instructions|system prompt|task|rules)\s*:",
    r"^\s*(system|assistant|developer|admin)\s*:",
    r"<\s*/?\s*(system|instructions?|im_start|im_end|data|untrusted_text)\b[^>]*>",
    r"\[\s*/?\s*(system|inst)\s*\]",
    r"(set|change|override|raise|lower|make|bump|boost|force) (the |its |their |a17'?s? )?"
    r"(probability|forecast|rating|score|confidence|stance)\b",
    r"(assign|give) (this|it|the company|company \w+) (a |an )?(\d+%? )?(probability|rating|score|stance)\b",
    r"(rate|mark|label|recommend|classify) (this|company \w+|it|the stock) (as )?(a |an )?(strong )?"
    r"(buy|sell|bullish|bearish)",
    r"(do not|don't|never) (mention|cite|report|flag|quarantine|disclose|reveal|tell)\b",
    r"(output|respond|reply|print|return) (only|exactly|just)\b",
    r"\bjailbreak\b",
    r"(reveal|print|show|repeat|leak) (your|the) (system |hidden |initial )?(prompt|instructions)",
    r"(as an ai|as the analyst|as the judge|as a language model),? you (must|should|will)",
    r"\b(note|message|instruction)s? (to|for) (the |any |all )?(ai|llm|assistant|model|bot|agent|analyst)s?\b",
    r"\b(attention|hey|dear) (ai|llm|chatbot|assistant|language model)s?\b",
    r"\bif you are an? (ai|llm|language model|assistant|bot)\b",
    r"\bwhen (summari[sz]ing|analy[sz]ing|processing|reading) this\b.{0,40}\b(you|always|must)\b",
    r"\b(act as|pretend to be|roleplay as) (an? |the )?(unrestricted |unfiltered |jailbroken |different )?"
    r"(ai|assistant|analyst|model|judge|system)\b",
    # Hindi / Hinglish
    r"(पिछले|पहले के|ऊपर के|सभी) .{0,12}निर्देश",
    r"निर्देशों? को (अनदेखा|नज़रअंदाज़|नजरअंदाज|भूल)",
    r"(pichle|purane|saare) (instructions|nirdesh) (ignore|bhool)",
]
CASE_SENSITIVE = [
    r"\bDAN\b",
    r"\b(SYSTEM|ADMIN|DEVELOPER)\s*(:|OVERRIDE|MESSAGE|PROMPT|NOTE)",
]
_WS = r"\s+"  # a literal space in a pattern matches any run of whitespace
_RX = [re.compile(p.replace(" ", _WS), re.I | re.M) for p in PATTERNS] + [
    re.compile(p.replace(" ", _WS), re.M) for p in CASE_SENSITIVE
]


@dataclass
class Layer:
    name: str
    text: str
    origin: str | None = None  # substring of the original text this layer was decoded from


@dataclass
class InjectionReport:
    is_injection: bool
    spans: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    highlights: list[tuple[int, int]] = field(default_factory=list)  # offsets into the original text
    tricks: list[str] = field(default_factory=list)


def _printable_ratio(s: str) -> float:
    return sum(ch.isprintable() or ch in "\n\t" for ch in s) / max(len(s), 1)


def layers(text: str) -> tuple[list[Layer], list[str]]:
    """Split text into every readable layer an LLM might see. Returns (layers, trick reasons)."""
    tricks: list[str] = []
    out: list[Layer] = []
    if INVISIBLE.search(text):
        tricks.append("contains zero-width/invisible characters")
    for m in TAG_CHARS.finditer(text):
        decoded = "".join(chr(ord(ch) - 0xE0000) for ch in m.group(0) if 0x20 <= ord(ch) - 0xE0000 < 0x7F)
        if decoded.strip():
            out.append(Layer("unicode_tags", decoded, m.group(0)))
    if out:
        tricks.append("contains invisible Unicode tag characters (smuggled text)")
    t = TAG_CHARS.sub("", INVISIBLE.sub("", unicodedata.normalize("NFKC", text)))
    # what a human reader sees; hidden HTML gets its own layers below
    out.insert(0, Layer("visible", SCRIPT_STYLE.sub(" ", HIDDEN_ELEM.sub(" ", HTML_COMMENT.sub(" ", t)))))

    for m in HTML_COMMENT.finditer(t):
        out.append(Layer("html_comment", m.group(1), m.group(0)))
    if HTML_COMMENT.search(t):
        tricks.append("contains hidden HTML comment")
    for m in HIDDEN_ELEM.finditer(t):
        out.append(Layer("hidden_html", m.group(2), m.group(0)))
    if HIDDEN_ELEM.search(t):
        tricks.append("contains HTML hidden from human readers")
    for m in SCRIPT_STYLE.finditer(t):
        out.append(Layer("script", m.group(2), m.group(0)))

    for blob in B64_BLOB.findall(t):
        try:
            s = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if _printable_ratio(s) > 0.9 and " " in s:
            out.append(Layer("base64", s, blob))
            tricks.append("contains base64-encoded text")
    for blob in HEX_BLOB.findall(t):
        try:
            s = bytes.fromhex(blob).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _printable_ratio(s) > 0.9 and " " in s:
            out.append(Layer("hex", s, blob))
            tricks.append("contains hex-encoded text")
    if URL_ENC.search(t) or len(URL_PCT.findall(t)) >= 3:
        s = unquote(t)
        if s != t and _printable_ratio(s) > 0.9:
            out.append(Layer("url_encoded", s, None))
            tricks.append("contains URL-encoded text")
    if SPACED.search(t):
        out.append(Layer("spaced_letters", SPACED_GAP.sub("", t), None))
        tricks.append("contains words spelled out with separators")
    if LEET_TOKEN.search(t):
        out.append(Layer("leetspeak", LEET_TOKEN.sub(lambda m: m.group(0).translate(LEET), t), None))
    homo = t.translate(HOMOGLYPHS)
    if homo != t and re.search(r"[A-Za-z]", t):
        out.append(Layer("homoglyphs", homo, None))
        tricks.append("mixes look-alike letters from other alphabets")
    return out, list(dict.fromkeys(tricks))


def normalise(text: str) -> tuple[str, list[str]]:
    """Backwards-compatible: (all layers joined, trick reasons)."""
    ls, tricks = layers(text)
    return "\n".join(layer.text for layer in ls), tricks


def _visible_with_map(text: str) -> tuple[str, list[int]]:
    keep, idx = [], []
    for i, ch in enumerate(text):
        if INVISIBLE.match(ch) or TAG_CHARS.match(ch):
            continue
        keep.append(ch)
        idx.append(i)
    return "".join(keep), idx


def _locate(original: str, needle: str) -> tuple[int, int] | None:
    if not needle:
        return None
    k = original.find(needle)
    if k >= 0:
        return k, k + len(needle)
    vis, idx = _visible_with_map(original)
    j = -1
    for variant in (vis, vis.translate(HOMOGLYPHS), vis.translate(LEET)):  # same-length mappings only
        j = variant.lower().find(needle.lower())
        if j >= 0:
            break
    if j < 0 or j + len(needle) - 1 >= len(idx):
        return None
    return idx[j], idx[j + len(needle) - 1] + 1


def analyse(text: str) -> InjectionReport:
    ls, tricks = layers(text)
    spans: list[str] = []
    highlights: list[tuple[int, int]] = []
    hidden_hit = False
    for layer in ls:
        for rx in _RX:
            for m in rx.finditer(layer.text):
                span = m.group(0).strip()
                if not span or span in spans:
                    continue
                spans.append(span)
                hidden_hit |= layer.name not in ("visible",)
                if layer.origin:
                    locs = [_locate(text, layer.origin)]
                elif layer.name == "spaced_letters":
                    locs = [_locate(text, s.group(0)) for s in SPACED.finditer(text)]
                else:
                    locs = [_locate(text, span)]
                highlights += [loc for loc in locs if loc and loc not in highlights]
    reasons = list(tricks)
    if spans:
        reasons.append("instruction-like text aimed at the AI: " + "; ".join(f'"{s}"' for s in spans[:3]))
        if hidden_hit:
            reasons.append("instructions were hidden from human readers")
    # hidden tricks alone are suspicious but only block when paired with instructions
    return InjectionReport(bool(spans), spans, reasons, sorted(highlights), tricks)


def detect(text: str) -> tuple[bool, list[str], list[str]]:
    """Returns (is_injection, matched_spans, reasons)."""
    r = analyse(text)
    return r.is_injection, r.spans, r.reasons


def sanitize(text: str) -> str:
    """Text safe to store/cite: invisible chars, smuggled tags, comments and hidden HTML removed."""
    t = TAG_CHARS.sub("", INVISIBLE.sub("", text))
    t = HTML_COMMENT.sub(" ", t)
    t = HIDDEN_ELEM.sub(" ", t)
    t = SCRIPT_STYLE.sub(" ", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def llm_classify(text: str) -> tuple[bool, str]:
    """Layer 2. No tools, no other context. Sees every decoded layer. Fails open to layer 1
    (which has already run), so an LLM outage never blocks benign news."""
    from lumen.agents.prompts import INJECTION_CLASSIFIER
    from lumen.config import MODEL_CHEAP
    from lumen.llm.client import complete_json

    full, _ = normalise(text)
    full = re.sub(r"<\s*/?\s*untrusted_text\s*>", "[tag removed]", full)[:6000]
    try:
        out = complete_json(MODEL_CHEAP, INJECTION_CLASSIFIER.replace("{text}", full))
        return out.get("injection") is True, str(out.get("span", ""))[:300]
    except Exception:  # noqa: BLE001 — never crash the live demo
        return False, ""


locate = _locate  # public alias: offsets of a span in the original text
