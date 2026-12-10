"""Quarantine records: what was excluded, when, at which stage, why, and exactly which text.

`Quarantine` is a list of (FeedItem, GuardVerdict) tuples, so existing callers keep working,
plus rich records for the Shield panel (stage, timestamp, which layer fired, highlight offsets).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from pydantic import BaseModel, Field

from lumen.guard import injection
from lumen.schemas import FeedItem, GuardVerdict


class QuarantineRecord(BaseModel):
    item: FeedItem
    verdict: GuardVerdict
    stage: str = "live_feed"  # live_feed | dataset_screen | document_screen
    layer: str = "rumour"  # injection | rumour
    flagged_at: datetime = Field(default_factory=datetime.now)
    highlights: list[tuple[int, int]] = Field(default_factory=list)  # [start, end) offsets into item.text
    summary: str = ""


def _highlights(item: FeedItem, v: GuardVerdict) -> list[tuple[int, int]]:
    if not v.injection:
        return []
    spans = injection.analyse(item.text).highlights
    for s in v.injection_spans:  # spans from the LLM classifier may not be regex-visible
        loc = injection.locate(item.text, s)
        if loc and loc not in spans:
            spans.append(loc)
    merged: list[tuple[int, int]] = []
    for s, e in sorted(spans):  # merge overlaps so the UI can highlight with simple slicing
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


class Quarantine(list):
    def __init__(self, items: Iterable[tuple[FeedItem, GuardVerdict]] = ()):
        super().__init__()
        self.records: list[QuarantineRecord] = []
        for item, v in items:
            self.add(item, v)

    def append(self, pair: tuple[FeedItem, GuardVerdict]) -> None:  # list-compatible
        self.add(*pair)

    def add(self, item: FeedItem, verdict: GuardVerdict, stage: str = "live_feed") -> QuarantineRecord:
        rec = QuarantineRecord(
            item=item,
            verdict=verdict,
            stage=stage,
            layer="injection" if verdict.injection else "rumour",
            highlights=_highlights(item, verdict),
            summary=(
                "Hidden instructions ignored"
                if verdict.injection
                else f"Unverified (rumour score {verdict.rumour_score:.2f})"
            ),
        )
        super().append((item, verdict))
        self.records.append(rec)
        return rec

    def contains(self, item_id: str) -> bool:
        return any(r.item.item_id == item_id for r in self.records)

    def get(self, item_id: str) -> QuarantineRecord | None:
        return next((r for r in self.records if r.item.item_id == item_id), None)

    def to_json(self, newest_first: bool = True) -> list[dict]:
        recs = reversed(self.records) if newest_first else self.records
        return [r.model_dump(mode="json") for r in recs]

    def stats(self) -> dict:
        by_layer: dict[str, int] = {}
        by_stage: dict[str, int] = {}
        for r in self.records:
            by_layer[r.layer] = by_layer.get(r.layer, 0) + 1
            by_stage[r.stage] = by_stage.get(r.stage, 0) + 1
        return {"total": len(self.records), "by_layer": by_layer, "by_stage": by_stage}
