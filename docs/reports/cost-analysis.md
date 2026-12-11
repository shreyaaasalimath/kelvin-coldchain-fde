# Cost analysis

> Infrastructure figures are **estimates** from typical published on-demand pricing as of late 2026. Verify them with the AWS Pricing Calculator before quoting a customer. Business-impact figures are **simulated** and must never be presented as measured results.

## Infrastructure (Northwind on AWS, us-east-1, per month)

| Component | Dev/staging | Prod |
|---|---|---|
| ECS Fargate (api 1–2 × 0.5 vCPU/1 GB, worker 1–2, web 2 × 0.25/0.5) | ~$45 | ~$90 |
| RDS Postgres (db.t4g.micro single-AZ → db.t4g.large Multi-AZ, 50 GB) | ~$15 | ~$240 |
| ElastiCache Redis (t4g.micro → 2 × t4g.small) | ~$12 | ~$50 |
| ALB | ~$20 | ~$25 |
| NAT gateway (1 → 2) | ~$35 | ~$70 |
| VPC interface endpoints (ECR ×2, Logs, Secrets Manager; 2 AZs) | off ($0) | ~$60 |
| CloudWatch logs/metrics, Secrets Manager, ECR | ~$10 | ~$30 |
| **Total (est.)** | **~$140** | **~$560** |

Biggest levers: Multi-AZ RDS (needed for prod) and NAT gateways. Prod uses VPC endpoints (`enable_vpc_endpoints`), which add ~$60/month but keep image pulls, logs and secrets off the NAT (cheaper per GB and private); dev disables them.

## LLM cost model

Kelvin calls an LLM for (a) stability-profile extraction (rare: per document version), (b) narrative drafts (per non-trivial case, on demand), and (c) copilot questions. With the prices in `kelvin/ai/providers.py` ($3/$15 per 1M input/output tokens for the hosted model):

| Use | Tokens (in/out, est.) | Cost per call | Volume (Northwind/yr, est.) | Annual |
|---|---|---|---|---|
| Narrative draft | 2,500 / 350 | ~$0.013 | ~750 | ~$10 |
| Copilot question | 3,000 / 300 | ~$0.014 | ~3,000 | ~$40 |
| Extraction | 4,000 / 800 | ~$0.024 | ~20 | <$1 |

**Cost per successful task** is tracked in `llm_calls` (`/api/v1/llm/usage`). In this build every call used the local provider, so measured cost is **$0.00**. Controls: per-tenant daily budget (`llm.daily_budget_usd`; when exceeded the router drops to on-prem/local providers), a response cache, and token limits.

## Simulated business case (NOT measured)

Assumptions, all simulated: 1,500 shipments/yr; 15% need QA review today, taking a median of 4.5 days; in the eval, threshold-only rules flag ~14 percentage points more shipments than needed and Kelvin removes those false holds; QA time per case falls from ~45 min to ~10 min with a pre-assembled evidence pack; fully loaded QA cost is $90/h.

- QA hours avoided: ~1,500 × 0.15 × 35 min ≈ 130 h/yr ≈ **$12k/yr**.
- Faster release of held batches (working capital) and fewer unnecessary write-offs are likely far larger, but depend on customer data we do not have. **Measure these in the pilot** rather than projecting them.
