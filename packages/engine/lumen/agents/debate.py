"""Bull / Bear / Quant-Macro analysts -> verify -> 1 rebuttal round -> Judge.

    analysts (cheap, parallel) -> claim verifier (code + 1 batched entailment call each)
      -> low-trust claims split off as "chatter" (context only, never counted as evidence)
      -> one combined rebuttal call (optional, LUMEN_REBUTTAL=0 to skip)
      -> judge (strong model) -> sanitised stance / strength / thesis / risks
Cost per company ≈ 3 analyst + 3 entailment + 1 rebuttal + 1 judge calls, all disk-cached.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from lumen import config
from lumen.agents import prompts
from lumen.agents.analysts import QUERIES, ROLES, STANCE, format_evidence, run_analyst  # noqa: F401 (re-export)
from lumen.agents.judge import fmt_claims, run_judge
from lumen.citations.verifier import is_low_trust, verify_all
from lumen.llm.client import complete_json
from lumen.retrieval.bm25 import EvidenceStore
from lumen.schemas import Claim


def run_rebuttals(company: str, kept: dict[str, list[Claim]]) -> dict[str, str]:
    if not config.REBUTTAL or sum(len(v) for v in kept.values()) < 2:
        return {}
    try:
        out = complete_json(
            config.MODEL_CHEAP,
            prompts.REBUTTAL.format(
                company=company,
                bull=fmt_claims(kept["bull"]),
                bear=fmt_claims(kept["bear"]),
                qm=fmt_claims(kept["quant_macro"]),
            ),
            system=prompts.SYSTEM_GUARD,
        )
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(out, dict):
        return {}
    return {r: str(out[r])[:400] for r in ROLES if isinstance(out.get(r), str) and out[r].strip()}


def debate(company: str, store: EvidenceStore, quant: dict, use_llm_verify: bool = True) -> dict:
    with ThreadPoolExecutor(len(ROLES)) as ex:
        futs = {r: ex.submit(run_analyst, r, company, store, quant) for r in ROLES}
        raw = {r: f.result() for r, f in futs.items()}

    kept: dict[str, list[Claim]] = {}
    chatter: list[Claim] = []
    dropped: list[Claim] = []
    with ThreadPoolExecutor(len(ROLES)) as ex:
        futs = {r: ex.submit(verify_all, claims, store, use_llm_verify, company) for r, (claims, _) in raw.items()}
        for role, fut in futs.items():
            k, d = fut.result()
            dropped += d
            kept[role] = [c for c in k if not is_low_trust(c, store)]
            chatter += [c for c in k if is_low_trust(c, store)]

    n_solid = sum(len(v) for v in kept.values())
    rebuttals = run_rebuttals(company, kept)
    judge = run_judge(company, quant, kept, chatter, rebuttals, n_solid)
    n_all = n_solid + len(chatter) + len(dropped)
    return {
        "claims": [c for r in ROLES for c in kept[r]] + chatter,
        "dropped": dropped,
        "judge": judge,
        "summaries": {r: s for r, (_, s) in raw.items()},
        "rebuttals": rebuttals,
        "n_solid": n_solid,
        "citation_pass_rate": (n_solid + len(chatter)) / n_all if n_all else None,
    }


def debate_json(company: str, store: EvidenceStore, quant: dict) -> str:  # handy for debugging in a REPL
    d = debate(company, store, quant)
    return json.dumps(
        {**d, "claims": [c.model_dump() for c in d["claims"]], "dropped": [c.model_dump() for c in d["dropped"]]},
        indent=2,
        default=str,
    )
