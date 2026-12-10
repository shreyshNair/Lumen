"""BM25 evidence store with company + trust filters.

Stretch: add embeddings (fastembed) and fuse scores with reciprocal rank fusion.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from rank_bm25 import BM25Okapi

from lumen.schemas import Chunk, Trust

_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


class EvidenceStore:
    def __init__(self, chunks: Iterable[Chunk] = ()):
        self.chunks: list[Chunk] = []
        self.by_id: dict[str, Chunk] = {}
        self._bm25: BM25Okapi | None = None
        self.add(chunks)

    def add(self, chunks: Iterable[Chunk]) -> None:
        for c in chunks:
            if c.chunk_id not in self.by_id:
                self.chunks.append(c)
                self.by_id[c.chunk_id] = c
        self._bm25 = None  # rebuild lazily

    def _index(self) -> BM25Okapi:
        if self._bm25 is None:
            self._bm25 = BM25Okapi([tokenize(c.text) or ["_"] for c in self.chunks])
        return self._bm25

    def search(
        self,
        query: str,
        k: int = 8,
        company: str | None = None,
        min_trust: Trust | None = None,
        include_market_wide: bool = True,
    ) -> list[tuple[Chunk, float]]:
        if not self.chunks:
            return []
        order = {Trust.LOW: 0, Trust.MEDIUM: 1, Trust.HIGH: 2}
        scores = self._index().get_scores(tokenize(query))
        hits = []
        for c, s in zip(self.chunks, scores, strict=True):
            if company and c.company != company and not (include_market_wide and c.company is None):
                continue
            if min_trust and order[c.trust] < order[min_trust]:
                continue
            if s > 0:
                hits.append((c, float(s)))
        hits.sort(key=lambda x: x[1], reverse=True)
        return hits[:k]
