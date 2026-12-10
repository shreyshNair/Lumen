"""Split documents into citable passages with stable IDs: {doc_id}:p{page}:{idx}."""

from __future__ import annotations

import re

from lumen.schemas import Chunk, Document

PAGE_BREAK = "\f"


def _paragraphs(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def chunk_document(doc: Document, max_chars: int = 900, overlap_sentences: int = 1) -> list[Chunk]:
    """Paragraph-first chunking; long paragraphs are split on sentences.

    Chunks are kept small so a quoted passage is easy to highlight in the UI.
    """
    chunks: list[Chunk] = []
    pages = doc.text.split(PAGE_BREAK)
    for page_no, page in enumerate(pages, start=1):
        idx = 0
        for para in _paragraphs(page):
            pieces = [para]
            if len(para) > max_chars:
                sents = re.split(r"(?<=[.!?])\s+", para)
                pieces, cur = [], []
                for s in sents:
                    if cur and len(" ".join(cur + [s])) > max_chars:
                        pieces.append(" ".join(cur))
                        cur = cur[-overlap_sentences:] if overlap_sentences else []
                    cur.append(s)
                if cur:
                    pieces.append(" ".join(cur))
            for piece in pieces:
                chunks.append(
                    Chunk(
                        chunk_id=f"{doc.doc_id}:p{page_no}:{idx}",
                        doc_id=doc.doc_id,
                        company=doc.company,
                        source_type=doc.source_type,
                        trust=doc.trust,
                        page=page_no,
                        passage_idx=idx,
                        date=doc.date,
                        text=piece,
                    )
                )
                idx += 1
    return chunks
