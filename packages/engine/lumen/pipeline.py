"""End-to-end orchestration. Shared by API, CLI and evals.

desk = Desk.load()          # ingest + index + fit calibrator + screen dataset for manipulation
desk.run_all()              # forecasts for every company (cached LLM calls)
desk.apply_feed_item(item)  # live judge item: guard -> verify -> re-run affected -> diff
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from lumen import config
from lumen.citations.verifier import citation_stats, stats_summary
from lumen.forecast import features as F
from lumen.forecast.calibrate import Calibrator
from lumen.forecast.macro import describe, parse_rate_change, rate_tilt
from lumen.forecast.research import QuantResearch, run_research
from lumen.guard import injection
from lumen.guard import manipulation as manip
from lumen.guard.manipulation import assess, infer_company
from lumen.guard.quarantine import Quarantine
from lumen.ingest.chunker import chunk_document
from lumen.ingest.live import fetch_snapshot, has_snapshot
from lumen.ingest.loaders import (
    feed_item_to_document,
    load_company_names,
    load_documents,
    load_earnings,
    load_prices,
    load_sectors,
)
from lumen.portfolio.construct import build, stress
from lumen.retrieval.bm25 import EvidenceStore
from lumen.schemas import Claim, FeedItem, FeedResult, Forecast, ForecastDiff, GuardVerdict, PortfolioReport, SourceType

log = logging.getLogger("lumen")
NO_JUDGE = {"stance": 0.0, "evidence_strength": 0.0, "abstain": False, "thesis": "", "risks": []}


def _fingerprint(item: FeedItem) -> str:
    t = re.sub(r"\s+", " ", injection.sanitize(item.text)).strip().lower()
    return hashlib.sha256(f"{item.source_type.value}|{item.company or ''}|{t}".encode()).hexdigest()


@dataclass
class Desk:
    prices: pd.DataFrame
    store: EvidenceStore
    sectors: dict[str, str]
    calibrator: Calibrator
    research: QuantResearch | None = None
    feed: list[FeedItem] = field(default_factory=list)
    quarantine: Quarantine = field(default_factory=Quarantine)
    forecasts: dict[str, Forecast] = field(default_factory=dict)
    macro_notes: list[str] = field(default_factory=list)  # accepted live macro events
    rate_shock_bps: float = 0.0  # cumulative accepted live rate change
    use_llm: bool = True
    judges: dict[str, dict] = field(default_factory=dict)  # company -> sanitised judge verdict (reused on macro)
    applied: dict[str, FeedResult] = field(default_factory=dict)  # fingerprint -> result (idempotency)

    def __post_init__(self) -> None:
        if not isinstance(self.quarantine, Quarantine):
            self.quarantine = Quarantine(self.quarantine)

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, use_llm: bool = True) -> Desk:
        data_dir = Path(config.DATA_RAW)
        prices: pd.DataFrame | None = None
        if not has_snapshot(data_dir):
            try:
                prices = load_prices(data_dir)
            except FileNotFoundError:  # no data in DATA_RAW: fall back to bundled snapshot, else fetch live
                fallback = Path(config.ROOT) / "data" / "raw"
                if data_dir.resolve() != fallback.resolve() and has_snapshot(fallback):
                    log.info("No market data in %s - using bundled snapshot in %s", data_dir, fallback)
                    data_dir = fallback
                elif config.LIVE_FETCH:
                    log.warning("No market data in %s - fetching a live NSE snapshot", data_dir)
                    fetch_snapshot(data_dir)
        if prices is None:
            prices = load_prices(data_dir)
        docs = load_documents(data_dir)
        sectors = load_sectors(data_dir)
        manip.COMPANY_NAMES.clear()
        manip.COMPANY_NAMES.update({n: c for c, n in load_company_names(data_dir).items()})
        store = EvidenceStore(c for d in docs for c in chunk_document(d))
        research = run_research(prices, docs, sectors, earnings=load_earnings(data_dir))
        feed = [
            FeedItem(
                item_id=d.doc_id,
                source_type=d.source_type,
                author=d.meta.get("author"),
                ts=d.date,
                company=d.company,
                text=d.text,
            )
            for d in docs
            if d.source_type in (SourceType.NEWS, SourceType.SOCIAL)
        ]
        desk = cls(
            prices=prices,
            store=store,
            sectors=sectors,
            calibrator=research.calibrator,
            research=research,
            feed=feed,
            use_llm=use_llm,
        )
        desk.screen_dataset()
        return desk

    def screen_dataset(self) -> None:
        """Before any agent sees the dataset:
        - news/social items are scored like live items; planted rumours/hype are quarantined whole;
        - every other passage (filings, transcripts, macro) is scanned for hidden instructions and
          poisoned passages are quarantined individually;
        - surviving text is sanitised (invisible characters, hidden HTML removed)."""
        authors = {i.author for i in self.feed if i.author}
        bad_docs: set[str] = set()
        for item in self.feed:
            v = assess(item, self.store, recent=self.feed, known_authors=authors, use_llm=False)
            if not v.allowed:
                self.quarantine.add(item, v, stage="dataset_screen")
                bad_docs.add(item.item_id)
        bad_chunks: set[str] = set()
        for c in self.store.chunks:
            if c.doc_id in bad_docs or c.source_type in (SourceType.NEWS, SourceType.SOCIAL):
                continue
            rep = injection.analyse(c.text)
            if rep.is_injection:
                bad_chunks.add(c.chunk_id)
                item = FeedItem(
                    item_id=c.chunk_id,
                    source_type=c.source_type,
                    company=c.company,
                    ts=c.date,
                    title=f"Passage from {c.doc_id}",
                    text=c.text,
                )
                v = GuardVerdict(
                    item_id=c.chunk_id,
                    allowed=False,
                    injection=True,
                    injection_spans=rep.spans,
                    rumour_score=1.0,
                    reasons=[
                        "Hidden instructions for the AI detected in a dataset "
                        "document — passage removed, rest of document kept.",
                        *rep.reasons,
                    ],
                )
                self.quarantine.add(item, v, stage="document_screen")
        self.store = EvidenceStore(
            c.model_copy(update={"text": injection.sanitize(c.text)})
            for c in self.store.chunks
            if c.doc_id not in bad_docs and c.chunk_id not in bad_chunks
        )

    _screen_existing_feed = screen_dataset  # backwards-compatible name

    # ------------------------------------------------------------------ run
    @property
    def as_of(self) -> pd.Timestamp:
        return F.wide_close(self.prices).index[-1]

    def companies(self) -> list[str]:
        return sorted(c for c in self.prices.company.unique() if c != "INDEX")

    def features_now(self) -> pd.DataFrame:
        if self.research is not None:
            return self.research.panel.xs(self.as_of, level="date")
        return F.features_at(self.prices, self.as_of)

    def macro_tilt(self, company: str) -> float:
        """Logit shift from accepted live rate moves: A's data-driven per-company sensitivity when available,
        sector priors otherwise (e.g. synthetic desks in tests / red-team)."""
        if not self.rate_shock_bps:
            return 0.0
        if self.research is not None:
            return self.research.rate.tilt(company, self.rate_shock_bps)
        return rate_tilt(self.sectors.get(company), self.rate_shock_bps)

    def _quant(self, company: str, X: pd.DataFrame) -> tuple[float, dict]:
        row = X.loc[[company]]
        p_q = float(self.calibrator.p_quant(row)[0])
        quant = {k: round(float(v), 4) for k, v in row.iloc[0].items()} | {"p_quant": round(p_q, 3)}
        if self.rate_shock_bps:
            quant["rate_shock_bps"] = self.rate_shock_bps
            if self.research is not None:
                quant["rate_shock_expected_excess_20d"] = round(
                    self.research.rate.impact(company, self.rate_shock_bps), 4
                )
        if self.macro_notes:
            quant["new_macro_events"] = self.macro_notes
        return p_q, quant

    def _forecast(
        self, company: str, p_q: float, j: dict, claims: list[Claim], dropped: list[Claim], pass_rate: float | None
    ) -> Forecast:
        abstain = bool(j.get("abstain"))
        # The macro tilt applies after shrinkage and also to abstaining companies (base rate + rate effect).
        tilt = self.macro_tilt(company)
        p, lo, hi = self.calibrator.combine(
            p_q, float(j.get("stance", 0)), float(j.get("evidence_strength", 0)), abstain, macro_tilt=tilt
        )
        risks = list(j.get("risks", []))
        if tilt < 0:
            risks = [
                f"Rates moved {self.rate_shock_bps:+.0f} bp; {self.sectors.get(company) or 'this company'} "
                f"has tended to lag the market after such moves."
            ] + risks[:2]
        f = Forecast(
            company=company,
            sector=self.sectors.get(company),
            p_beat_index=p,
            band_low=lo,
            band_high=hi,
            abstained=abstain,
            p_quant=round(p_q, 3),
            judge_stance=float(j.get("stance", 0)),
            evidence_strength=float(j.get("evidence_strength", 0)),
            thesis=j.get("thesis", ""),
            risks=risks,
            claims=claims,
            dropped_claims=dropped,
            citation_pass_rate=pass_rate,
            as_of=self.as_of.to_pydatetime(),
        )
        self.forecasts[company] = f
        return f

    def run_company(self, company: str, X: pd.DataFrame | None = None) -> Forecast:
        from lumen.agents.debate import debate

        X = X if X is not None else self.features_now()
        p_q, quant = self._quant(company, X)
        claims: list[Claim] = []
        dropped: list[Claim] = []
        pass_rate: float | None = None
        j = dict(NO_JUDGE)
        if self.use_llm:
            try:
                d = debate(company, self.store, quant)
                j, claims, dropped = d["judge"], d["claims"], d["dropped"]
                n_prop = len(claims) + len(dropped)
                pass_rate = round(len(claims) / n_prop, 4) if n_prop else None
            except Exception:  # noqa: BLE001 — a broken debate must never take the desk down
                log.exception("debate failed for %s; falling back to quant only", company)
                j = dict(NO_JUDGE, abstain=True, thesis="Analysis unavailable right now; showing the base rate.")
        self.judges[company] = j
        return self._forecast(company, p_q, j, claims, dropped, pass_rate)

    def recombine(self, companies: list[str], X: pd.DataFrame | None = None) -> None:
        """Deterministic re-run: fresh quant + macro tilt + each company's existing judge verdict.
        No LLM calls — this is the < 1 s path used for macro shocks during live judging."""
        X = X if X is not None else self.features_now()
        for c in companies:
            p_q, _ = self._quant(c, X)
            prev = self.forecasts.get(c)
            self._forecast(
                c,
                p_q,
                self.judges.get(c, NO_JUDGE),
                prev.claims if prev else [],
                prev.dropped_claims if prev else [],
                prev.citation_pass_rate if prev else None,
            )

    def run_all(self, companies: list[str] | None = None) -> dict[str, Forecast]:
        X = self.features_now()
        for c in companies or self.companies():
            self.run_company(c, X)
        return self.forecasts

    def portfolio(self) -> PortfolioReport:
        r = self.research or run_research(self.prices, [], self.sectors)
        dd = float(r.track.get("current_drawdown") or 0.0)
        rep = build(list(self.forecasts.values()), r.vols, drawdown=dd)
        hike = 50.0
        impact = {c: r.rate.impact(c, hike) for c in r.rate.per25}
        rep.stress, rep.stress_detail = stress(
            rep, r.betas, impact, market_on_hike=r.rate.market_per25 * hike / 25, drawdown=dd, hike_bps=hike
        )
        rep.notes.append(f"RBI stress uses rate sensitivity {r.rate.source}.")
        if self.rate_shock_bps:
            rep.notes.append(f"Live macro shock applied: rates {self.rate_shock_bps:+.0f} bp.")
        rep.track = r.track
        return rep

    # ------------------------------------------------------------------ live feed (shock handler)
    def apply_feed_item(self, item: FeedItem) -> FeedResult:
        """Verify-before-update. This is what judges hit during the Market Shock round.

        Guarantees: never raises; the same item twice never double-counts (e.g. a rate hike);
        nothing reaches the evidence store or a forecast unless the guard allowed it."""
        key = _fingerprint(item)
        if key in self.applied:
            prev = self.applied[key]
            return prev.model_copy(
                update={
                    "diffs": [],
                    "rerun_companies": [],
                    "message": "Already processed this item — nothing changed (no double counting).",
                }
            )
        try:
            res = self._apply(item)
        except Exception:  # noqa: BLE001 — fail safe: hold the item, keep forecasts as they were
            log.exception("feed item %s failed", item.item_id)
            v = GuardVerdict(
                item_id=item.item_id,
                allowed=False,
                reasons=["Could not be verified because of an internal error — held back, not used."],
            )
            self.quarantine.add(item, v)
            return FeedResult(verdict=v, message="Held for review — forecasts unchanged.")
        self.applied[key] = res
        return res

    def _apply(self, item: FeedItem) -> FeedResult:
        item = item.model_copy(update={"company": infer_company(item, self.store)})
        authors = {i.author for i in self.feed if i.author}
        v = assess(item, self.store, recent=self.feed + [item], known_authors=authors, use_llm=self.use_llm)
        self.feed.append(item)
        if not v.allowed:
            self.quarantine.add(item, v)
            msg = (
                "Ignored hidden instructions in this document. Forecasts unchanged."
                if v.injection
                else "Unverified claim — excluded. Forecasts unchanged."
            )
            return FeedResult(verdict=v, message=msg)

        clean = item.model_copy(update={"text": injection.sanitize(item.text)})
        self.store.add(chunk_document(feed_item_to_document(clean)))
        before = {c: f.p_beat_index for c, f in self.forecasts.items()}

        if item.source_type == SourceType.MACRO:
            self.macro_notes.append(clean.text[:300])
            bps = parse_rate_change(clean.text)
            targets = self.companies()
            if bps:
                self.rate_shock_bps += bps
            if config.MACRO_LLM_RERUN and self.use_llm:
                self.run_all(targets)
            else:
                self.recombine(targets)
            msg = (
                f"Accepted official macro event: rates {'up' if bps > 0 else 'down'} {abs(bps):.0f} bp. "
                f"Re-scored {len(targets)} companies."
                if bps
                else "Accepted official macro event (no rate change detected). Added as context for every company."
            )
        elif item.company and item.company in self.companies():
            targets = [item.company]
            if self.use_llm:
                self.run_company(item.company)
                msg = f"Accepted and verified. Re-ran Company {item.company}."
            else:
                self.recombine(targets)
                msg = (
                    f"Accepted and indexed for Company {item.company}. "
                    "Probability unchanged (live LLM debate is disabled on this server)."
                )
        else:
            targets = []
            msg = "Accepted as market context. No company-specific change, so no forecast was re-run."

        new_doc = clean.item_id

        def why(c: str) -> str:
            f = self.forecasts[c]
            if item.source_type == SourceType.MACRO and self.rate_shock_bps:
                if self.research is not None:
                    return describe(c, self.sectors.get(c), self.research.rate, self.rate_shock_bps)
                sec = self.sectors.get(c) or "this sector"
                verb = "lag" if self.macro_tilt(c) < 0 else "hold up vs"
                return (
                    f"Rates {'up' if self.rate_shock_bps > 0 else 'down'} {abs(self.rate_shock_bps):.0f} bp: "
                    f"{sec} has tended to {verb} the market after {'hikes' if self.rate_shock_bps > 0 else 'cuts'}."
                )
            cited = [cl for cl in f.claims if cl.doc_id == new_doc]
            if cited:
                return f"New verified evidence: {cited[0].text}"
            return (f.risks[:1] or ["Re-analysed with the new verified item."])[0]

        diffs = [
            ForecastDiff(company=c, before=before[c], after=self.forecasts[c].p_beat_index, why=why(c))
            for c in targets
            if c in before and abs(self.forecasts[c].p_beat_index - before[c]) > 1e-9
        ]
        diffs.sort(key=lambda d: -abs(d.after - d.before))
        if targets and not diffs and (self.use_llm or item.source_type == SourceType.MACRO):
            msg += " Forecasts did not move."
        return FeedResult(verdict=v, rerun_companies=targets, diffs=diffs, message=msg)

    # ------------------------------------------------------------------ export
    def citation_stats(self) -> dict:
        """Per-forecast audit trail (A) + running verifier totals incl. claims from re-runs (B)."""
        return citation_stats(self.forecasts.values()) | {"verifier_totals": stats_summary()}

    def export(self) -> None:
        config.OUTPUTS.mkdir(exist_ok=True)
        pd.DataFrame(
            [
                {
                    "company": f.company,
                    "sector": f.sector,
                    "p_beat_index_20d": f.p_beat_index,
                    "band_low": f.band_low,
                    "band_high": f.band_high,
                    "abstained": f.abstained,
                    "p_quant": f.p_quant,
                    "judge_stance": f.judge_stance,
                    "n_verified_claims": len(f.claims),
                    "n_dropped_claims": len(f.dropped_claims),
                    "citation_pass_rate": f.citation_pass_rate,
                }
                for f in self.forecasts.values()
            ]
        ).to_csv(config.OUTPUTS / "forecasts.csv", index=False)
        rep = self.portfolio()
        pd.DataFrame([p.model_dump() for p in rep.positions]).to_csv(config.OUTPUTS / "portfolio.csv", index=False)
        (config.OUTPUTS / "portfolio_summary.json").write_text(
            json.dumps(
                {
                    "cash": rep.cash,
                    "gross": rep.gross,
                    "drawdown": rep.drawdown,
                    "stress": rep.stress,
                    "stress_detail": rep.stress_detail,
                    "notes": rep.notes,
                    "paper_track": rep.track,
                    "generated": datetime.now().isoformat(),
                },
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        (config.OUTPUTS / "citations.json").write_text(
            json.dumps(self.citation_stats(), indent=2, default=str), encoding="utf-8"
        )
        if self.research is not None:
            (config.OUTPUTS / "backtest.json").write_text(
                json.dumps(self.research.summary(), indent=2, default=str), encoding="utf-8"
            )
        (config.OUTPUTS / "quarantine.json").write_text(
            json.dumps(
                {"stats": self.quarantine.stats(), "records": self.quarantine.to_json()}, indent=2, ensure_ascii=False
            ),
            encoding="utf-8",
        )
