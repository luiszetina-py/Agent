from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ModalityObservation(BaseModel):
    modality: Literal["text", "image", "audio"]
    source_name: str
    asset_url: Optional[str] = None
    model_used: str
    raw_content: str
    extracted_entities: list[dict[str, Any]] = Field(default_factory=list)
    extracted_metrics: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)
    technical_summary: str = ""
    detected_language: Optional[str] = None
    duration_sec: Optional[float] = None
    latency_ms: float = 0.0


class CrossModalDiscrepancy(BaseModel):
    field: str = "metric"
    sources: list[str] = Field(default_factory=list)
    values: dict[str, Any] = Field(default_factory=dict)
    severity: Literal["low", "medium", "high", "critical"] = "high"
    description: str = ""

    @field_validator("sources", mode="before")
    @classmethod
    def _coerce_sources(cls, v: Any) -> list[str]:
        if isinstance(v, list):
            return [str(x) for x in v]
        if v is None:
            return []
        return [str(v)]

    @field_validator("values", mode="before")
    @classmethod
    def _coerce_values(cls, v: Any) -> dict[str, Any]:
        if isinstance(v, dict):
            return v
        if isinstance(v, list):
            return {f"source_{i + 1}": item for i, item in enumerate(v)}
        if v is None:
            return {}
        return {"value": v}

    @field_validator("severity", mode="before")
    @classmethod
    def _coerce_severity(cls, v: Any) -> str:
        s = str(v or "high").strip().lower()
        if s in ("low", "medium", "high", "critical"):
            return s
        if "crit" in s or "err" in s:
            return "critical"
        if "warn" in s or "med" in s:
            return "medium"
        return "high"


class TestCaseResult(BaseModel):
    name: str
    status: Literal["PASS", "FAIL", "ERROR", "SKIPPED"]
    duration_ms: float = 0.0
    failure_message: Optional[str] = None


class ExecutionResult(BaseModel):
    variant: str
    passed: int = 0
    failed: int = 0
    errors: int = 0
    total: int = 0
    pass_rate: float = 0.0
    exit_code: int = 1
    duration_ms: float = 0.0
    tests: list[TestCaseResult] = Field(default_factory=list)
    stdout: str = ""
    stderr: str = ""


class RootCauseDiagnosis(BaseModel):
    failure_class: str
    affected_tests: list[str] = Field(default_factory=list)
    root_cause: str
    modalities_involved: list[str] = Field(default_factory=list)
    traceback_excerpt: str = ""
    recommended_invariant: str


class ProceduralSkill(BaseModel):
    skill_id: str
    title: str
    failure_class: str
    origin_domain: str
    modalities_covered: list[str] = Field(default_factory=list)
    origin_traceback_excerpt: str = ""
    abstract_invariant: str
    reusable_code_pattern: str
    transferable_test_blueprint: str
    structural_tags: list[str] = Field(default_factory=list)
    status: Literal["VERIFIED", "DRAFT"] = "VERIFIED"
    reused_in_domains: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class InterfaceContract(BaseModel):
    resource_class_name: str = "ResourceUnit"
    manager_class_name: str = "SystemManager"
    register_method: str = "register_resource"
    ingest_method: str = "ingest_observation"
    allocate_method: str = "allocate"
    get_state_method: str = "get_resource_state"
    signature_notes: str = ""


class CanonicalProblemSpec(BaseModel):
    domain_name: str
    domain_summary: str
    scarce_resource_name: str
    resource_capacity_unit: str
    demand_unit_variants: list[str] = Field(default_factory=list)
    entity_id_field: str = "entity_id"
    modalities_present: list[str] = Field(default_factory=list)
    observations: list[ModalityObservation] = Field(default_factory=list)
    discrepancies: list[CrossModalDiscrepancy] = Field(default_factory=list)
    structural_risks: list[str] = Field(default_factory=list)
    required_tags: list[str] = Field(default_factory=list)
    interface_contract: InterfaceContract = Field(default_factory=InterfaceContract)
    canonical_test_payloads: dict[str, Any] = Field(default_factory=dict)


class TransferPlanItem(BaseModel):
    skill_id: str
    title: str
    score: float
    matched_tags: list[str] = Field(default_factory=list)
    rationale: str


class ProvenanceLink(BaseModel):
    skill_id: str
    skill_title: str
    origin_domain: str
    origin_evidence: str
    origin_traceback: str
    modalities_covered: list[str] = Field(default_factory=list)
    target_lines: list[int] = Field(default_factory=list)
    code_excerpts: list[str] = Field(default_factory=list)
    tests_fixed: list[str] = Field(default_factory=list)


class TransferReport(BaseModel):
    run_id: str
    domain_name: str
    canonical_spec: CanonicalProblemSpec
    transfer_plan: list[TransferPlanItem] = Field(default_factory=list)
    baseline_result: ExecutionResult
    evolved_result: ExecutionResult
    baseline_code: str
    evolved_code: str
    test_code: str
    provenance_map: list[ProvenanceLink] = Field(default_factory=list)
    kpis: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class GraphStreamEvent(BaseModel):
    event_type: Literal[
        "run_started",
        "node_started",
        "node_completed",
        "edge_taken",
        "log",
        "skill_saved",
        "run_completed",
        "run_error",
    ]
    graph: Literal["learning", "transfer"]
    run_id: str
    node: Optional[str] = None
    status: Optional[str] = None
    model_used: Optional[str] = None
    latency_ms: Optional[float] = None
    message: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=utc_now_iso)
