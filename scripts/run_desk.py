"""Full precompute: forecasts for all companies + portfolio -> outputs/.

python scripts/run_desk.py            # with LLM agents
python scripts/run_desk.py --no-llm   # quant-only dry run (fast, free)
python scripts/run_desk.py --only A17 A03
"""

import argparse
import sys
import time

from lumen.llm.client import STATS
from lumen.pipeline import Desk

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    t = time.time()
    desk = Desk.load(use_llm=not a.no_llm)
    print(
        f"Loaded {len(desk.companies())} companies, {len(desk.store.chunks)} chunks, "
        f"{len(desk.quarantine)} feed items quarantined. As of {desk.as_of.date()}"
    )
    desk.run_all(a.only)
    desk.export()
    for f in sorted(desk.forecasts.values(), key=lambda f: -f.p_beat_index)[:10]:
        print(
            f"{f.company:>6}  p={f.p_beat_index:.2f}  [{f.band_low:.2f}-{f.band_high:.2f}]  claims={len(f.claims)}"
            f"{'  ABSTAIN' if f.abstained else ''}"
        )
    cs = desk.citation_stats()
    if cs["proposed"]:
        print(
            f"Citations: {cs['verified']}/{cs['proposed']} claims verified ({cs['pass_rate']:.0%}); "
            f"dropped by reason {cs['by_reason']}"
        )
    rep = desk.portfolio()
    print(
        f"Portfolio: {len(rep.positions)} positions, cash {rep.cash:.0%}, drawdown {rep.drawdown:.1%}, "
        f"stress {rep.stress}"
    )
    print(f"Done in {time.time() - t:.1f}s · LLM {STATS}")
