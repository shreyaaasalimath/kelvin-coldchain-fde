# FDE job-market research

Research window: 2026-12-05 → 2026-12-06. Method: web search across company career pages, Greenhouse/Lever boards and BuiltIn mirrors, then full-text reads of individual postings.

## Honest scope statement

The brief asked for ≥30 job descriptions. Here is what actually happened:

| Bucket | Count | How it is used |
|---|---:|---|
| Postings surfaced in search results (title + snippet seen) across OpenAI, Anthropic, Palantir, Scale AI, Databricks, Glean, Sierra, Harvey, Hebbia, Cognition, LangChain, Cohere, Writer, Decagon, Ramp, Mistral, Baseten and others | ~30 | Directional signal only (titles, levels, how often “agent”, “evals”, “customer” appear). Not cited individually: their full text was not retained. |
| Postings read in full and retained as evidence | **7** | Basis of the weighted matrix below. |
| Postings that redirected / were closed when re-fetched | 2 (Anthropic FDE, Scale AI posting that resolved to an index page) | Excluded. |

So the weighting rests on 7 primary sources. That is a small sample; treat the weights as indicative, not statistically robust. Direct access to Greenhouse/Lever/Ashby JSON APIs from the build sandbox was blocked by the network allowlist, which is why a larger machine-readable sample was not collected.

## Primary sources (read in full)

| # | Company / title | Source | Date info | Key requirements (paraphrased) |
|---|---|---|---|---|
| 1 | OpenAI — Forward Deployed Engineer (SF) | https://openai.com/careers/forward-deployed-engineer-(fde)-sf-san-francisco/ | stored copy retrieved 2026-12-05 | Production code across frontend + backend; building/deploying LLM systems; own delivery prototype→production; embed with customers; turn patterns into reusable tools; 5+ yrs; up to 50% travel |
| 2 | Hebbia — Forward Deployed Engineer | https://job-boards.greenhouse.io/hebbia/jobs/4679338005 | not stated | Full-stack (APIs, data pipelines, frontend, infra); AWS; Python/TS/Go; preferred: ETL from S3/Snowflake/SharePoint, RAG, finance/legal domain; build customer connectors; 5+ yrs |
| 3 | LangChain — Deployed Engineer (Seattle) | https://builtin.com/job/deployed-engineer-seattle/9312019 | stored copy 2026-11-05 | Python + JS; agent/LLM app design; preferred: production agents (LangGraph), evals/observability/guardrails, cloud + containers + basic Kubernetes; own POC technical win; workshops |
| 4 | Harvey — Senior Full Stack SWE, Forward Deployed | https://builtin.com/job/senior-full-stack-software-engineer-forward-deployed/7700933 | removed 2025-12-02 (still informative) | LLM apps with retrieval, tools/agents, structured outputs, prompt/runtime safety, practical evals; integrate with client systems; 5+ yrs |
| 5 | Cohere — FDE, Agentic Platform (EMEA) | https://builtin.com/job/forward-deployed-engineer-agentic-platform-emea/7495926 | “reposted 3 months ago” as of 2026-11-11 | Production Python (testable, observable); RAG + multi-step agents (ReAct/plan-and-execute); vector DBs; eval frameworks for accuracy/safety/latency; nice: regulated industries, enterprise security/auditability |
| 6 | Palantir — Forward Deployed Software Engineer | https://jobs.lever.co/palantir/5168e8fd-fec1-4fea-b7a1-81bdaea65850 | stored copy 2026-12-05 | Custom apps + LLM workflows for customers; very large-scale data; own stakeholders from users to execs; secure apps (access control, permissions, privacy); 6+ months exp |
| 7 | Writer — Forward Deployed Engineer (client-embedded) | https://builtin.com/job/forward-deployed-engineer/8229448 | removed 2026-02-11 | Release pipelines + go/no-go across environments; production retrieval + agentic systems; work with client InfoSec on approvals; Python + modern JS; 7+ yrs |

## Weighted skill matrix

Weight = (number of the 7 postings that require or prefer the skill, required counts 1.0, preferred 0.5) normalised to 0–10, then adjusted ±1 for emphasis (e.g. a whole paragraph vs. a passing mention). The adjustment is a judgment call and is marked.

| Skill area | Postings (of 7) | Weight /10 | Evidence |
|---|---:|---:|---|
| Customer-embedded delivery: discovery → POC → production, owning the relationship | 7 | 10 | all 7 |
| Production Python (+ TS/JS) full-stack engineering | 7 | 10 | 1,2,3,4,5,6,7 |
| LLM application engineering (RAG, tools/agents, structured outputs) | 6 | 9 | 1,2,3,4,5,7 |
| Evaluation of AI systems (accuracy, safety, latency) | 4 | 7 (+1 emphasis in Cohere/Harvey) | 3,4,5,7 |
| Enterprise integrations / connectors / ETL | 4 | 7 | 2,4,6,7 |
| Security, permissions, privacy, InfoSec approvals | 4 | 7 | 4,5,6,7 |
| Turning field work into reusable product patterns | 4 | 6 | 1,2,3,4 |
| Cloud + containers (+ basic Kubernetes) | 3 | 5 | 2,3,6 |
| Observability / guardrails for LLM apps | 3 | 5 | 3,4,5 |
| Release management across environments | 1 | 3 (+1, it is a distinct FDE duty) | 7 |
| Regulated-industry exposure (finance, health, legal) | 3 (preferred) | 3 | 2,5,7 |
| Large-scale data processing | 1 | 2 | 6 |

**Observed but not weighted** (search snippets only): Model Context Protocol and agent interoperability appeared in several 2026 applied-AI postings; travel expectations of 20–50% are common; compensation bands in the 7 primary sources sit roughly between $165k and $385k depending on level and location.

## What this means for the project

1. The project must *look like a customer deployment*, not a product demo: discovery artefacts, a POC→pilot→production path, per-customer configuration and a handover.
2. LLM work must be paired with evals and safety controls; four of seven postings ask for this explicitly.
3. Integrations are first-class: build adapters for heterogeneous systems with authentication, mapping, failure handling and reconciliation.
4. Security posture must be reviewable by a customer InfoSec team (threat model, RBAC, tenant isolation, audit).
5. Show reuse: one core platform, two customers, configuration rather than forks.

## Common interview expectations (from postings + well-known public prep material; not individually sourced)

- Live coding in Python, often data-wrangling flavoured.
- A system-design round scoped to a customer problem (ambiguous requirements, integration constraints).
- A “decomposition” or customer-scenario round (Palantir-style): break a vague business problem into an engineering plan.
- Behavioural: conflicting stakeholders, saying no, production incidents.
- LLM-specific: how you evaluate, how you handle hallucination, cost/latency trade-offs.
