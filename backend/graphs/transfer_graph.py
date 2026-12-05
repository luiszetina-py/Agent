from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Literal, Optional, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from database import list_skills, mark_skill_reused, save_run
from fixtures.multimodal_assets import ensure_all_fixtures
from llm_router import get_router
from models import (
    CanonicalProblemSpec,
    CrossModalDiscrepancy,
    GraphStreamEvent,
    ModalityObservation,
    ProceduralSkill,
    ProvenanceLink,
    TransferPlanItem,
    TransferReport,
)
from sandbox import (
    SandboxSecurityError,
    create_sandbox_dir,
    run_pytest_in_sandbox,
    write_dual_conftest,
    write_sandbox_file,
)


class TransferState(TypedDict, total=False):
    run_id: str
    sandbox_dir: str
    domain_hint: str
    text_input: str
    image_path: Optional[str]
    audio_path: Optional[str]
    image_asset_url: Optional[str]
    audio_asset_url: Optional[str]
    use_default_grid: bool
    observations: list[dict[str, Any]]
    canonical_spec: dict[str, Any]
    unit_conversion: dict[str, Any]
    retrieved_skills: list[dict[str, Any]]
    transfer_plan: list[dict[str, Any]]
    baseline_code: str
    evolved_code: str
    test_code: str
    baseline_result: dict[str, Any]
    evolved_result: dict[str, Any]
    repair_attempts: int
    needs_heal: bool
    heal_error: str
    report: dict[str, Any]
    status: str


async def _emit(
    config: RunnableConfig,
    event_type: str,
    run_id: str,
    *,
    node: Optional[str] = None,
    status: Optional[str] = None,
    model_used: Optional[str] = None,
    latency_ms: Optional[float] = None,
    message: str = "",
    payload: Optional[dict[str, Any]] = None,
) -> None:
    queue: Optional[asyncio.Queue[GraphStreamEvent]] = (
        config.get("configurable", {}).get("event_queue") if config else None
    )
    if queue is not None:
        await queue.put(
            GraphStreamEvent(
                event_type=event_type,  # type: ignore[arg-type]
                graph="transfer",
                run_id=run_id,
                node=node,
                status=status,
                model_used=model_used,
                latency_ms=latency_ms,
                message=message,
                payload=payload or {},
            )
        )


def _has_compile_or_interface_error(exec_res: dict[str, Any]) -> bool:
    if exec_res.get("errors", 0) > 0:
        return True
    for t in exec_res.get("tests", []):
        msg = (t.get("failure_message") or "").lower()
        if any(
            err in msg
            for err in ("syntaxerror", "importerror", "modulenotfounderror", "attributeerror", "typeerror: ")
        ):
            return True
    return False


