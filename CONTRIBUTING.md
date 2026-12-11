# Contributing

1. `make bootstrap data train seed` then `make test` must pass locally (real Postgres + Redis; no DB mocks).
2. Changes to the disposition engine, ML model, prompts or extraction **must** keep `make evals && make gate` green. Add a golden case for every bug fixed.
3. Prompts are versioned files in `backend/kelvin/ai/prompts/`: bump `version` and add a `changelog` line; never edit a released version in place.
4. Schema changes: new Alembic revision, expand/contract only (rollback-safe).
5. API changes: run `make openapi` and review the diff. Removals or new required parameters belong in a new API version.
6. New customer system: implement an adapter + contract test; no tenant-specific `if` statements in core code.
7. Never commit secrets or real customer data. All fixtures are synthetic and labelled as such.
8. Commit style: imperative subject, why in the body.
