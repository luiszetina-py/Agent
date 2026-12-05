export type NodeStatus = "idle" | "running" | "passed" | "failed" | "retrying";

export interface ModalityObservation {
  modality: "text" | "image" | "audio";
  source_name: string;
  asset_url?: string | null;
  model_used: string;
  raw_content: string;
  extracted_entities: Array<Record<string, unknown>>;
  extracted_metrics: Record<string, unknown>;
  confidence: number;
  technical_summary: string;
  detected_language?: string | null;
  duration_sec?: number | null;
  latency_ms: number;
}

export interface CrossModalDiscrepancy {
  field: string;
  sources: string[];
  values: Record<string, unknown>;
  severity: "low" | "medium" | "high" | "critical";
  description: string;
}

export interface TestCaseResult {
  name: string;
  status: "PASS" | "FAIL" | "ERROR" | "SKIPPED";
  duration_ms: number;
  failure_message?: string | null;
}

export interface ExecutionResult {
  variant: string;
  passed: number;
  failed: number;
  errors: number;
  total: number;
  pass_rate: number;
  exit_code: number;
  duration_ms: number;
  tests: TestCaseResult[];
  stdout: string;
  stderr: string;
}

export interface ProceduralSkill {
  skill_id: string;
  title: string;
  failure_class: string;
  origin_domain: string;
  modalities_covered: string[];
  origin_traceback_excerpt: string;
  abstract_invariant: string;
  reusable_code_pattern: string;
  transferable_test_blueprint: string;
  structural_tags: string[];
  status: "VERIFIED" | "DRAFT";
  reused_in_domains: string[];
  created_at: string;
}

export interface CanonicalProblemSpec {
  domain_name: string;
  domain_summary: string;
  scarce_resource_name: string;
  resource_capacity_unit: string;
  demand_unit_variants: string[];
  entity_id_field: string;
  modalities_present: string[];
  observations: ModalityObservation[];
  discrepancies: CrossModalDiscrepancy[];
  structural_risks: string[];
  required_tags: string[];
  canonical_test_payloads: Record<string, unknown>;
}

export interface TransferPlanItem {
  skill_id: string;
  title: string;
  score: number;
  matched_tags: string[];
  rationale: string;
}

export interface ProvenanceLink {
  skill_id: string;
  skill_title: string;
  origin_domain: string;
  origin_evidence: string;
  origin_traceback: string;
  modalities_covered: string[];
  target_lines: number[];
  code_excerpts: string[];
  tests_fixed: string[];
}

export interface TransferReport {
  run_id: string;
  domain_name: string;
  canonical_spec: CanonicalProblemSpec;
  transfer_plan: TransferPlanItem[];
  baseline_result: ExecutionResult;
  evolved_result: ExecutionResult;
  baseline_code: string;
  evolved_code: string;
  test_code: string;
  provenance_map: ProvenanceLink[];
  kpis: {
    baseline_pass_rate: number;
    evolved_pass_rate: number;
    delta_pass_rate: number;
    invariants_protected: number;
    skills_reused: number;
    modalities_verified: string[];
    total_provenance_lines: number;
  };
  created_at: string;
}

export interface LearningSummary {
  run_id: string;
  domain_name: string;
  observations: ModalityObservation[];
  discrepancies: CrossModalDiscrepancy[];
  initial_execution: ExecutionResult;
  patched_execution: ExecutionResult;
  initial_code: string;
  patched_code: string;
  test_code: string;
  diagnoses: Array<Record<string, unknown>>;
  skills: ProceduralSkill[];
}

export interface GraphStreamEvent {
  event_type:
    | "run_started"
    | "node_started"
    | "node_completed"
    | "edge_taken"
    | "log"
    | "skill_saved"
    | "run_completed"
    | "run_error";
  graph: "learning" | "transfer";
  run_id: string;
  node?: string | null;
  status?: string | null;
  model_used?: string | null;
  latency_ms?: number | null;
  message: string;
  payload: Record<string, unknown>;
  timestamp: string;
}

export interface HealthInfo {
  status: string;
  service: string;
  models: {
    reasoning: string;
    vision_configured: string;
    vision_active: string;
    audio: string;
  };
  skills_count: number;
  runs_count: number;
}
