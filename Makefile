# Local development without Docker (verified path). Requires Postgres 16 + Redis running locally.
PY ?= python
.PHONY: bootstrap data train seed mock api worker web test e2e evals bench gate lint openapi demo
bootstrap:            ## create DB roles/databases (superuser)
	psql -U postgres -f infra/db/bootstrap.sql
data:                 ## generate SIMULATED customer data
	cd backend && $(PY) scripts/generate_data.py
train:                ## train ML models + write docs/reports/ml_metrics.json
	cd backend && $(PY) -m kelvin.ml.train
seed:                 ## migrate + onboard both tenants
	cd backend && alembic upgrade head && $(PY) -m kelvin.seed --reset
mock:                 ## mock enterprise systems on :9100
	uvicorn mock_enterprise.app:app --port 9100
api:
	cd backend && uvicorn kelvin.api.main:app --port 8000 --reload
worker:
	cd backend && $(PY) -m kelvin.worker
web:
	cd frontend && npm install && npm run dev
test:
	cd backend && pytest -q
e2e:                  ## browser tests; needs mock, worker, api and web running (CHROME=/path optional)
	pytest e2e -q -p no:cacheprovider
evals:                ## needs seed + mock + worker drain
	cd backend && $(PY) -m kelvin.worker --drain && $(PY) -m evals.run_evals
gate:
	cd backend && $(PY) evals/gate.py ../docs/reports/eval_results.json
bench:
	cd backend && $(PY) -m bench.run_bench
lint:
	cd backend && ruff check kelvin tests evals bench ../mock_enterprise ../e2e && bandit -q -r kelvin -ll && mypy kelvin --ignore-missing-imports
openapi:
	cd backend && $(PY) -c "import json;from kelvin.api.main import app;open('../docs/architecture/openapi.json','w').write(json.dumps(app.openapi(),indent=1,sort_keys=True))"
demo: data train seed ## then run `make mock`, `make worker`, `make api`, `make web` in separate terminals
