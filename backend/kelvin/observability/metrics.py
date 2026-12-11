"""Prometheus metrics. Names follow <app>_<subsystem>_<unit> conventions."""
from prometheus_client import Counter, Gauge, Histogram

HTTP_LATENCY = Histogram("kelvin_http_request_seconds", "API latency", ["route", "method", "status"],
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
READINGS_INGESTED = Counter("kelvin_readings_ingested_total", "Readings stored", ["tenant", "source"])
READINGS_REJECTED = Counter("kelvin_readings_rejected_total", "Readings failing data contract", ["tenant", "source"])
CASES_ASSESSED = Counter("kelvin_cases_assessed_total", "Assessments", ["tenant", "recommendation"])
DECISIONS = Counter("kelvin_decisions_total", "QA decisions", ["tenant", "decision", "override"])
JOBS = Counter("kelvin_jobs_total", "Jobs processed", ["kind", "outcome"])
JOB_LATENCY = Histogram("kelvin_job_seconds", "Job duration", ["kind"])
OUTBOX = Counter("kelvin_outbox_deliveries_total", "Outbox delivery attempts", ["tenant", "adapter", "outcome"])
OUTBOX_DEAD = Gauge("kelvin_outbox_dead", "Dead-lettered outbox messages", ["tenant"])
BREAKER_OPEN = Gauge("kelvin_circuit_open", "Circuit breaker open (1) / closed (0)", ["target"])
LLM_LATENCY = Histogram("kelvin_llm_seconds", "LLM call latency", ["provider", "purpose"])
LLM_COST = Counter("kelvin_llm_cost_usd_total", "LLM spend", ["tenant", "provider"])
LLM_FALLBACKS = Counter("kelvin_llm_fallbacks_total", "Provider fallbacks", ["from_provider", "reason"])
INJECTIONS_BLOCKED = Counter("kelvin_prompt_injections_blocked_total", "Untrusted texts quarantined", ["tenant", "source"])
