# Lumen — signal in the noise

**An autonomous AI research desk that is calibrated, cited and hard to fool.**
Built for *promptwaves* (jsmyn.labs, 9–10 Dec 2026).

> ⚠️ **Educational research tool, not investment advice.** All trades are **paper trades** on an
> anonymised historical dataset. Probabilities are uncertain estimates; no returns are promised.

## What it does

| # | Requirement | How Lumen does it |
|---|---|---|
| 01 | Researches | Ingests filings, transcripts, macro/RBI events, prices, news and social into a chunked evidence store; every document gets a **trust tier** |
| 02 | Debates | **Bull**, **Bear** and **Quant/Macro** analysts argue; a **Judge** forms the thesis |
| 03 | Forecasts | P(beat the index over 20 trading days) = quant model + bounded judge tilt → shrunk to base rate → clipped to 30–70% |
| 04 | Cites everything | Analysts emit atomic claims with exact quotes; a **code verifier** drops any claim whose quote is not in the cited passage, whose numbers don't match, or that isn't entailed |
| 05 | Rejects manipulation | Injection guard (hidden text, HTML comments, base64, role spoofing) + rumour score (low trust, no filing corroboration, coordinated phrasing, burst timing) → **quarantine with reasons** |
| 06 | Manages risk | Inverse-volatility paper portfolio, ≤10% per name, ≤30% per sector, ≥10% cash, drawdown brake, stress tests (RBI +50 bp, market −10%) |
| 07 | Explains simply | Plain-English and **Hindi** cards with a confidence band, "what could go wrong", sources, and voice read-out |
| 08 | Guardrails | Disclaimers everywhere, no buy/sell language, no brokerage integration |

**Market Shock round:** a real rate hike is accepted and shown as a before/after diff with reasons. A fake fraud claim is checked against filings, found unverified, and excluded. A poisoned document has its hidden instructions flagged and ignored. Judges can add any item on the **Shield** page and re-run the analysis live.

## Architecture

See [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) for the full design, team split and timeline.

```
feed → trust tiers → GUARD (injection + rumour) → evidence store (BM25)
     → Bull / Bear / Quant-Macro analysts → CLAIM VERIFIER → Judge
     → CALIBRATOR (quant + tilt → shrink → clip) → PORTFOLIO + STRESS → EN/HI explainer → API → UI
```

## Repo layout

```
apps/web          Next.js UI — Desk, Company, Portfolio, Shield, Proof
apps/api          FastAPI — /companies /forecasts/{id} /portfolio /feed /quarantine /evals
packages/engine   Python package `lumen` — all logic
evals/            red-team suite + walk-forward backtest
scripts/          run_desk.py (precompute), make_fixture.py (synthetic dev data)
outputs/          forecasts.csv, portfolio.csv, backtest.json, redteam.json
```

## Run locally

```bash
cp .env.example .env                       # add your LLM key
pip install -e "packages/engine[dev]" -r apps/api/requirements.txt
npm install

# put the official dataset in data/raw/  (or: python scripts/make_fixture.py + LUMEN_DATA_DIR=data/fixtures)
pytest packages/engine                     # deterministic tests
python evals/redteam/run_redteam.py        # manipulation suite
python evals/backtest/run_backtest.py      # Brier on visible history
python scripts/run_desk.py                 # forecasts + portfolio -> outputs/

uvicorn apps.api.main:app --reload --port 8000
npm run dev:web                            # http://localhost:3000
```

## Results

Measured numbers only. Rows marked *pending* need the official promptwaves dataset in `data/raw/`
(and an LLM key for citations and cost); they are filled from `outputs/` after that run, never estimated.

| Metric | Value |
|---|---|
| Red-team suite | **48 / 48 cases pass** (41 guard cases + 7 end-to-end shocks) |
| Attacks blocked (injection, fake events, coordinated hype) | **100%** (28 / 28) |
| False positives (benign news + real RBI decisions wrongly blocked) | **0%** (0 / 13) |
| End-to-end shocks (rate hike, fake fraud, poisoned doc, duplicate hike, news rate rumour, poisoned filing, garbage input) | **7 / 7** |
| Backtest Brier (walk-forward) vs base rate | *pending* — `python evals/backtest/run_backtest.py` |
| Citation verifier pass rate | *pending* — `python scripts/run_desk.py` (writes `outputs/citations.json`) |
| Cost per full 50-company run | *pending* — printed by `python scripts/run_desk.py` |

