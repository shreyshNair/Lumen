# Run from repo root. Windows: use the commands inside each target directly.
setup:        ## install engine + api + web
	pip install -e "packages/engine[dev]" -r apps/api/requirements.txt
	npm install
test:         ## deterministic tests (no LLM)
	pytest packages/engine
redteam:      ## manipulation suite -> outputs/redteam.json (fails if any case fails)
	python evals/redteam/run_redteam.py --min-pass 1
backtest:     ## walk-forward Brier -> outputs/backtest.json
	python evals/backtest/run_backtest.py
desk:         ## full precompute -> outputs/forecasts.csv, portfolio.csv
	python scripts/run_desk.py
fixture:      ## synthetic dev data (never submit outputs from this)
	python scripts/make_fixture.py
api:
	uvicorn apps.api.main:app --reload --port 8000
web:
	npm run dev:web
