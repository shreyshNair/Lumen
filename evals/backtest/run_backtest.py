"""Walk-forward backtest on the VISIBLE history (cut-off rolled back).

    python evals/backtest/run_backtest.py
Writes outputs/backtest.json for the Proof page: Brier vs base rate and coin flip, log loss,
calibration error, reliability curve, tuned λ, model coefficients, rate sensitivity estimated
from past RBI decisions, and the out-of-sample paper track record of the portfolio rules.
Uses exactly the same code path as the live desk (lumen.forecast.research).
"""

import json
import sys

from lumen.config import OUTPUTS
from lumen.forecast.research import run_research
from lumen.ingest.loaders import load_documents, load_earnings, load_prices, load_sectors

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    prices = load_prices()
    r = run_research(prices, load_documents(), load_sectors(), earnings=load_earnings())
    res = r.summary()
    OUTPUTS.mkdir(exist_ok=True)
    (OUTPUTS / "backtest.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    if "brier" in res:
        print(
            f"Brier {res['brier']:.4f} vs base-rate {res['brier_base_rate']:.4f} vs coin-flip "
            f"{res['brier_coin_flip']:.4f} (raw model {res['brier_raw_model']:.4f}) | skill "
            f"{res['skill_vs_base_rate']:+.1%} | ECE {res['ece']:.3f} | lambda={res['lambda']:.2f} | "
            f"n_test={res['n_test']} ({res['test_start']} to {res['test_end']})"
        )
        print(res["verdict"])
    else:
        print(res.get("note"))
    rs, t = res["rate_sensitivity"], res["paper_track"]
    print(f"Rate sensitivity: {rs['source']}; market per +25bp {rs['market_per25bp']:+.2%}")
    if t.get("periods"):
        print(
            f"Paper track: {t['total_return']:+.1%} vs index {t['index_return']:+.1%} over {t['periods']} periods, "
            f"max drawdown {t['max_drawdown']:.1%}, current drawdown {t['current_drawdown']:.1%}"
        )
