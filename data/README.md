# Data

- `raw/` — put the **official promptwaves dataset** here (gitignored). The loader
  (`packages/engine/lumen/ingest/loaders.py`) auto-detects most layouts:
  - **prices**: long (`date, company, close…`), wide (`date` + one column per company), or one file per
    company (`prices/A17.csv`); CSV/parquet/JSON/Excel; aliases like `ticker`, `symbol`, `adj close`.
    An index column/series named `INDEX`/`NIFTY…`/`benchmark`/`market` becomes `INDEX`.
  - **sectors**: `companies.csv` / `metadata.csv` / `universe.csv` with company + sector (or industry).
  - **documents**: folders `filings/ transcripts/ macro/ news/ social/` (plus aliases such as `rbi/`,
    `tweets/`, `earnings_calls/`) holding `.txt/.md/.json/.jsonl/.csv`.
  - **earnings** (optional): `earnings*.csv` with actual + estimate (or `surprise`) → `earn_surprise` feature.
  - Past RBI decisions in `macro/` are parsed automatically and drive the rate-shock tilt and stress test.
  Sanity check after dropping it in: `python evals/backtest/run_backtest.py`.
- `processed/` — indexes and the LLM cache (gitignored).
- `fixtures/` — synthetic dev data from `scripts/make_fixture.py` (gitignored). Companies are `Z00…Z17`.
  Development only; never submit outputs built from it.

Rules: only the provided dataset is used for market facts. No external market data.
No attempt is made to de-anonymise companies or dates.
