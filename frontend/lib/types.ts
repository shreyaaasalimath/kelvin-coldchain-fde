// Response types for the Kelvin API, written from the backend's actual JSON responses.

export type Dict<T> = Record<string, T>;

export type CaseSummary = {
  id: string; shipment_ref: string; batch_no: string; status: string; recommendation: string | null;
  reason_codes: string[]; decision: string | null; decided_by: string | null; assessed_at: string | null;
  value_at_risk_usd: number | null; version: number; updated_at: string;
};

export type ExcursionEvent = {
  start: string; end: string; peak_c: number; trough_c: number; counted: boolean; loggers: string[];
  band_minutes: Dict<number>; artifact_probabilities: Dict<number>;
};

export type Assessment = {
  gaps: unknown[]; mkt_c: number | null; events: ExcursionEvent[]; reason_codes: string[]; recommendation: string;
  profile_version: number; budget_remaining: Dict<number>; cumulative_after: Dict<number>; ml_model_version: string;
  ml_min_confidence: number | null; counted_band_minutes: Dict<number>; auto_release_eligible: boolean;
};

export type Band = { name: string; min_c: number; max_c: number; max_cumulative_minutes: number };
export type ProfileData = {
  bands: Band[]; citations: Dict<string>; storage_min_c: number; storage_max_c: number;
  reject_below_c: number; reject_above_c: number; activation_energy_kj_mol: number;
};

export type Point = { ts: string; t: number };
export type Leg = { shipment_ref: string; leg_no: number; origin: string; destination: string; departed_at: string; arrived_at: string | null };
export type LedgerEntry = { band: string; minutes: number; shipment_ref: string; at: string };
export type HistoryEntry = { at: string; actor: string; action: string; data: Dict<unknown> };
export type OutboxAction = {
  id: string; target: string; adapter: string; action: string; status: string; attempts: number;
  last_error: string | null; response: Dict<unknown> | null;
};

export type CaseDetail = CaseSummary & {
  assessment: Assessment | null; decision_comment: string | null; decided_at: string | null; narrative: Narrative | null;
  watermark_at: string | null; ml_model_version: string | null;
  shipment: Leg & { carrier: string; expected_loggers: string[]; notes: string | null; notes_flags: { pii: string[]; injection: boolean; injection_score: number } | null };
  batch: { batch_no: string; sku: string; quantity: number; erp_status: string };
  profile: { id: string; version: number; data: ProfileData; approved_by: string | null } | null;
  series: Dict<Point[]>; legs: Leg[]; ledger: LedgerEntry[]; history: HistoryEntry[]; actions: OutboxAction[]; can_decide: boolean;
};

export type Narrative = {
  text: string; grounded: boolean; issues: string[]; provider: string; prompt_version: string; cached: boolean;
  cost_usd: number; citations: Dict<string>; note_flagged: boolean; pii_redacted: string[];
};

export type Dashboard = {
  cases_by_status: Dict<number>; cases_by_recommendation: Dict<number>; open_cases: number; value_on_hold_usd: number;
  human_decisions: number; override_rate: number | null; median_minutes_assessment_to_decision: number | null;
  auto_released: number; human_intervention_rate: number;
  data_quality: { readings: number; rejected: number; rejection_rate: number };
  outbox: Dict<number>; llm_calls: number; llm_cost_usd: number;
};

export type Manifest = {
  slug: string; name: string; timezone: string;
  ingestion: { source: string; temperature_unit: string; timestamp_mode: string; sample_interval_minutes: number; max_gap_minutes: number; late_data_grace_minutes: number; options: Dict<string> };
  rules: { auto_release_minor: boolean; auto_release_max_minutes: number; auto_release_min_ml_confidence: number; require_mkt_within_range: boolean; artifact_discount_threshold: number };
  actions: Dict<{ adapter: string; enabled: boolean }>;
  llm: { allowed_providers: string[]; redact_pii: boolean; daily_budget_usd: number };
  features: Dict<boolean>;
};
export type TenantConfig = { manifest: Manifest; flag_overrides: Dict<boolean> };

export type Integrations = {
  source: { adapter: string; unit: string; timestamps: string; mode: string };
  targets: { target: string; adapter: string; enabled: boolean; mode: string; circuit: string; outbox: Dict<number> }[];
  mock_enterprise: string; jobs: Dict<number>;
  llm: { allowed_providers: string[]; redact_pii: boolean; llm_circuits: Dict<string> };
};
export type OutboxRow = { id: string; case_id: string; adapter: string; action: string; status: string; attempts: number; last_error: string | null; created_at: string; payload: Dict<unknown> };
export type ReconcileResult = { checked: number; mismatches: { batch_no: string; expected: string; actual: string }[] };

export type DispositionArm = {
  agreement_with_gold: number; unsafe_release_count: number; false_reject_count: number;
  false_reject_value_usd_simulated: number; unnecessary_hold_count: number; human_review_rate: number; confusion: Dict<number>;
};
export type TenantDisposition = {
  shipments_evaluated: number; gold_distribution: Dict<number>; assess_latency_ms: Dict<number>;
  system_gbm: DispositionArm; B0_threshold_only: DispositionArm; B1_agreement_heuristic: DispositionArm;
  oracle_freeze_events_rejected: string;
};
type RetrievalScore = { "recall@3": number; "mrr@5": number };
// Fields the UI reads are typed; the rest of each report is shown as raw JSON.
export type Evals = {
  eval_results: {
    generated_at: string; disposition: Dict<TenantDisposition>;
    extraction: { field_precision: number; band_recall: number; hallucination_test: { corrupted_values_injected: number; corrupted_values_accepted: number } };
    retrieval: { keyword_raw: RetrievalScore; keyword: RetrievalScore; dense: RetrievalScore; hybrid: RetrievalScore };
    injection: { precision: number; recall: number };
  } | null;
  ml_metrics: Dict<unknown> | null;
  bench_results: Dict<unknown> | null;
};
export type LlmUsage = { purpose: string; provider: string; status: string; calls: number; cost_usd: number; p50_ms: number; p95_ms: number };
export type Drift = { status: string; features: Dict<number>; n_current: number; model_version: string };

export type AuditRow = { id: number; at: string; actor: string; action: string; entity: string; entity_id: string; data: Dict<unknown>; hash: string };
export type AuditVerify = { events: number; chain_valid: boolean; first_invalid_id: number | null };

export type LiveShipment = {
  shipment_ref: string; batch_no: string; carrier: string; destination: string; at_risk: boolean; series: Dict<Point[]>;
  forecast: { minutes: number; method: string; linear_baseline_minutes?: number; logger_id: string; last_c: number; last_ts: string } | null;
};
export type Live = { enabled: boolean; shipments: LiveShipment[] };

export type Doc = { id: string; title: string; kind: string; sku: string | null; allowed_roles: string[]; flags: Dict<unknown> | null; created_at: string; chars: number };
export type Profile = {
  id: string; sku: string; version: number; status: string; data: ProfileData | null;
  extraction: { complete: boolean; provider: string; abstained: string[]; rejected: unknown[] } & Dict<unknown>;
  created_by: string; approved_by: string | null; approved_at: string | null;
};
export type ExtractResult = { profile_id: string; version: number; provider: string; complete: boolean; abstained: string[]; rejected: unknown[] };
export type Source = { id: string; title: string; section: string; text: string };

export const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e));
