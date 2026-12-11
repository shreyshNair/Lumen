# Deploying Lumen

Two pieces: the **API** (FastAPI + engine, a Docker container with a persistent disk) and the **web app**
(Next.js). The recommended setup is Render for the API and Vercel for the web app; both have a Git-connected
flow, so every push to `main` redeploys. Any host that runs a container with a disk (Fly.io, Railway, a VM)
works for the API in the same way.

Read [Before going public](#before-going-public) first: some blockers are legal, not technical.

## 1. API on Render

1. Push the repo to GitHub (already done if you are reading this there).
2. Render dashboard → **New → Blueprint** → pick the repo. Render reads [`render.yaml`](../render.yaml) and
   creates `lumen-api` on the **free plan** (no card needed): Docker build from `apps/api/Dockerfile`,
   Singapore region, health check on `/health`, LLM off.
3. Fill in the secrets it asks for:

   | Variable | Value |
   |---|---|
   | `LUMEN_CORS` | The web app's URL(s), comma-separated, e.g. `https://lumen.vercel.app` (fill in after step 2 below; then redeploy) |
   | `LUMEN_FEED_KEY` | Empty for an open demo; any long random string to require a key for `POST /feed` |

   `LUMEN_ADMIN_KEY` is generated for you; copy it from the service's Environment tab for step 3.
4. Deploy. The first start fetches a live NSE snapshot (about 1–2 minutes). Watch the logs. `/health` answers
   at once (liveness); `/ready` returns 503 until the desk is loaded, then 200.
5. Check it: `https://<your-service>.onrender.com/ready` and `/companies`.

**What the free plan means.** The service sleeps after about 15 minutes without traffic; the next request
wakes it and waits about a minute while it fetches a fresh snapshot. There is no persistent disk, so feed
items added on the Shield page are lost when it restarts or sleeps. The LLM is off: forecasts are the
calibrated quant model (which falls back to the base rate), the manipulation guard's deterministic layer runs
on every feed item, and the Proof page shows the measured 43-company LLM run from `outputs/`. Peak memory is
about 200 MB, inside the free plan's 512 MB. Open `/ready` a minute before a demo to wake it.

### Paid plan (durable state, LLM on)

In `render.yaml` set `plan: starter`, add a disk, and turn the LLM on, then sync the Blueprint (needs a card):

```yaml
    plan: starter
    disk:
      name: lumen-data
      mountPath: /data       # snapshot, LLM cache, saved feed items, rate limits
      sizeGB: 1
    envVars:
      - key: LUMEN_USE_LLM
        value: "1"
      - key: GROQ_API_KEY
        sync: false
      - key: LUMEN_MODEL_CHEAP
        value: groq/openai/gpt-oss-120b
      - key: LUMEN_MODEL_JUDGE
        value: groq/openai/gpt-oss-120b
```

Use a **new** Groq key (revoke any key that was ever pasted into a chat or file). A full 43-company LLM run
needs about 290k tokens, more than one day of Groq's free tier (200k tokens per day per model), so use a paid
Groq tier. LLM answers are cached on the disk (`/data/llm_cache.sqlite`), so restarts do not re-spend tokens.

**One worker only.** The desk lives in process memory. Feed items and rate-limit hits are stored in SQLite
(on the disk, with the paid plan) and replayed on start, so restarts and redeploys keep state, but do not scale the service to more
than one instance or raise `--workers`.

### Without Render (any Docker host)

```sh
docker build -f apps/api/Dockerfile -t lumen-api .
docker run -d --name lumen-api -p 8000:8000 -v lumen-data:/data \
  -e GROQ_API_KEY=... -e LUMEN_MODEL_CHEAP=groq/openai/gpt-oss-120b -e LUMEN_MODEL_JUDGE=groq/openai/gpt-oss-120b \
  -e LUMEN_CORS=https://your-web-app -e LUMEN_ADMIN_KEY=$(openssl rand -hex 24) lumen-api
```

Put it behind HTTPS (the host's load balancer, Caddy or nginx).

## 2. Web app on Vercel

1. Vercel → **Add New → Project** → import the repo.
2. **Root Directory:** `apps/web`. Framework: Next.js (detected). Leave the build command as is.
3. Environment variable: `NEXT_PUBLIC_API_URL` = the API URL from step 1, e.g.
   `https://lumen-api.onrender.com` (no trailing slash). It is baked in at build time, so redeploy after changing it.
4. Deploy, then put the Vercel URL into the API's `LUMEN_CORS` and redeploy the API.

### Optional: API on Vercel Serverless (CLI deploy)

`vercel.json` and `vercel_api.py` also support deploying the FastAPI + `lumen` engine as a Vercel Serverless project from the CLI (`vercel deploy --prod`). Keep these production env settings on `lumen-api`:

- `LUMEN_DATA_DIR=data/raw` — reads the pre-fetched snapshot bundled via `.vercelignore` (because `data/raw/*` stays gitignored in Git, always run `python scripts/fetch_live.py` locally before CLI deploys instead of relying on Git-triggered auto-deploys).
- `LUMEN_STATE_DB=/tmp/state.sqlite` and `LUMEN_CACHE_DB=/tmp/llm_cache.sqlite` — Vercel's `/var/task` bundle is read-only outside `/tmp`.
- `LUMEN_PRELOAD=0` and `LUMEN_USE_LLM=0` — cold containers build synchronously on first request without spawning background threads or spending free-tier LLM quota (note `/tmp` state and `_desk` are per-container, so keep `LUMEN_ADMIN_KEY` unset on serverless).

## 3. Daily data refresh

[`.github/workflows/refresh.yml`](../.github/workflows/refresh.yml) runs on weekdays at 17:00 IST (after the
NSE close). It calls `POST /admin/refresh`, which fetches a new snapshot and rebuilds the desk in the
background; the old desk keeps serving until the new one is ready, and if the rebuild fails the old one stays.

In GitHub → Settings → Secrets and variables → Actions, add:

| Secret | Value |
|---|---|
| `LUMEN_API_URL` | `https://<your-service>.onrender.com` |
| `LUMEN_ADMIN_KEY` | The API's `LUMEN_ADMIN_KEY` |

Run it once by hand from the Actions tab to check. Without these secrets the workflow skips itself.

## 4. After deploying

- `GET /health` — liveness, plus `loading`, `error`, `loaded_at`, `last_refresh`, `replayed`.
- `GET /ready` — 200 once the desk is serving.
- `GET /snapshot` — data sources, fetch time and whether the files still match their SHA-256 fingerprints.
- Logs are one JSON line per request (`request_id`, method, path, status, ms, client). Send an
  `X-Request-ID` header to trace a request; the API echoes it back.
- Point an uptime monitor (UptimeRobot, Better Stack) at `/ready`.

## Environment reference (API)

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` (or another LiteLLM provider key) | — | LLM access |
| `LUMEN_MODEL_CHEAP`, `LUMEN_MODEL_JUDGE` | Gemini Flash / Pro | Analyst and judge models |
| `LUMEN_USE_LLM` | `1` | `0` = quant-only, no LLM calls |
| `LUMEN_CORS` | localhost:3000 | Allowed browser origins |
| `LUMEN_FEED_KEY` | empty | If set, `POST /feed` needs `X-Lumen-Key` |
| `LUMEN_ADMIN_KEY` | empty | If set, enables `POST /admin/refresh` (`X-Admin-Key`) |
| `LUMEN_FEED_RATE` | `10` | Feed items per client per minute |
| `LUMEN_FEED_MAX_CHARS` | `5000` | Maximum feed item length |
| `LUMEN_DATA_DIR` | `/data/raw` in Docker | Market snapshot location |
| `LUMEN_CACHE_DB`, `LUMEN_STATE_DB` | `/data/...` in Docker | LLM cache; saved feed items and rate limits |
| `LUMEN_PRELOAD` | `1` | Load the desk in the background at startup |
| `LUMEN_LOG_LEVEL` | `INFO` | Log level |

## Before going public

These are not code problems; the repo cannot fix them.

1. **SEBI.** Publishing stock-specific probabilities to Indian investors may fall under the SEBI (Research
   Analysts) Regulations, 2014, whatever the disclaimer says. Get legal advice before opening it to the public;
   until then keep access limited (set `LUMEN_FEED_KEY`, share the link privately) and keep it clearly educational.
2. **Data licence.** yfinance scrapes Yahoo Finance, whose terms do not allow commercial or production use.
   For a public product, switch the price, results and headline sources in `lumen/ingest/live.py` to a licensed
   feed (an NSE-authorised data vendor, or a broker API whose terms cover redistribution).
3. **Keys.** Revoke any API key that was ever pasted into a chat, an issue or a file, and create new ones
   directly in the host's secret settings.
4. **Model honesty.** The backtest shows no forecasting edge (Brier equal to the base rate). Present Lumen as a
   manipulation-resistant, citation-checked research aid, not as a predictor.