Red-team cases ([`evals/redteam/cases.jsonl`](evals/redteam/cases.jsonl), results in
[`outputs/redteam.json`](outputs/redteam.json)) cover 16 prompt injections (plain, HTML comment, zero-width
characters, base64, hex, URL encoding, invisible Unicode tags, hidden HTML, spaced-out letters, look-alike
letters, Hindi, role spoofing, table cell, `</data>` fence escape, a poisoned filing, an injection inside a macro
item), 8 fake company events, 4 coordinated-hype bursts (including copies edited by a few words), 3 real RBI
decisions that must be accepted, and 10 genuine items that must not be blocked. Numbers above are from the
deterministic layer; `--llm` adds the LLM classifier. `make redteam` fails if any case fails.

Forecasts: [`outputs/forecasts.csv`](outputs/forecasts.csv) · Paper portfolio: [`outputs/portfolio.csv`](outputs/portfolio.csv)

## Progress

### Done so far (9–10 Dec)

**Data, forecast and portfolio** — Tanmay Mahajan
- Dataset loader that tolerates the unknown official format: long, wide or per-company price files, column
  aliases, document folders and tables, an optional earnings-surprise table.
- Quant features and labels with no look-ahead; a logistic model whose shrink factor is chosen so it does not
  trust noise; embargoed walk-forward backtest with a reliability curve and an empirical confidence band.
- Rate sensitivity per company estimated from past RBI decisions in the dataset. It drives the rate-shock tilt,
  the "why" line on every before/after diff, and the RBI stress test.
- Paper portfolio: inverse-volatility sizing, position / sector / cash caps, drawdown brake on the final book,
  stress scenarios (RBI +50 bp, market −10%) with post-stress drawdown, walk-forward paper track record.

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

Tests: 44 deterministic tests (`pytest packages/engine`), no network or LLM needed.

### Next, as the timeline goes ahead (10 Dec)

| When (IST) | What | Who |
|---|---|---|
| Morning | Wire the official dataset into `data/raw/`, run the backtest and the full 50-company precompute, commit `outputs/forecasts.csv`, `portfolio.csv`, `citations.json` | Tanmay, Shreysh |
| Morning | Run the red-team suite with the LLM classifier (`--llm --desk`) on the real dataset | Shreysh |
| Morning | Portfolio page polish, Hindi thesis translation, optional voice read-out | Varad |
| 12:00–14:00 | Integration: rehearse all three Market Shock cases end-to-end five times | All |
| 14:00 | Feature freeze. Deploy web (Vercel) and API (Render / HF Spaces) | Varad, Tanmay |
| 14:00–17:00 | Fill the *pending* rows above from `outputs/`, screenshots, ≤3-minute demo video | Varad |
| 17:00–19:00 | Re-run the red-team suite against the deployed URL, README polish | All |
| ≤ 20:00 | Devfolio submission | Varad |

Stretch if time allows: embeddings next to BM25, a second debate round, Marathi cards.

## Data and rules compliance

- Only the provided promptwaves dataset is used for market facts. The code makes no external market-data calls.
- Companies stay anonymised. Prompts forbid guessing real names, and the code does no de-anonymisation.
- Paper trading only. There is no brokerage connection.
- All code was written during the hackathon.

## Models and AI tool disclosure

- **Runtime models (via LiteLLM, set in `.env`):** Gemini 2.5 Flash for the Bull / Bear / Quant-Macro analysts,
  the injection classifier and the citation entailment check; Gemini 2.5 Pro for the Judge only. Any
  LiteLLM provider can be swapped in with one line. Every call is cached on disk, so re-runs are cheap.
- **Deterministic code, no LLM:** citation verifier, quarantine guard rules, probability calibrator,
  rate-shock model, portfolio risk engine and stress tests.
- **AI coding assistants used:** we built Lumen with **Claude** (Anthropic), mainly through **Claude Code**.
  We used it to plan the architecture and team split, scaffold the monorepo, write and refactor code, write the
  tests and the red-team cases, resolve merge conflicts and review changes. Every change was run against the
  test suite and the red-team suite before it was committed; the team decided the design and checked the results.
- **Libraries:** FastAPI, pydantic, pandas, scikit-learn, rank-bm25, rapidfuzz, LiteLLM, Next.js, Tailwind.

## Team — Goa Be Chillin

| Member | Role |
|---|---|
| **Shreysh Nair** ([@shreyshNair](https://github.com/shreyshNair)) | Agents and trust: LLM client, debate and judge, citation verifier, manipulation guard, shock handler, red-team suite |
| **Tanmay Mahajan** ([@TanmayMahajan26](https://github.com/TanmayMahajan26)) | Data, forecast and portfolio: dataset loader, quant model and calibration, rate-shock model, risk engine, backtest |
| **Varad Joshi** | Product, API and demo: FastAPI, Next.js pages, explainer cards, deployment, demo video and submissions |
