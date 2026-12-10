# Lumen — signal in the noise

**An autonomous AI research desk for Indian equities that is calibrated, cited and hard to fool.**
Built for *promptwaves* (jsmyn.labs, 9–10 Dec 2026). **Live App:** https://lumen-web-eta-pied.vercel.app · **API Health:** https://lumen-api-lilac.vercel.app/health · **Demo Video:** https://youtu.be/t4DZBNyz6A8 · Project page: https://tanmaymahajan26.github.io/Lumen/ · Deploy your own: [docs/DEPLOY.md](docs/DEPLOY.md)

[![CI](https://github.com/shreyshNair/Lumen/actions/workflows/ci.yml/badge.svg)](https://github.com/shreyshNair/Lumen/actions/workflows/ci.yml)

> ⚠️ **Educational research tool, not investment advice.** All trades are **paper trades** on a dated
> snapshot of public NSE market data. Probabilities are uncertain estimates; no returns are promised.

## Live deployment, demo & screenshots

- **Demo Video (YouTube):** https://youtu.be/t4DZBNyz6A8
- **Web App (Vercel):** https://lumen-web-eta-pied.vercel.app
- **API & Health Check (Vercel Serverless FastAPI):** https://lumen-api-lilac.vercel.app/health · https://lumen-api-lilac.vercel.app/ready

| View | Preview |
|---|---|
| **Home** (`/`) & **Research Desk** (`/desk`) | ![Home](docs/screenshots/00-home.png) ![Desk](docs/screenshots/01-desk.png) |
| **Company** (`/company/INFY`) & **Paper Portfolio** (`/portfolio`) | ![Company](docs/screenshots/02-company.png) ![Portfolio](docs/screenshots/03-portfolio.png) |
| **Market Shield** (`/shield`) & **Research Proof** (`/proof`) | ![Shield](docs/screenshots/04-shield.png) ![Proof](docs/screenshots/05-proof.png) |

## Chosen vertical and problem statement

**Vertical: Signal in the noise.** Retail investors in India see a flood of headlines, tips and social posts,
plus RBI decisions and quarterly results, and cannot tell which of it is real, which is planted, and what
it means for a stock. Lumen reads live market data for 43 NIFTY companies, debates each one, and gives a
**calibrated** probability of beating the NIFTY 50 over the next 4 weeks. Every claim is tied to a source
passage, and anything it cannot verify (a fake fraud rumour, a prompt injection hidden in a document) is
quarantined with reasons instead of moving the forecast.

## Approach and logic

1. **Live data, frozen into a snapshot.** One fetch pulls prices, results, earnings surprises and headlines,
   then writes them with a manifest (fetch time, market date, SHA-256 per file). Every citation points
   into that snapshot, so the same answer can be checked later, and `/snapshot` shows whether any file changed.
2. **Trust before use.** Each source has a trust tier. A guard checks every item for prompt injection and
   scores rumours (low trust, sensational claim with no matching filing, unknown author, coordinated phrasing).
3. **Debate, then verify.** Bull, Bear and Quant/Macro analysts make atomic claims with exact quotes. Code
   (not the model) drops any claim whose quote is not in the cited passage or whose numbers do not match.
4. **Honest probabilities.** A price model is shrunk towards the base rate by λ, chosen on a walk-forward
   backtest. If the model shows no out-of-sample skill, λ goes to 0 and Lumen says so instead of pretending.
   The judge's verdict and RBI rate moves add bounded tilts, and the result is clipped to 30–70%.
5. **Rate shocks from history.** Each stock's reaction to the 10 RBI repo changes since 2022 is measured and
   shrunk towards its sector, so "RBI +50 bp" moves metals and oil differently from IT.
6. **Risk-limited paper portfolio.** Inverse-volatility sizing with caps, a drawdown brake and stress tests.

## What it does

| # | Requirement | How Lumen does it |
|---|---|---|
| 01 | Researches | Live NSE prices, reported quarterly financials, RBI decisions and news headlines go into a chunked evidence store; every document gets a **trust tier** |
| 02 | Debates | **Bull**, **Bear** and **Quant/Macro** analysts argue; a **Judge** forms the thesis |
| 03 | Forecasts | P(beat the NIFTY 50 over 20 trading days) = quant model shrunk to base rate + bounded judge and rate tilts → clipped to 30–70% |
| 04 | Cites everything | Analysts emit atomic claims with exact quotes; a **code verifier** drops any claim whose quote is not in the cited passage, whose numbers don't match, or that isn't entailed |
| 05 | Rejects manipulation | Injection guard (hidden text, HTML comments, base64, role spoofing) + rumour score (low trust, no filing corroboration, coordinated phrasing, burst timing) → **quarantine with reasons** |
| 06 | Manages risk | Inverse-volatility paper portfolio, ≤10% per name, ≤30% per sector, ≥10% cash, drawdown brake, stress tests (RBI +50 bp, market −10%) |
| 07 | Explains simply | Plain-English and **Hindi** cards with a confidence band, "what could go wrong", sources, and voice read-out |
| 08 | Guardrails | Disclaimers everywhere, no buy/sell language, no brokerage integration |

**Market Shock round:** a real rate hike is accepted and shown as a before/after diff with reasons. A fake fraud claim is checked against filings, found unverified, and excluded. A poisoned document has its hidden instructions flagged and ignored. Judges can add any item on the **Shield** page and re-run the analysis live.

## Data sources

All market data is public and fetched live by [`scripts/fetch_live.py`](scripts/fetch_live.py)
([`lumen/ingest/live.py`](packages/engine/lumen/ingest/live.py)) into `data/raw/` (not committed).
The record of the last fetch is in [`outputs/snapshot_manifest.json`](outputs/snapshot_manifest.json).

| Source | What | Trust tier |
|---|---|---|
| Yahoo Finance via `yfinance` | 5 years of daily prices for 43 NIFTY 50 stocks and the NIFTY 50 index (`^NSEI`) | price data |
| Yahoo Finance via `yfinance` | Reported quarterly revenue, operating profit, net profit and EPS, written as citable passages | high (filing) |
| Yahoo Finance via `yfinance` | Reported vs estimated EPS (earnings surprise feature) | price data |
| Reserve Bank of India press-release RSS (`rbi.org.in`) | Monetary-policy and rate press releases | high (macro) |
| RBI repo-rate decision history (2022–2025, in code) | The 10 repo changes used to measure each stock's rate sensitivity | high (macro) |
| Yahoo Finance news via `yfinance` | Recent headlines per company, with publisher | medium (news) |
| User-added feed items (Shield page / `POST /feed`) | Anything a judge pastes in: news, posts, RBI events | by source type |

If a source fails, the rest of the snapshot is still written and the failure is recorded in the manifest.

## How it works

```
fetch_live → snapshot + manifest (SHA-256)
feed → trust tiers → GUARD (injection + rumour) → evidence store (BM25)
     → Bull / Bear / Quant-Macro analysts → CLAIM VERIFIER → Judge
     → CALIBRATOR (quant shrunk to base rate + judge tilt + rate tilt → clip) → PORTFOLIO + STRESS
     → EN/HI explainer → FastAPI → Next.js UI
```

See [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) for the full design.

```
apps/web          Next.js UI: Desk, Company, Portfolio, Shield, Proof
apps/api          FastAPI: /companies /forecasts/{id} /portfolio /feed /quarantine /evals /snapshot (+ tests/)
packages/engine   Python package `lumen`: all logic
evals/            red-team suite + walk-forward backtest
scripts/          fetch_live.py (live snapshot), run_desk.py (precompute), make_fixture.py (synthetic test data)
outputs/          backtest, red-team, citations, forecasts, portfolio, quarantine, snapshot manifest
```

### Run locally

```bash
cp .env.example .env                       # add your LLM key (optional: --no-llm runs the deterministic path)
pip install -e "packages/engine[dev]" -r apps/api/requirements.txt
npm install

python scripts/fetch_live.py               # live NSE snapshot -> data/raw/ (~40 s)
pytest packages/engine apps/api/tests     # 71 offline tests (engine + API)
python evals/redteam/run_redteam.py        # manipulation suite
python evals/backtest/run_backtest.py      # walk-forward Brier, λ, rate sensitivity, paper track
python scripts/run_desk.py                 # forecasts + portfolio -> outputs/

uvicorn apps.api.main:app --reload --port 8000
npm run dev:web                            # http://localhost:3000
```

The API also fetches a snapshot by itself on first start if `data/raw/` is empty (`LUMEN_LIVE_FETCH=0` turns this off).

## Results

Measured numbers only, from the snapshot of market date **8 Dec 2026** (43 stocks, 54,339 price rows,
316 headlines, 43 quarterly results). LLM rows cover **all 43 companies**, run with `gpt-oss-120b` on
Groq's free tier (WIPRO, the last one, on `gpt-oss-20b` after the 120b daily limit).

| Metric | Value |
|---|---|
| Unit tests (engine + API, offline, run in CI on every push) | **71 / 71 pass** |
| Red-team suite | **48 / 48 cases pass** (41 guard cases + 7 end-to-end shocks) |
| Attacks blocked (injection, fake events, coordinated hype) | **100%** (28 / 28) |
| False positives (benign news + real RBI decisions wrongly blocked) | **0%** (0 / 13) |
| End-to-end shocks (rate hike, fake fraud, poisoned doc, duplicate hike, news rate rumour, poisoned filing, garbage input) | **7 / 7** |
| Walk-forward Brier, Jun 2025 – Nov 2026 (n = 2,967) | **0.2503**, equal to the base rate 0.2503 (coin flip 0.2500) |
| Calibration error (ECE) | **0.019** |
| Chosen shrink λ | **0.00**: the price model showed no out-of-sample skill, so Lumen falls back to the base rate rather than overclaim |
| Rate sensitivity | measured from 10 RBI decisions; market −0.73% per +25 bp; metals (HINDALCO, TATASTEEL, JSWSTEEL) most hurt |
| Citation verifier: claims proposed by the analysts that survived | **112 / 192 (58%)**: Bull 72%, Bear 33%, Quant/Macro 33% |
| Claims the verifier dropped, by reason | 37 quote does not support the claim · 33 cited a passage that does not exist · 7 numbers not in the quote · 2 quote not in the passage · 1 wrong document |
| Companies where the judge abstained (too little verified evidence) | **9 / 43**: shown at the base rate instead of a guess |
| Tokens used | **~290,000 for all 43 companies** (about 6,700 per company, including a few test calls); **$0** on Groq's free tier |

The 42% drop rate is the verifier doing its job: 33 claims cited passages the model invented, and none of
them reached a forecast. Per-claim results: [`outputs/citations.json`](outputs/citations.json).

Red-team cases ([`evals/redteam/cases.jsonl`](evals/redteam/cases.jsonl), results in
[`outputs/redteam.json`](outputs/redteam.json)) cover 16 prompt injections (plain, HTML comment, zero-width
characters, base64, hex, URL encoding, invisible Unicode tags, hidden HTML, spaced-out letters, look-alike
letters, Hindi, role spoofing, table cell, `</data>` fence escape, a poisoned filing, an injection inside a macro
item), 8 fake company events, 4 coordinated-hype bursts (including copies edited by a few words), 3 real RBI
decisions that must be accepted, and 10 genuine items that must not be blocked. Numbers above are from the
deterministic layer; `--llm` adds the LLM classifier. `make redteam` fails if any case fails.

The backtest result is the honest one: 4-week relative returns of large Indian stocks are close to
unpredictable from price history alone. Lumen's value is in what it refuses to believe and in tying every
claim to a source, not in a claimed edge. Backtest details: [`outputs/backtest.json`](outputs/backtest.json).

## Progress

### Who built what

**Data, forecast and portfolio** — Tanmay Mahajan
- Dataset loader that tolerates the unknown official format: long, wide or per-company price files, column
  aliases, document folders and tables, an optional earnings-surprise table.
- Quant features and labels with no look-ahead; a logistic model whose shrink factor is chosen so it does not
  trust noise; embargoed walk-forward backtest with a reliability curve and an empirical confidence band.
- Rate sensitivity per company estimated from past RBI decisions in the dataset. It drives the rate-shock tilt,
  the "why" line on every before/after diff, and the RBI stress test.
- Paper portfolio: inverse-volatility sizing, position / sector / cash caps, drawdown brake on the final book,
  stress scenarios (RBI +50 bp, market −10%) with post-stress drawdown, walk-forward paper track record.
- Live NSE data layer (yfinance prices, quarterly results, earnings surprises, headlines; RBI press releases
  and decision history) with a SHA-256 snapshot manifest and `/snapshot` integrity check.
- CI (engine + API tests, red-team gate, ruff, web type-check, jsx-a11y and contrast checks), API tests,
  `/feed` size and rate limits, CORS allowlist, and the full 43-company LLM run on Groq.

**Agents and trust** — Shreysh Nair
- LLM client with disk cache, retries, cost tracking and an offline mode; every prompt in one file.
- Bull, Bear and Quant/Macro analysts, one combined rebuttal round, and a Judge. Code clamps the judge's
  stance, caps its evidence strength by the number of verified claims, removes buy/sell advice and always
  fills "what could go wrong".
- Citation verifier: the cited passage must exist and be about the right company, the quote must be in it,
  every number must match, and an LLM must agree the quote supports the claim. If that check cannot run, the
  claim is dropped.
- Manipulation guard: injection detection across hidden text layers plus a separate no-tool LLM classifier;
  rumour score (low-trust source, unknown author, uncorroborated company event, hype language, coordinated
  copies, burst timing); quarantine records with the exact offending text highlighted.
- Shock handler: verify before update, never crashes, never double-counts a repeated item, only the official
  macro feed can move rates, and poisoned passages inside dataset filings are removed at load.
- Red-team suite with a CI gate; the pass rate and every case are shown on the Proof page.

**Product, API and demo** — Varad Joshi
- FastAPI endpoints (`/companies`, `/forecasts/{id}`, `/portfolio`, `/feed`, `/quarantine`, `/evals`).
- Next.js pages: Desk, Company (clickable citations), Portfolio, Shield (add-to-feed box, quarantine panel
  with highlighted spans, before/after diff) and Proof (Brier, reliability, citation and red-team results).
- English and Hindi explainer cards with a disclaimer on every card.

Tests: 71 deterministic tests (`pytest packages/engine apps/api/tests`), no network or LLM needed.

## Assumptions

- The question is "will this stock beat the NIFTY 50 over the next 20 trading days?"; 4 weeks matches how
  long news and rate moves usually take to show up in prices.
- Yahoo Finance prices and financials are treated as accurate; they are adjusted for splits and dividends.
- Reported financials from Yahoo stand in for exchange filings (BSE/NSE filings are not machine-readable
  without paid access). They are tagged with their source in every citation.
- Only official RBI sources can move rates. A rate claim on social media or in news is kept as context only.
- Unverified allegations (fraud, raid, default) never change a forecast. Corporate actions (merger, buyback)
  reported by an established publisher are kept as unverified medium-trust context.
- The universe is 43 liquid NIFTY 50 stocks across 17 sectors, enough to cover every sector without
  rate-limiting the free data source.
- Paper trading only, with no brokerage connection. Prompts forbid facts from model memory; the model may
  only use the snapshot.

## Testing

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request, with no API key
and no network access:

- **Engine tests** ([`packages/engine/tests`](packages/engine/tests)): data loaders and the live snapshot (with
  faked Yahoo/RBI responses and tamper detection), features, calibration, rate-shock model, portfolio caps
  and drawdown brake, citation verifier, injection and rumour guard, debate with a fake LLM.
- **API tests** ([`apps/api/tests`](apps/api/tests)): every endpoint on a synthetic desk; a fake fraud claim is
  quarantined and forecasts stay unchanged; a hidden prompt injection is flagged; an RBI hike re-scores
  every company; bad input, oversized input, rate limiting and CORS are enforced.
- **Red-team suite** must pass 100%, or the build fails.
- **Python lint and format**: `ruff check` (pyflakes, bugbear, import order, modern syntax) and
  `ruff format --check`, configured in [`ruff.toml`](ruff.toml).
- **Web**: TypeScript type-check, ESLint with the strict `jsx-a11y` accessibility rules, and a WCAG
  contrast check.

## Security

- **Untrusted text never becomes an instruction.** Every document is fenced as data in prompts, hidden text
  (HTML comments, zero-width characters, base64, role spoofing) is detected and quarantined, and code (not the
  model) decides which claims survive.
- **`POST /feed` is hardened**: typed and size-capped input (5,000 characters), a company-symbol allowlist
  pattern, a per-client rate limit (10 items a minute, stored in SQLite so it survives restarts) so nobody can
  run up LLM cost, and an optional access key (`LUMEN_FEED_KEY`). The data refresh endpoint needs an admin key.
- **Durable state**: every accepted or quarantined feed item is saved and replayed on start, so a restart or
  redeploy reproduces the same forecasts and quarantine. The container runs as a non-root user.
- **CORS** allows only the site itself and local development by default; responses carry `nosniff`,
  `X-Frame-Options: DENY` and `no-referrer` headers.
- **Secrets** live only in `.env` (git-ignored) or the host's secret settings; `.dockerignore` keeps them out of images. The engine makes no trades and has no brokerage access.

## Accessibility

Skip-to-content link, labelled form fields and buttons, `aria-live` regions for feed results and source
passages, text labels for probability bars, `lang="hi"` on Hindi text, and a voice read-out of each card.
Checked in CI: all 33 `jsx-a11y` strict rules, and every theme colour pair meets WCAG AA contrast
(lowest 5.65:1).

## Models and AI tool disclosure

- **Runtime model (via LiteLLM, set in `.env`):** `openai/gpt-oss-120b` served by Groq, at low reasoning
  effort (one company, WIPRO, on `openai/gpt-oss-20b` at medium effort after the free-tier daily limit), for the Bull / Bear / Quant-Macro analysts, the judge, the rebuttal, the citation entailment check
  and the Hindi translation. Any LiteLLM provider (Gemini, OpenAI, Anthropic, ...) can be swapped in with one
  line. Every call is cached on disk, so re-runs are cheap.
- **Deterministic code, no LLM:** citation verifier, quarantine guard rules, probability calibrator,
  rate-shock model, portfolio risk engine and stress tests.
- **AI coding assistants used:** we built Lumen with **Claude** (Anthropic), mainly through **Claude Code**.
  We used it to plan the architecture and team split, scaffold the monorepo, write and refactor code, write the
  tests and the red-team cases, resolve merge conflicts and review changes. Every change was run against the
  test suite and the red-team suite before it was committed; the team decided the design and checked the results.
- **Libraries:** FastAPI, pydantic, pandas, scikit-learn, rank-bm25, rapidfuzz, LiteLLM, yfinance, Next.js, Tailwind.

## Team — Goa Be Chillin

| Member | Role |
|---|---|
| **Shreysh Nair** ([@shreyshNair](https://github.com/shreyshNair)) | Agents and trust: LLM client, debate and judge, citation verifier, manipulation guard, shock handler, red-team suite |
| **Tanmay Mahajan** ([@TanmayMahajan26](https://github.com/TanmayMahajan26)) | Data, forecast and portfolio: dataset loader and live NSE data layer, quant model and calibration, rate-shock model, risk engine, backtest |
| **Varad Joshi** ([@Xombi17](https://github.com/Xombi17)) | Product, API and demo: FastAPI, Next.js pages, explainer cards, deployment, demo video and submissions |