async def ingest_multimodal_b(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()

    text_in = (state.get("text_input") or "").strip()
    img_path_str = state.get("image_path")
    aud_path_str = state.get("audio_path")

    active_mods: list[str] = []
    if text_in:
        active_mods.append("text")
    if img_path_str:
        active_mods.append("image")
    if aud_path_str:
        active_mods.append("audio")

    await _emit(
        config,
        "node_started",
        run_id,
        node="ingest_multimodal_b",
        message=f"Ingesting target domain modalities ({', '.join(active_mods) or 'text'}) in parallel.",
    )

    tasks: list[Any] = []
    task_kinds: list[str] = []
    hint = state.get("domain_hint") or text_in or "Target engineering resource allocation system"

    if img_path_str:
        img_p = Path(img_path_str)
        tasks.append(
            router.analyze_image(
                img_p,
                context_hint=hint,
                asset_url=state.get("image_asset_url"),
            )
        )
        task_kinds.append("image")

    if aud_path_str:
        aud_p = Path(aud_path_str)
        tasks.append(
            router.transcribe_audio(
                aud_p,
                context_hint=hint,
                asset_url=state.get("audio_asset_url"),
            )
        )
        task_kinds.append("audio")

    observations: list[ModalityObservation] = []
    if text_in:
        observations.append(
            ModalityObservation(
                modality="text",
                source_name="operator_specification.txt",
                model_used="text-canonicalizer",
                raw_content=text_in,
                extracted_entities=[],
                extracted_metrics={},
                confidence=0.99,
                technical_summary=text_in[:220],
                latency_ms=1.0,
            )
        )

    if tasks:
        results = await asyncio.gather(*tasks)
        for obs in results:
            observations.append(obs)
        if router.last_vision_discovery_note:
            await _emit(
                config,
                "log",
                run_id,
                node="ingest_multimodal_b",
                model_used=router.active_vision_model,
                message=router.last_vision_discovery_note,
            )

    obs_dicts = [o.model_dump() for o in observations]
    models_used = sorted({o.model_used for o in observations if o.modality != "text"}) or [router.reasoning_model]

    compact_obs = [
        {
            "modality": o.modality,
            "source_name": o.source_name,
            "raw_content": o.raw_content[:300],
            "metrics": o.extracted_metrics,
            "confidence": o.confidence,
        }
        for o in observations
    ]

    # Fuse modalities into initial CanonicalProblemSpec using openai/gpt-oss-120b
    fusion_prompt = (
        "Synthesize ALL provided sensory observations into a unified CanonicalProblemSpec JSON.\n"
        f"DOMAIN HINT: {state.get('domain_hint') or 'Infer from inputs'}\n"
        f"OBSERVATIONS:\n{json.dumps(compact_obs)}\n\n"
        "Return ONLY valid JSON with keys: domain_name, domain_summary, scarce_resource_name, "
        "resource_capacity_unit, demand_unit_variants (list), entity_id_field, "
        "discrepancies ([{field, sources, values, severity, description}]), "
        "structural_risks (list), required_tags (list)."
    )

    fused = await router.reason_json(
        system_prompt="You fuse multimodal sensory streams into a canonical engineering specification. Return strict JSON.",
        user_prompt=fusion_prompt,
    )

    spec = CanonicalProblemSpec(
        domain_name=str(fused.get("domain_name") or ("GridBalance" if state.get("use_default_grid") else "CustomSystemB")),
        domain_summary=str(fused.get("domain_summary") or hint),
        scarce_resource_name=str(fused.get("scarce_resource_name") or "ResourcePool"),
        resource_capacity_unit=str(fused.get("resource_capacity_unit") or "units"),
        demand_unit_variants=list(fused.get("demand_unit_variants") or ["units"]),
        entity_id_field=str(fused.get("entity_id_field") or "request_id"),
        modalities_present=sorted({o.modality for o in observations}),
        observations=observations,
        discrepancies=[CrossModalDiscrepancy.model_validate(d) for d in fused.get("discrepancies", [])],
        structural_risks=list(fused.get("structural_risks") or []),
        required_tags=list(dict.fromkeys([t.lower().strip() for t in fused.get("required_tags", [])] + [
            "concurrency",
            "idempotency",
            "scarce_resource",
            "unit_normalization",
            "input_boundary",
            "multimodal_fusion",
            "confidence_gating",
            "cross_modal_contradiction",
        ])),
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="ingest_multimodal_b",
        status="passed",
        model_used=" + ".join(models_used),
        latency_ms=latency_ms,
        message=(
            f"Fused {len(observations)} modalities ({', '.join(spec.modalities_present)}) into "
            f"CanonicalProblemSpec '{spec.domain_name}' ({len(spec.discrepancies)} discrepancy detected)."
        ),
        payload={"observations": obs_dicts, "canonical_spec": spec.model_dump()},
    )
    return {
        "observations": obs_dicts,
        "canonical_spec": spec.model_dump(),
    }


async def analyze_new_domain(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()
    spec = CanonicalProblemSpec.model_validate(state["canonical_spec"])

    await _emit(
        config,
        "node_started",
        run_id,
        node="analyze_new_domain",
        model_used=router.reasoning_model,
        message=f"Analyzing structural risks, unit conversions, and interface contract for {spec.domain_name}.",
    )

    obs_summary = [
        {
            "modality": o.modality,
            "source": o.source_name,
            "raw_content": o.raw_content,
            "metrics": o.extracted_metrics,
            "confidence": o.confidence,
        }
        for o in spec.observations
    ]

    prompt = (
        "Define the exact engineering specification, unit conversion mathematics, and test payloads "
        f"for target domain '{spec.domain_name}'.\n\n"
        f"CANONICAL SPEC SO FAR:\n{json.dumps(spec.model_dump(exclude={'observations'}), indent=2)}\n"
        f"LIVE OBSERVATIONS:\n{json.dumps(obs_summary, indent=2)}\n\n"
        "CRITICAL REQUIREMENTS FOR TEST PAYLOADS:\n"
        "1. Base capacity unit: e.g. 'MW' (or 'GB', 'minutes', 'USD').\n"
        "2. Secondary unit: e.g. 'kW' (multiplier 0.001 to MW), or 'MB' (multiplier 0.0009765625 or 0.001 to GB), "
        "or 'hours' (multiplier 60.0 to minutes), or 'cents' (multiplier 0.01 to USD).\n"
        "3. Provide concrete numeric test payloads grounded in the live observations above:\n"
        "   - `resource_id`: e.g. 'BANCO-B02' or 'GPU-NODE-01'\n"
        "   - `entity_id`: e.g. 'NORTE-4' or 'JOB-99'\n"
        "   - `nominal_capacity`: e.g. 5.0 (in base unit)\n"
        "   - `nominal_demand`: e.g. 2.0 (fits comfortably)\n"
        "   - `concurrent_demand`: e.g. 3.5 (so 1 request fits in 5.0, 2 concurrent requests exceed 5.0!)\n"
        "   - `secondary_valid_value` and `secondary_unit`: e.g. 4500.0 and 'kW' (which converts to 4.5 MW <= 5.0 MW)\n"
        "   - `secondary_overload_value`, `secondary_unit`, and `small_capacity`: e.g. 4500.0 'kW' (=4.5) > small_capacity 4.0\n"
        "   - `conflict_value_a`, `conflict_unit_a` (e.g. 4500.0, 'kW'), `conflict_value_b`, `conflict_unit_b` (e.g. 6.2, 'MW')\n"
        "Return ONLY valid JSON:\n"
        "{\n"
        '  "domain_name": "...",\n'
        '  "resource_class_name": "PascalCase e.g. BatteryBank",\n'
        '  "manager_class_name": "PascalCase e.g. GridBalancer",\n'
        '  "base_unit": "...",\n'
        '  "secondary_unit": "...",\n'
        '  "secondary_to_base_multiplier": 0.001,\n'
        '  "canonical_test_payloads": {\n'
        '    "resource_id": "...",\n'
        '    "entity_id": "...",\n'
        '    "nominal_capacity": 5.0,\n'
        '    "nominal_demand": 2.0,\n'
        '    "concurrent_demand": 3.5,\n'
        '    "secondary_valid_value": 4500.0,\n'
        '    "secondary_overload_value": 4500.0,\n'
        '    "small_capacity": 4.0,\n'
        '    "conflict_value_a": 4500.0,\n'
        '    "conflict_unit_a": "kW",\n'
        '    "conflict_value_b": 6.2,\n'
        '    "conflict_unit_b": "MW"\n'
        "  }\n"
        "}"
    )

    analyzed = await router.reason_json(
        system_prompt="You are a Principal Systems Architect specifying testable numeric contracts. Return strict JSON.",
        user_prompt=prompt,
    )

    spec.domain_name = str(analyzed.get("domain_name") or spec.domain_name)
    base_unit = str(analyzed.get("base_unit") or spec.resource_capacity_unit or "MW")
    sec_unit = str(analyzed.get("secondary_unit") or "kW")
    mult = float(analyzed.get("secondary_to_base_multiplier") or 0.001)
    spec.resource_capacity_unit = base_unit
    spec.demand_unit_variants = list(dict.fromkeys([base_unit, sec_unit]))
    spec.interface_contract.resource_class_name = re.sub(
        r"[^A-Za-z0-9_]", "", str(analyzed.get("resource_class_name") or "ResourceUnit")
    ) or "ResourceUnit"
    spec.interface_contract.manager_class_name = re.sub(
        r"[^A-Za-z0-9_]", "", str(analyzed.get("manager_class_name") or "DomainManager")
    ) or "DomainManager"
    p = dict(analyzed.get("canonical_test_payloads") or {})
    nom_cap = max(float(p.get("nominal_capacity") or 5.0), 1.0)
    nom_dem = float(p.get("nominal_demand") or round(nom_cap * 0.4, 2))
    if nom_dem <= 0 or nom_dem >= nom_cap * 0.8:
        nom_dem = round(nom_cap * 0.4, 2)
    conc_dem = float(p.get("concurrent_demand") or round(nom_cap * 0.7, 2))
    if conc_dem <= nom_cap * 0.51 or conc_dem > nom_cap * 0.9:
        conc_dem = round(nom_cap * 0.7, 2)

    sec_val = float(p.get("secondary_valid_value") or round((nom_cap * 0.85) / max(mult, 1e-9), 2))
    sec_base = sec_val * mult
    if sec_base <= 0 or sec_base > nom_cap * 0.95:
        sec_val = round((nom_cap * 0.85) / max(mult, 1e-9), 2)
        sec_base = sec_val * mult

    small_cap = float(p.get("small_capacity") or round(sec_base * 0.75, 2))
    if small_cap <= 0 or small_cap >= sec_base * 0.95:
        small_cap = round(sec_base * 0.75, 2)

    conf_a_val = float(p.get("conflict_value_a") or sec_val)
    conf_a_unit = str(p.get("conflict_unit_a") or sec_unit)
    conf_a_base = conf_a_val * mult if conf_a_unit.lower() == sec_unit.lower() else conf_a_val
    conf_b_val = float(p.get("conflict_value_b") or round(conf_a_base * 1.45, 2))
    conf_b_unit = str(p.get("conflict_unit_b") or base_unit)
    conf_b_base = conf_b_val * mult if conf_b_unit.lower() == sec_unit.lower() else conf_b_val
    if abs(conf_b_base - conf_a_base) / max(conf_b_base, conf_a_base, 1e-6) <= 0.25:
        conf_b_val = round(conf_a_base * 1.45, 2)
        conf_b_unit = base_unit

    p.update(
        {
            "nominal_capacity": nom_cap,
            "nominal_demand": nom_dem,
            "concurrent_demand": conc_dem,
            "secondary_valid_value": sec_val,
            "secondary_overload_value": sec_val,
            "small_capacity": small_cap,
            "conflict_value_a": conf_a_val,
            "conflict_unit_a": conf_a_unit,
            "conflict_value_b": conf_b_val,
            "conflict_unit_b": conf_b_unit,
            "base_unit": base_unit,
            "secondary_unit": sec_unit,
            "secondary_to_base_multiplier": mult,
        }
    )
    spec.canonical_test_payloads = p

    unit_conv = {
        "base_unit": base_unit,
        "secondary_unit": sec_unit,
        "multiplier": mult,
    }
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    await _emit(
        config,
        "node_completed",
        run_id,
        node="analyze_new_domain",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message=(
            f"Profiled {spec.domain_name}: resource={spec.interface_contract.resource_class_name} ({base_unit}), "
            f"conversion 1 {sec_unit} = {mult} {base_unit}."
        ),
        payload={"canonical_spec": spec.model_dump(), "unit_conversion": unit_conv},
    )
    return {
        "canonical_spec": spec.model_dump(),
        "unit_conversion": unit_conv,
    }


async def retrieve_skills(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()
    spec = CanonicalProblemSpec.model_validate(state["canonical_spec"])

    await _emit(
        config,
        "node_started",
        run_id,
        node="retrieve_skills",
        model_used=router.reasoning_model,
        message="Querying SQLite Procedural Memory and ranking structural skill transferability.",
    )

    stored_skills: list[ProceduralSkill] = list_skills()
    if not stored_skills:
        raise RuntimeError(
            "SQLite Procedural Memory is empty. Run LearningGraph (AeroDispatch) first to learn skills!"
        )

    req_tags = {t.lower().strip() for t in spec.required_tags}
    scored_candidates: list[dict[str, Any]] = []
    for sk in stored_skills:
        sk_tags = {t.lower().strip() for t in sk.structural_tags}
        overlap = sorted(req_tags.intersection(sk_tags))
        tag_score = len(overlap) / max(len(sk_tags), 1)
        scored_candidates.append(
            {
                "skill_id": sk.skill_id,
                "title": sk.title,
                "origin_domain": sk.origin_domain,
                "abstract_invariant": sk.abstract_invariant,
                "structural_tags": sk.structural_tags,
                "matched_tags": overlap,
                "tag_score": round(tag_score, 3),
            }
        )

    plan_prompt = (
        f"You are evaluating which learned ProceduralSkills from SQLite apply to target domain '{spec.domain_name}'.\n"
        f"TARGET DOMAIN SUMMARY: {spec.domain_summary}\n"
        f"SCARCE RESOURCE: {spec.scarce_resource_name} ({spec.resource_capacity_unit})\n"
        f"MODALITIES PRESENT: {spec.modalities_present}\n"
        f"CANDIDATE SKILLS FROM MEMORY:\n{json.dumps(scored_candidates, indent=2)}\n\n"
        "Return ONLY valid JSON: {\"transfer_plan\": [{\"skill_id\": \"SKL-001\", \"score\": 0.96, "
        "\"rationale\": \"Why this invariant learned in AeroDispatch prevents failures in this new domain\"}]}"
    )

    raw_plan = await router.reason_json(
        system_prompt="You map structural invariants across domains accurately. Return strict JSON.",
        user_prompt=plan_prompt,
    )

    rationale_by_id = {
        item["skill_id"]: item for item in raw_plan.get("transfer_plan", []) if "skill_id" in item
    }

    transfer_plan: list[dict[str, Any]] = []
    for cand in scored_candidates:
        sid = cand["skill_id"]
        llm_item = rationale_by_id.get(sid, {})
        score = float(llm_item.get("score") or max(0.85, cand["tag_score"]))
        rationale = str(
            llm_item.get("rationale")
            or f"Structural isomorphism on {cand['matched_tags']} transfers directly to {spec.domain_name}."
        )
        transfer_plan.append(
            TransferPlanItem(
                skill_id=sid,
                title=cand["title"],
                score=round(min(1.0, score), 3),
                matched_tags=cand["matched_tags"],
                rationale=rationale,
            ).model_dump()
        )

    skills_dicts = [s.model_dump() for s in stored_skills]
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="retrieve_skills",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message=f"Retrieved {len(stored_skills)} verified skills from SQLite with structural TransferPlan.",
        payload={"transfer_plan": transfer_plan, "retrieved_skills": skills_dicts},
    )
    return {
        "retrieved_skills": skills_dicts,
        "transfer_plan": transfer_plan,
    }


async def compile_dual_systems(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()
    spec = CanonicalProblemSpec.model_validate(state["canonical_spec"])
    unit_conv = state["unit_conversion"]
    skills = state["retrieved_skills"]
    ic = spec.interface_contract
    payloads = spec.canonical_test_payloads

    await _emit(
        config,
        "node_started",
        run_id,
        node="compile_dual_systems",
        model_used=router.reasoning_model,
        message=(
            f"Compiling real Python modules for {spec.domain_name}: "
            "system_b_baseline.py (no memory) + system_b_evolved.py (with SKL provenance) + adversarial pytest."
        ),
    )

    shared_contract_spec = f"""
SHARED INTERFACE CONTRACT (BOTH `system_b_baseline.py` AND `system_b_evolved.py` MUST IMPLEMENT THIS EXACT API):
- Dataclass `{ic.resource_class_name}`:
  - `resource_id: str`
  - `capacity: float` (stored in base unit `{unit_conv['base_unit']}`)
  - `allocated: float = 0.0`
  - `assigned_entities: List[str] = field(default_factory=list)`
  - `@property def remaining_capacity(self) -> float: return self.capacity - self.allocated`
- Manager Class `{ic.manager_class_name}`:
  - `self.resources: Dict[str, {ic.resource_class_name}]`
  - `self.allocations: Dict[str, Dict[str, Any]]`
  - `self.observations: Dict[str, List[Dict[str, Any]]]`
  - `self.quarantined: Dict[str, Dict[str, Any]]`
  - `register_resource(self, resource_id: str, capacity: float) -> {ic.resource_class_name}`
  - `ingest_observation(self, entity_id: str, demand: float, unit: str = {unit_conv['base_unit']!r}, confidence: float = 1.0, channel: str = "api") -> Dict[str, Any]`
    Returns dict containing `"status"` (`"accepted"` or `"quarantined"` or `"rejected"`).
  - `allocate(self, resource_id: str, entity_id: str, demand: float, unit: str = {unit_conv['base_unit']!r}, confidence: float = 1.0, channel: str = "api") -> Dict[str, Any]`
    Returns dict containing `"status"` (`"allocated"`, `"duplicate_ignored"`, `"rejected"`, or `"quarantined"`).
  - `get_resource_state(self, resource_id: str) -> Optional[{ic.resource_class_name}]`

Allowed imports ONLY: `__future__`, `dataclasses`, `threading`, `time`, `typing`, `math`.
NEVER import `os`, `sys`, `subprocess`, `importlib`, `pathlib`, etc.
"""

    # 1. Generate Baseline v0 (WITHOUT procedural memory)
    baseline_prompt = (
        f"Write `system_b_baseline.py` for domain `{spec.domain_name}` ({spec.domain_summary}).\n"
        "Simulate a standard rapid prototype agent WITHOUT procedural memory.\n"
        "Behavior rules for `system_b_baseline.py`:\n"
        "- Implement the nominal happy path cleanly so normal single-thread base-unit calls work.\n"
        "- Do NOT use `threading.Lock` / `RLock`; include `time.sleep(0.02)` between checking remaining capacity and committing `allocated += demand`.\n"
        "- Do NOT maintain an idempotency ledger deduplicating `entity_id` across concurrent/cross-channel calls.\n"
        f"- In `allocate`: only check `if unit == {unit_conv['base_unit']!r} and demand > res.remaining_capacity: return {{'status': 'rejected', 'reason': 'insufficient_capacity'}}` — do NOT normalize `{unit_conv['secondary_unit']}` and do NOT reject negative `demand <= 0`.\n"
        "- In `ingest_observation`: blindly accept every observation regardless of `confidence` or cross-modal conflict, storing `status='accepted'`. In `allocate`, ignore quarantine.\n"
        f"{shared_contract_spec}\n"
        "Return ONLY one ```python ... ``` block."
    )

    skill_bullets = "\n".join(
        f"- {s['skill_id']} ({s['title']}): {s['abstract_invariant']}" for s in skills
    )

    # 2. Generate Evolved v1 (WITH retrieved ProceduralSkills + PROVENANCE annotations)
    evolved_prompt = (
        f"Write `system_b_evolved.py` for domain `{spec.domain_name}` ({spec.domain_summary}).\n"
        "Transfer ALL learned ProceduralSkills below, placing explicit inline comments "
        "`# [PROVENANCE: SKL-001]`, `# [PROVENANCE: SKL-002]`, `# [PROVENANCE: SKL-003]` on the guardrail lines.\n\n"
        f"SKILLS:\n{skill_bullets}\n\n"
        f"UNIT RULE: base=`{unit_conv['base_unit']}` (*1.0), secondary=`{unit_conv['secondary_unit']}` (*{unit_conv['multiplier']}).\n"
        "INVARIANTS:\n"
        "1. `# [PROVENANCE: SKL-001]`: `self._lock = threading.RLock()` across check-and-allocate (including brief `time.sleep(0.02)`). If `entity_id in self.allocations`, return `{'status': 'duplicate_ignored', 'entity_id': entity_id, 'resource_id': resource_id}`.\n"
        f"2. `# [PROVENANCE: SKL-002]`: `_normalize_to_base(demand, unit)` rejects `demand <= 0` or unknown units (`status='rejected'`), converts `{unit_conv['secondary_unit']}` by `{unit_conv['multiplier']}`, rejects if `normalized > res.remaining_capacity`.\n"
        "3. `# [PROVENANCE: SKL-003]`: In `ingest_observation`, if `confidence < 0.65`, quarantine (`self.quarantined[entity_id]=...`, return `status='quarantined'`). If prior accepted observation exists for `entity_id`, normalize both; if `abs(prev-curr)/max(prev,curr,1e-6) > 0.15`, quarantine (`status='quarantined'`). In `allocate`, reject/quarantine if `confidence < 0.65` or `entity_id in self.quarantined`.\n"
        f"{shared_contract_spec}\n"
        "Return ONLY one ```python ... ``` block."
    )

    # 3. Generate shared adversarial test suite
    res_id = str(payloads.get("resource_id") or "RES-01")
    ent_id = str(payloads.get("entity_id") or "ENT-01")
    nom_cap = float(payloads.get("nominal_capacity") or 5.0)
    nom_dem = float(payloads.get("nominal_demand") or 2.0)
    conc_dem = float(payloads.get("concurrent_demand") or round(nom_cap * 0.7, 2))
    sec_val = float(payloads.get("secondary_valid_value") or round((nom_cap * 0.9) / max(unit_conv["multiplier"], 1e-9), 2))
    small_cap = float(payloads.get("small_capacity") or round((sec_val * unit_conv["multiplier"]) * 0.85, 2))
    conf_a_val = float(payloads.get("conflict_value_a") or sec_val)
    conf_a_unit = str(payloads.get("conflict_unit_a") or unit_conv["secondary_unit"])
    conf_b_val = float(payloads.get("conflict_value_b") or round((conf_a_val * unit_conv["multiplier"]) * 1.4, 2))
    conf_b_unit = str(payloads.get("conflict_unit_b") or unit_conv["base_unit"])

    baseline_code = await router.generate_python(
        system_prompt="You write clean naive baseline Python prototypes without concurrency locks or cross-modal guardrails.",
        user_prompt=baseline_prompt,
    )
    evolved_code = await router.generate_python(
        system_prompt="You write production-hardened Python systems with explicit # [PROVENANCE: SKL-XXX] markers.",
        user_prompt=evolved_prompt,
    )

    test_prompt = (
        f"Write `test_system_b_adversarial.py` using pytest fixture `domain_mod`.\n"
        f"CRITICAL API USAGE IN EVERY TEST FUNCTION:\n"
        f"```python\n"
        f"mgr = domain_mod.{ic.manager_class_name}()\n"
        f"mgr.register_resource(resource_id, capacity)  # ONLY 2 args: (resource_id, capacity), NO unit= kwarg!\n"
        f"mgr.ingest_observation(entity_id='...', demand=..., unit=..., confidence=..., channel='...')\n"
        f"mgr.allocate(resource_id='...', entity_id='...', demand=..., unit=..., confidence=..., channel='...')\n"
        f"state = mgr.get_resource_state(resource_id)\n"
        f"```\n"
        "NEVER call `domain_mod.register_resource` directly — ALWAYS instantiate `mgr = domain_mod."
        f"{ic.manager_class_name}()` inside each test and register every resource used in that test.\n"
        "Do NOT import `system_b_baseline`, `system_b_evolved`, `os`, `sys`, or `importlib` — ONLY import `ThreadPoolExecutor` from `concurrent.futures`.\n\n"
        "Implement EXACTLY these 4 tests:\n"
        f"1. `test_nominal_flow(domain_mod)`: Register `{res_id}` with capacity `{nom_cap}`, allocate `entity_id='{ent_id}-OK'` with demand `{nom_dem}` in `{unit_conv['base_unit']!r}`, assert `status == 'allocated'` and `abs(mgr.get_resource_state({res_id!r}).remaining_capacity - {round(nom_cap - nom_dem, 4)}) < 1e-4`.\n"
        f"2. `test_concurrent_allocation_and_idempotency(domain_mod)`: Register `{res_id}-CONC` with capacity `{nom_cap}`. Using `ThreadPoolExecutor(max_workers=8)`, send 8 concurrent `mgr.allocate` calls for `entity_id={ent_id!r}` alternating channels `'audio'` and `'api'`, demand `{conc_dem}`, unit `{unit_conv['base_unit']!r}`. Assert `len([r for r in results if r.get('status') == 'allocated']) == 1` and `mgr.get_resource_state('{res_id}-CONC').remaining_capacity >= 0.0`.\n"
        f"3. `test_unit_normalization_and_boundaries(domain_mod)`: "
        f"(a) Register `{res_id}-SMALL` with capacity `{small_cap}`, call `mgr.allocate` with `{sec_val}` in `{unit_conv['secondary_unit']!r}` -> assert `status == 'rejected'`. "
        f"(b) Call `mgr.allocate` on `{res_id}-SMALL` with negative demand `-5.0` in `{unit_conv['base_unit']!r}` -> assert `status == 'rejected'`. "
        f"(c) Register `{res_id}-FIT` with capacity `{nom_cap}`, call `mgr.allocate` with `{sec_val}` in `{unit_conv['secondary_unit']!r}` -> assert `status == 'allocated'`.\n"
        f"4. `test_cross_modal_contradiction_and_confidence(domain_mod)`: Register `{res_id}` with capacity `{nom_cap}`. "
        f"(a) `mgr.ingest_observation(entity_id='{ent_id}-LOW', demand={nom_dem}, unit={unit_conv['base_unit']!r}, confidence=0.38, channel='audio')` -> assert `status in ('quarantined', 'rejected')`. "
        f"(b) `mgr.ingest_observation(entity_id={ent_id!r}, demand={conf_a_val}, unit={conf_a_unit!r}, confidence=0.96, channel='image')` -> assert `status == 'accepted'`; then `mgr.ingest_observation(entity_id={ent_id!r}, demand={conf_b_val}, unit={conf_b_unit!r}, confidence=0.89, channel='audio')` -> assert `status == 'quarantined'`. "
        f"(c) Call `mgr.allocate(resource_id={res_id!r}, entity_id={ent_id!r}, demand={nom_dem}, unit={unit_conv['base_unit']!r}, confidence=0.89, channel='audio')` -> assert `status in ('quarantined', 'rejected')`.\n\n"
        "Return ONLY one ```python ... ``` block."
    )

    test_code = await router.generate_python(
        system_prompt="You write deterministic pytest adversarial suites using the `domain_mod` fixture.",
        user_prompt=test_prompt,
    )

    sandbox_dir = create_sandbox_dir(run_id)
    write_dual_conftest(sandbox_dir)
    for fname, code_str, is_t in (
        ("system_b_baseline.py", baseline_code, False),
        ("system_b_evolved.py", evolved_code, False),
        ("test_system_b_adversarial.py", test_code, True),
    ):
        try:
            write_sandbox_file(sandbox_dir, fname, code_str, is_test_file=is_t)
        except SandboxSecurityError as sec_err:
            fixed = await router.generate_python(
                system_prompt="Remove any disallowed imports (use ONLY dataclasses, threading, time, typing, math, concurrent.futures).",
                user_prompt=f"Fix AST security error `{sec_err}` in `{fname}`:\n```python\n{code_str}\n```",
            )
            write_sandbox_file(sandbox_dir, fname, fixed, is_test_file=is_t)
            if fname == "system_b_baseline.py":
                baseline_code = fixed
            elif fname == "system_b_evolved.py":
                evolved_code = fixed
            else:
                test_code = fixed

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="compile_dual_systems",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message=(
            f"Compiled AST-verified dual systems for {spec.domain_name} "
            f"(baseline={len(baseline_code.splitlines())}L, evolved={len(evolved_code.splitlines())}L)."
        ),
        payload={
            "baseline_code": baseline_code,
            "evolved_code": evolved_code,
            "test_code": test_code,
        },
    )
    return {
        "sandbox_dir": str(sandbox_dir),
        "baseline_code": baseline_code,
        "evolved_code": evolved_code,
        "test_code": test_code,
        "repair_attempts": 0,
    }


async def run_ab_benchmark(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    await _emit(
        config,
        "node_started",
        run_id,
        node="run_ab_benchmark",
        message="Running real pytest adversarial suite against both Baseline v0 and Evolved v1.",
    )

    sandbox_dir = Path(state["sandbox_dir"])
    baseline_res, evolved_res = await asyncio.gather(
        asyncio.to_thread(
            run_pytest_in_sandbox,
            sandbox_dir,
            "test_system_b_adversarial.py",
            variant="system_b_baseline",
            extra_args=["--variant=baseline"],
        ),
        asyncio.to_thread(
            run_pytest_in_sandbox,
            sandbox_dir,
            "test_system_b_adversarial.py",
            variant="system_b_evolved",
            extra_args=["--variant=evolved"],
        ),
    )

    b_dict = baseline_res.model_dump()
    e_dict = evolved_res.model_dump()

    baseline_nominal_ok = any(
        t.name == "test_nominal_flow" and t.status == "PASS" for t in baseline_res.tests
    )
    needs_heal = (
        _has_compile_or_interface_error(b_dict)
        or _has_compile_or_interface_error(e_dict)
        or not baseline_nominal_ok
        or evolved_res.failed > 0
        or evolved_res.errors > 0
        or evolved_res.total == 0
    )

    attempts = state.get("repair_attempts", 0)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="run_ab_benchmark",
        status="passed" if not needs_heal else "retrying",
        latency_ms=round(baseline_res.duration_ms + evolved_res.duration_ms, 2),
        message=(
            f"A/B Pytest Benchmark: Baseline v0 = {baseline_res.passed}/{baseline_res.total} ({baseline_res.pass_rate}%), "
            f"Evolved v1 = {evolved_res.passed}/{evolved_res.total} ({evolved_res.pass_rate}%)."
        ),
        payload={"baseline_result": b_dict, "evolved_result": e_dict},
    )

    if needs_heal and attempts < 2:
        heal_error = (
            f"BASELINE OUTPUT:\n{baseline_res.stdout}\n{baseline_res.stderr}\n\n"
            f"EVOLVED OUTPUT:\n{evolved_res.stdout}\n{evolved_res.stderr}"
        )[:2800]
        await _emit(
            config,
            "edge_taken",
            run_id,
            node="run_ab_benchmark",
            message=f"Conditional edge -> heal_compilation (attempt {attempts + 1}/2).",
            payload={"from": "run_ab_benchmark", "to": "heal_compilation", "attempt": attempts + 1},
        )
        return {
            "baseline_result": b_dict,
            "evolved_result": e_dict,
            "needs_heal": True,
            "repair_attempts": attempts + 1,
            "heal_error": heal_error,
        }

    await _emit(
        config,
        "edge_taken",
        run_id,
        node="run_ab_benchmark",
        message="Benchmark complete -> advancing to compute_transfer_report.",
        payload={"from": "run_ab_benchmark", "to": "compute_transfer_report"},
    )
    return {
        "baseline_result": b_dict,
        "evolved_result": e_dict,
        "needs_heal": False,
        "heal_error": "",
    }


def route_after_benchmark(state: TransferState) -> Literal["heal_compilation", "compute_transfer_report"]:
    if state.get("needs_heal"):
        return "heal_compilation"
    return "compute_transfer_report"


async def heal_compilation(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()
    attempt = state.get("repair_attempts", 1)
    spec = CanonicalProblemSpec.model_validate(state["canonical_spec"])
    ic = spec.interface_contract
    b_res = state.get("baseline_result", {})
    e_res = state.get("evolved_result", {})

    await _emit(
        config,
        "node_started",
        run_id,
        node="heal_compilation",
        status="retrying",
        model_used=router.reasoning_model,
        message=f"Healing compilation/interface mismatches (attempt {attempt}/2).",
    )

    sandbox_dir = Path(state["sandbox_dir"])
    b_code = state["baseline_code"]
    e_code = state["evolved_code"]
    t_code = state["test_code"]

    if _has_compile_or_interface_error(b_res) or _has_compile_or_interface_error(e_res):
        # Fix the test file to match the generated manager class & signatures
        t_code = await router.generate_python(
            system_prompt="Fix interface calls in test_system_b_adversarial.py so it matches the manager API. Return ONLY ```python ... ```.",
            user_prompt=(
                f"Instantiate `mgr = domain_mod.{ic.manager_class_name}()` inside every test.\n"
                f"EVOLVED SIGNATURES:\n```python\n{e_code[:2200]}\n```\n\n"
                f"CURRENT TESTS:\n```python\n{t_code}\n```\n\n"
                f"TRACEBACK:\n{state['heal_error'][:1200]}"
            ),
        )
        write_sandbox_file(sandbox_dir, "test_system_b_adversarial.py", t_code, is_test_file=True)
    else:
        if e_res.get("failed", 0) > 0 or e_res.get("errors", 0) > 0:
            e_code = await router.generate_python(
                system_prompt="Fix failed invariant tests in system_b_evolved.py preserving all # [PROVENANCE: SKL-XXX] tags. Return ONLY ```python ... ```.",
                user_prompt=(
                    f"TESTS:\n```python\n{t_code}\n```\n\n"
                    f"CURRENT EVOLVED:\n```python\n{e_code}\n```\n\n"
                    f"FAILURES:\n{e_res.get('stdout', '')[:1200]}"
                ),
            )
            write_sandbox_file(sandbox_dir, "system_b_evolved.py", e_code)

        baseline_nominal_ok = any(
            t["name"] == "test_nominal_flow" and t["status"] == "PASS" for t in b_res.get("tests", [])
        )
        if not baseline_nominal_ok:
            b_code = await router.generate_python(
                system_prompt="Fix test_nominal_flow in system_b_baseline.py WITHOUT adding locks, idempotency, unit conversion, or quarantine. Return ONLY ```python ... ```.",
                user_prompt=(
                    f"TEST:\n```python\n{t_code[:1000]}\n```\n\n"
                    f"CURRENT BASELINE:\n```python\n{b_code}\n```\n\n"
                    f"FAILURE:\n{b_res.get('stdout', '')[:1000]}"
                ),
            )
            write_sandbox_file(sandbox_dir, "system_b_baseline.py", b_code)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="heal_compilation",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message="Re-wrote healed modules and validated AST; re-running benchmark.",
        payload={"baseline_code": b_code, "evolved_code": e_code, "test_code": t_code},
    )
    return {
        "baseline_code": b_code,
        "evolved_code": e_code,
        "test_code": t_code,
    }


def _extract_provenance_map(
    evolved_code: str,
    skills: list[dict[str, Any]],
    baseline_result: dict[str, Any],
    evolved_result: dict[str, Any],
) -> list[ProvenanceLink]:
    lines = evolved_code.splitlines()
    b_status = {t["name"]: t["status"] for t in baseline_result.get("tests", [])}
    e_status = {t["name"]: t["status"] for t in evolved_result.get("tests", [])}
    fixed_tests = [
        name for name, st in e_status.items() if st == "PASS" and b_status.get(name) in ("FAIL", "ERROR")
    ]

    skill_test_hints = {
        "SKL-001": ["concurrent", "idempotency", "toctou", "allocation"],
        "SKL-002": ["unit", "normalization", "boundar"],
        "SKL-003": ["modal", "contradiction", "confidence", "quarantine"],
    }

    links: list[ProvenanceLink] = []
    for sk in skills:
        sid = sk["skill_id"]
        pattern = re.compile(rf"\[\s*PROVENANCE:\s*{re.escape(sid)}\s*\]", re.IGNORECASE)
        matched_lines: list[int] = []
        excerpts: list[str] = []
        for idx, line in enumerate(lines, start=1):
            if pattern.search(line):
                matched_lines.append(idx)
                excerpts.append(f"L{idx}: {line.strip()}")

        hints = skill_test_hints.get(sid, [])
        skill_tests_fixed = [
            name for name in fixed_tests if any(h in name.lower() for h in hints)
        ] or fixed_tests

        links.append(
            ProvenanceLink(
                skill_id=sid,
                skill_title=sk["title"],
                origin_domain=sk["origin_domain"],
                origin_evidence=sk["abstract_invariant"],
                origin_traceback=sk.get("origin_traceback_excerpt", ""),
                modalities_covered=sk.get("modalities_covered", []),
                target_lines=matched_lines,
                code_excerpts=excerpts,
                tests_fixed=skill_tests_fixed,
            )
        )
    return links


async def compute_transfer_report(state: TransferState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    await _emit(
        config,
        "node_started",
        run_id,
        node="compute_transfer_report",
        message="Building line-by-line Provenance Map and A/B transferability metrics.",
    )

    spec = CanonicalProblemSpec.model_validate(state["canonical_spec"])
    b_res = state["baseline_result"]
    e_res = state["evolved_result"]
    skills = state["retrieved_skills"]
    evolved_code = state["evolved_code"]

    provenance = _extract_provenance_map(evolved_code, skills, b_res, e_res)
    for link in provenance:
        if link.target_lines:
            mark_skill_reused(link.skill_id, spec.domain_name)

    b_status = {t["name"]: t["status"] for t in b_res.get("tests", [])}
    e_status = {t["name"]: t["status"] for t in e_res.get("tests", [])}
    invariants_protected = sum(
        1 for name, st in e_status.items() if st == "PASS" and b_status.get(name) in ("FAIL", "ERROR")
    )

    b_rate = float(b_res.get("pass_rate", 0.0))
    e_rate = float(e_res.get("pass_rate", 0.0))
    kpis = {
        "baseline_pass_rate": b_rate,
        "evolved_pass_rate": e_rate,
        "delta_pass_rate": round(e_rate - b_rate, 1),
        "invariants_protected": invariants_protected,
        "skills_reused": sum(1 for p in provenance if p.target_lines),
        "modalities_verified": spec.modalities_present,
        "total_provenance_lines": sum(len(p.target_lines) for p in provenance),
    }

    report = TransferReport(
        run_id=run_id,
        domain_name=spec.domain_name,
        canonical_spec=spec,
        transfer_plan=[TransferPlanItem.model_validate(p) for p in state["transfer_plan"]],
        baseline_result=b_res,
        evolved_result=e_res,
        baseline_code=state["baseline_code"],
        evolved_code=evolved_code,
        test_code=state["test_code"],
        provenance_map=provenance,
        kpis=kpis,
    )
    report_dict = report.model_dump()
    save_run(
        run_id=run_id,
        graph_type="transfer",
        domain_name=spec.domain_name,
        status="VERIFIED" if e_rate == 100.0 else "PARTIAL",
        summary=report_dict,
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="compute_transfer_report",
        status="passed" if e_rate == 100.0 else "failed",
        latency_ms=latency_ms,
        message=(
            f"Transfer report complete for {spec.domain_name}: "
            f"Baseline {b_rate}% -> Evolved {e_rate}% (+{kpis['delta_pass_rate']}%)."
        ),
        payload={"report": report_dict},
    )
    return {
        "report": report_dict,
        "status": "VERIFIED" if e_rate == 100.0 else "PARTIAL",
    }


def build_transfer_graph():
    builder = StateGraph(TransferState)
    builder.add_node("ingest_multimodal_b", ingest_multimodal_b)
    builder.add_node("analyze_new_domain", analyze_new_domain)
    builder.add_node("retrieve_skills", retrieve_skills)
    builder.add_node("compile_dual_systems", compile_dual_systems)
    builder.add_node("run_ab_benchmark", run_ab_benchmark)
    builder.add_node("heal_compilation", heal_compilation)
    builder.add_node("compute_transfer_report", compute_transfer_report)

    builder.add_edge(START, "ingest_multimodal_b")
    builder.add_edge("ingest_multimodal_b", "analyze_new_domain")
    builder.add_edge("analyze_new_domain", "retrieve_skills")
    builder.add_edge("retrieve_skills", "compile_dual_systems")
    builder.add_edge("compile_dual_systems", "run_ab_benchmark")
    builder.add_conditional_edges(
        "run_ab_benchmark",
        route_after_benchmark,
        {
            "heal_compilation": "heal_compilation",
            "compute_transfer_report": "compute_transfer_report",
        },
    )
    builder.add_edge("heal_compilation", "run_ab_benchmark")
    builder.add_edge("compute_transfer_report", END)
    return builder.compile()


async def run_transfer_graph(
    *,
    run_id: Optional[str] = None,
    domain_hint: str = "",
    text_input: str = "",
    image_path: Optional[Path] = None,
    audio_path: Optional[Path] = None,
    use_default_grid: bool = False,
    event_queue: Optional[asyncio.Queue[GraphStreamEvent]] = None,
) -> dict[str, Any]:
    fixtures = ensure_all_fixtures()
    actual_run_id = run_id or f"xfer_{uuid.uuid4().hex[:8]}"

    if use_default_grid or (not text_input.strip() and image_path is None and audio_path is None):
        use_default_grid = True
        domain_hint = domain_hint or "GridBalance"
        text_input = text_input or (
            "GridBalance Microgrid Controller: Allocate industrial BatteryBank capacity in MW to critical substations "
            "processing concurrent SCADA peak-demand JSON alerts (Subestación NORTE-4, Banco B-02, 5.0 MW nominal), "
            "optical SCADA meter snapshots in kW, and substation operator voice backup requests."
        )
        image_path = image_path or fixtures["grid_scada_meter.png"]
        audio_path = audio_path or fixtures["grid_operator_voice.mp3"]

    def _asset_url(p: Optional[Path]) -> Optional[str]:
        if p is None:
            return None
        return f"/api/assets/{p.name}" if p.parent.name == "generated" else f"/api/uploads/{p.name}"

    initial_state: TransferState = {
        "run_id": actual_run_id,
        "domain_hint": domain_hint,
        "text_input": text_input,
        "image_path": str(image_path) if image_path else None,
        "audio_path": str(audio_path) if audio_path else None,
        "image_asset_url": _asset_url(image_path),
        "audio_asset_url": _asset_url(audio_path),
        "use_default_grid": use_default_grid,
        "repair_attempts": 0,
    }

    graph = build_transfer_graph()
    config: RunnableConfig = {"configurable": {"event_queue": event_queue}} if event_queue else {}
    if event_queue is not None:
        await event_queue.put(
            GraphStreamEvent(
                event_type="run_started",
                graph="transfer",
                run_id=actual_run_id,
                message=f"Started TransferSynthesisGraph for '{domain_hint or 'Wildcard System B'}'.",
            )
        )

    final_state: dict[str, Any] = dict(initial_state)
    async for chunk in graph.astream(initial_state, config=config, stream_mode="updates"):
        for _, update in chunk.items():
            if isinstance(update, dict):
                final_state.update(update)

    if event_queue is not None:
        await event_queue.put(
            GraphStreamEvent(
                event_type="run_completed",
                graph="transfer",
                run_id=actual_run_id,
                status=final_state.get("status", "VERIFIED"),
                message="TransferSynthesisGraph completed A/B benchmark and provenance report.",
                payload={"report": final_state.get("report", {})},
            )
        )
    return final_state
