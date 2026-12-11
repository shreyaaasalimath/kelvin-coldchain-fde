# Local setup & cloud deployment

## A. Local without Docker (the path verified in this build)
Prerequisites: Python 3.13, Node 22, Postgres 16, Redis 7.
```bash
psql -U postgres -f infra/db/bootstrap.sql          # roles kelvin (owner) + kelvin_app (RLS-bound), DBs kelvin + kelvin_test
python -m venv .venv && . .venv/bin/activate && pip install -r backend/requirements-dev.txt
make data train seed                                 # synthetic data → models → migrate + onboard both tenants
make mock      # terminal 1: mock ERP/QMS/Jira/chat/logger cloud on :9100
make worker    # terminal 2: ingestion, assessment, outbox delivery
make api       # terminal 3: http://localhost:8000/api/docs
make web       # terminal 4: http://localhost:3000  → sign in as dana.qa@northwind
cd backend && python -m scripts.simulate_live        # optional: stream an in-transit shipment for /live
make test && make evals && make gate && make bench
```
Verified in the build sandbox: `make test` (60 passed), `make e2e` (5 browser tests passed; set `CHROME=/path/to/chrome` if Playwright's own Chromium is unavailable), `make evals`, `make gate` (PASS), `make bench`, `next build`.

## B. Docker Compose (verified 2026-12-10)
`docker compose up --build` → web :3000, API :8000, Grafana :3001 (dashboard "Kelvin overview" + Prometheus data source are provisioned), Prometheus :9090 (scrapes the API and every worker replica).
The `migrate` service runs migrations, generates the synthetic data, trains the models and onboards both tenants; `api`, `worker` (2 replicas) and `web` start after it succeeds.

Verified in the build sandbox, from empty volumes: every container healthy; 263 shipments processed by two worker replicas sharing the job queue; evaluation numbers inside the containers identical to `docs/reports`; 5/5 browser E2E tests passing against the containers.
Bugs found and fixed by running it: non-root containers could not write to root-owned bind mounts (→ named volumes + pre-owned dirs); training wrote reports to a path missing from the image; worker and mock inherited the API health check; Grafana provisioning was mounted in the wrong place; worker metrics were never scraped.

*Sandbox note:* the build sandbox intercepts TLS, so images there were built from a temporary copy of each Dockerfile that trusts the sandbox proxy in the build stage only (`--network host`, proxy build args). The shipped Dockerfiles contain no such settings, and the resulting images were checked to contain no sandbox certificate. The OS-package upgrade step (`apt-get upgrade`) could not run there (Debian mirror blocked) and was skipped in that copy only.

## C. AWS (Northwind) — Terraform in `infra/terraform/aws`
1. One-time: S3 state bucket + DynamoDB lock table; ACM certificate; GitHub OIDC deploy role.
2. `terraform init -backend-config=...` then `terraform plan -var-file=envs/staging.tfvars -var image_tag=<sha>`.
3. Put secrets into Secrets Manager (`<name>/app`): DB URLs for both roles, OIDC `JWKS_URL`/issuer/audience, webhook HMAC, LLM key.
4. Run `infra/db/bootstrap.sql` against RDS with the master user, then the `migrate` task (`alembic upgrade head`).
5. Deploy through `.github/workflows/deploy.yml` (manual dispatch; prod requires environment approval).

**Deployment strategy:** ECS rolling deploy (min 100%/max 200%) with the **deployment circuit breaker and auto-rollback** enabled. Manual rollback = redeploy the previous image tag (images are immutable in ECR). Migrations must be backward-compatible (expand → migrate → contract) so a rollback never meets an incompatible schema.
**Backup & recovery:** RDS automated backups (7 d staging / 30 d prod) + point-in-time restore. Redis holds no business state. Restore drill: restore a snapshot into staging, run `GET /api/v1/audit/verify` to confirm the audit chain is intact, then run reconciliation against the ERP.
**Status (verified 2026-12-10):** `terraform init` (AWS provider 6.75, VPC module 6.9), `fmt -check`, `validate` and `terraform test` pass. The tests plan the full configuration with mocked providers for prod, dev and an invalid environment, and assert the security posture (Multi-AZ, encryption, backups, auto-rollback, TLS 1.3, immutable images, no internet-wide ALB ingress, no all-ports internet egress, private AWS endpoints). Trivy config scan: 0 high/critical (one accepted, annotated: internet-facing ALB restricted to customer CIDRs; set `alb_internal = true` for VPN-only). **Not done:** `plan`/`apply` against a real AWS account (needs credentials and costs money).

## D. On-prem Kubernetes (Meridian)
`kustomize build infra/k8s/overlays/meridian | kubectl apply -f -`. Includes non-root pods, a HorizontalPodAutoscaler, a NetworkPolicy that denies egress by default (no external LLMs), and a read-only SFTP drop volume. Pods run non-root with a read-only root filesystem and a scratch `/tmp`. Trivy-scanned (0 high/critical); not applied to a cluster.

## Environments
| | dev | staging | prod |
|---|---|---|---|
| Auth | dev login (HS256) | customer IdP (OIDC) | customer IdP (OIDC); app refuses to start with the dev secret |
| Data | synthetic | synthetic + customer sample | customer |
| LLM | local | per tenant policy | per tenant policy + budget |
| DB | single | single-AZ | Multi-AZ, deletion protection |
