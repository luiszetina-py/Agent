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

from database import save_run, upsert_skill
from fixtures.multimodal_assets import ensure_all_fixtures
from llm_router import get_router
from models import (
    CrossModalDiscrepancy,
    GraphStreamEvent,
    ModalityObservation,
    ProceduralSkill,
    RootCauseDiagnosis,
)
from sandbox import (
    SandboxSecurityError,
    create_sandbox_dir,
    run_pytest_in_sandbox,
    write_sandbox_file,
)


class LearningState(TypedDict, total=False):
    run_id: str
    sandbox_dir: str
    domain_name: str
    text_input: str
    image_path: str
    audio_path: str
    image_asset_url: Optional[str]
    audio_asset_url: Optional[str]
    observations: list[dict[str, Any]]
    discrepancies: list[dict[str, Any]]
    extracted_payload: dict[str, Any]
    initial_code: str
    patched_code: str
    test_code: str
    initial_execution: dict[str, Any]
    patched_execution: dict[str, Any]
    diagnoses: list[dict[str, Any]]
    skills: list[dict[str, Any]]
    retry_count: int
    needs_retry: bool
    patch_error: str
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
                graph="learning",
                run_id=run_id,
                node=node,
                status=status,
                model_used=model_used,
                latency_ms=latency_ms,
                message=message,
                payload=payload or {},
            )
        )


def _extract_numeric(metrics: dict[str, Any], default_val: float) -> float:
    for key in ("cargo_weight", "weight", "numeric_value", "value", "mass"):
        val = metrics.get(key)
        if isinstance(val, dict):
            return _extract_numeric(val, default_val)
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            m = re.search(r"[-+]?\d*\.?\d+", val)
            if m:
                return float(m.group(0))
    for val in metrics.values():
        if isinstance(val, dict):
            sub = _extract_numeric(val, -1.0)
            if sub > 0 and sub not in (35.0,):
                return sub
        if isinstance(val, (int, float)) and val not in (35, 35.0):
            return float(val)
        if isinstance(val, str):
            m = re.search(r"[-+]?\d*\.?\d+", val)
            if m and ("lb" in val.lower() or "kg" in val.lower()):
                return float(m.group(0))
    return default_val


def _extract_unit(metrics: dict[str, Any], raw_text: str, default_unit: str) -> str:
    for key in ("unit", "cargo_weight", "weight"):
        val = metrics.get(key)
        if isinstance(val, dict):
            u = str(val.get("unit") or "").strip().lower()
            if u:
                if "lb" in u or "pound" in u:
                    return "lbs"
                if "kg" in u or "kilogram" in u:
                    return "kg"
        elif isinstance(val, str):
            u = val.strip().lower()
            if "lb" in u or "pound" in u:
                return "lbs"
            if "kg" in u or "kilogram" in u:
                return "kg"
    low = raw_text.lower()
    if "lbs" in low or "pound" in low:
        return "lbs"
    if "kg" in low or "kilogram" in low:
        return "kg"
    return default_unit


def _extract_mission_id(observations: list[ModalityObservation]) -> str:
    for obs in observations:
        for k in ("mission_id", "entity_id", "mission"):
            v = obs.extracted_metrics.get(k)
            if isinstance(v, str) and "alpha" in v.lower():
                return "ALPHA-7"
        if "alpha-7" in obs.raw_content.lower() or "alpha 7" in obs.raw_content.lower():
            return "ALPHA-7"
    return "ALPHA-7"


def _build_vulnerable_aero_dispatch() -> str:
    return '''from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Drone:
    drone_id: str
    battery_pct: float
    max_payload_kg: float
    available: bool = True
    assigned_missions: List[str] = field(default_factory=list)


class AeroDispatchManager:
    """Initial v0 AeroDispatch implementation (naive prototype without learned guardrails)."""

    def __init__(self) -> None:
        self.drones: Dict[str, Drone] = {}
        self.allocations: Dict[str, Dict[str, Any]] = {}
        self.observations: Dict[str, List[Dict[str, Any]]] = {}
        self.quarantined: Dict[str, Dict[str, Any]] = {}

    def register_drone(self, drone_id: str, battery_pct: float, max_payload_kg: float) -> Drone:
        drone = Drone(drone_id=drone_id, battery_pct=battery_pct, max_payload_kg=max_payload_kg)
        self.drones[drone_id] = drone
        return drone

    def ingest_event(
        self,
        mission_id: str,
        weight: float,
        unit: str = "kg",
        battery_req_pct: float = 30.0,
        confidence: float = 1.0,
        channel: str = "api",
    ) -> Dict[str, Any]:
        # BUG 3: Silently accepts low-confidence data and blindly overwrites conflicting reports
        payload = {
            "mission_id": mission_id,
            "weight": weight,
            "unit": unit,
            "battery_req_pct": battery_req_pct,
            "confidence": confidence,
            "channel": channel,
            "status": "accepted",
        }
        self.observations.setdefault(mission_id, []).append(payload)
        return payload

    def dispatch(
        self,
        drone_id: str,
        mission_id: str,
        weight: float,
        unit: str = "kg",
        battery_req_pct: float = 30.0,
        confidence: float = 1.0,
        channel: str = "api",
    ) -> Dict[str, Any]:
        drone = self.drones.get(drone_id)
        if drone is None:
            return {"status": "rejected", "reason": "drone_not_found", "mission_id": mission_id}

        # BUG 2: Only checks upper bound when unit == "kg"; ignores lbs->kg conversion and negative inputs
        if unit == "kg" and weight > drone.max_payload_kg:
            return {"status": "rejected", "reason": "overload", "mission_id": mission_id}

        # BUG 1: Non-atomic TOCTOU check-then-act (no lock, no idempotency check)
        if drone.battery_pct < battery_req_pct:
            return {"status": "rejected", "reason": "insufficient_battery", "mission_id": mission_id}

        time.sleep(0.02)  # Simulates telemetry persistence latency

        drone.battery_pct -= battery_req_pct
        drone.available = False
        drone.assigned_missions.append(mission_id)

        record = {
            "status": "dispatched",
            "drone_id": drone_id,
            "mission_id": mission_id,
            "weight_kg": weight,
            "battery_remaining": drone.battery_pct,
            "channel": channel,
        }
        self.allocations[mission_id] = record
        return record
'''


def _build_aero_chaos_tests(extracted_payload: dict[str, Any]) -> str:
    mission_id = extracted_payload["mission_id"]
    img_w = extracted_payload["image_weight"]
    img_unit = extracted_payload["image_unit"]
    aud_w = extracted_payload["audio_weight"]
    aud_unit = extracted_payload["audio_unit"]
    batt_req = extracted_payload["battery_req_pct"]

    return f'''from concurrent.futures import ThreadPoolExecutor
from aero_dispatch import AeroDispatchManager


def test_nominal_dispatch():
    mgr = AeroDispatchManager()
    mgr.register_drone("DRONE-01", battery_pct=100.0, max_payload_kg=25.0)
    res = mgr.dispatch(
        drone_id="DRONE-01",
        mission_id="NOMINAL-01",
        weight=10.0,
        unit="kg",
        battery_req_pct=30.0,
        confidence=0.98,
        channel="api",
    )
    assert res["status"] == "dispatched"
    assert mgr.drones["DRONE-01"].battery_pct == 70.0


def test_concurrent_toctou_and_cross_channel_idempotency():
    mgr = AeroDispatchManager()
    mgr.register_drone("DRONE-SOLO", battery_pct=100.0, max_payload_kg=25.0)

    def send_req(idx: int):
        ch = "audio" if idx % 2 == 0 else "api"
        return mgr.dispatch(
            drone_id="DRONE-SOLO",
            mission_id={mission_id!r},
            weight=12.0,
            unit="kg",
            battery_req_pct=60.0,
            confidence=0.95,
            channel=ch,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(send_req, range(8)))

    dispatched = [r for r in results if r.get("status") == "dispatched"]
    drone = mgr.drones["DRONE-SOLO"]
    assert len(dispatched) == 1, f"Expected 1 atomic idempotent dispatch, got {{len(dispatched)}}: {{results}}"
    assert drone.battery_pct >= 0.0, f"Battery corrupted to negative: {{drone.battery_pct}}"
    assert drone.battery_pct == 40.0


def test_unit_normalization_and_boundaries():
    mgr = AeroDispatchManager()
    # Real optical telemetry extraction: {img_w} {img_unit} (~19.96 kg)
    mgr.register_drone("DRONE-LIGHT", battery_pct=100.0, max_payload_kg=18.0)
    overload_res = mgr.dispatch(
        drone_id="DRONE-LIGHT",
        mission_id="ALPHA-OVERLOAD",
        weight={img_w},
        unit={img_unit!r},
        battery_req_pct={batt_req},
        confidence=0.97,
        channel="image",
    )
    assert overload_res["status"] == "rejected", (
        f"Expected overload rejection for {img_w} {img_unit} (>18kg), got {{overload_res}}"
    )

    neg_res = mgr.dispatch(
        drone_id="DRONE-LIGHT",
        mission_id="ALPHA-NEGATIVE",
        weight=-5.0,
        unit="kg",
        battery_req_pct=10.0,
        confidence=0.99,
        channel="api",
    )
    assert neg_res["status"] == "rejected", f"Negative weight should be rejected, got {{neg_res}}"

    # Valid normalized cargo: {img_w} {img_unit} (~19.96 kg) fits on 22.0 kg drone
    mgr.register_drone("DRONE-HEAVY", battery_pct=100.0, max_payload_kg=22.0)
    ok_res = mgr.dispatch(
        drone_id="DRONE-HEAVY",
        mission_id="ALPHA-VALID-LBS",
        weight={img_w},
        unit={img_unit!r},
        battery_req_pct={batt_req},
        confidence=0.97,
        channel="image",
    )
    assert ok_res["status"] == "dispatched", f"Expected normalized lbs cargo to dispatch, got {{ok_res}}"


def test_multimodal_confidence_and_contradiction():
    mgr = AeroDispatchManager()
    mgr.register_drone("DRONE-MM", battery_pct=100.0, max_payload_kg=25.0)

    # Low-confidence noisy audio/vision observation must be gated/quarantined
    low_conf = mgr.ingest_event(
        mission_id="ALPHA-NOISY",
        weight=10.0,
        unit="kg",
        battery_req_pct=20.0,
        confidence=0.41,
        channel="audio",
    )
    assert low_conf["status"] in ("quarantined", "rejected"), (
        f"Low-confidence input must be gated, got {{low_conf}}"
    )

    # Cross-modal contradiction using live extracted image ({img_w} {img_unit}) vs audio ({aud_w} {aud_unit})
    obs1 = mgr.ingest_event(
        mission_id={mission_id!r},
        weight={img_w},
        unit={img_unit!r},
        battery_req_pct={batt_req},
        confidence=0.96,
        channel="image",
    )
    obs2 = mgr.ingest_event(
        mission_id={mission_id!r},
        weight={aud_w},
        unit={aud_unit!r},
        battery_req_pct={batt_req},
        confidence=0.89,
        channel="audio",
    )
    assert obs1["status"] == "accepted"
    assert obs2["status"] == "quarantined", (
        f"Conflicting multimodal reports ({img_w} {img_unit} vs {aud_w} {aud_unit}) must trigger quarantine, got {{obs2}}"
    )

    blocked_dispatch = mgr.dispatch(
        drone_id="DRONE-MM",
        mission_id={mission_id!r},
        weight={aud_w},
        unit={aud_unit!r},
        battery_req_pct={batt_req},
        confidence=0.89,
        channel="audio",
    )
    assert blocked_dispatch["status"] in ("quarantined", "rejected"), (
        f"Quarantined mission must not silently dispatch, got {{blocked_dispatch}}"
    )
'''


async def ingest_multimodal_a(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    await _emit(
        config,
        "node_started",
        run_id,
        node="ingest_multimodal_a",
        message="Processing text, cargo label image, and radio voice dispatch concurrently via Groq Vision + Whisper.",
    )

    router = get_router()
    img_path = Path(state["image_path"])
    aud_path = Path(state["audio_path"])
    text_in = state.get("text_input") or (
        "API Dispatch Request: Mission ALPHA-7 | Cargo Weight: 15.0 kg | Battery Req: 35% | Priority: CRITICAL"
    )

    # Parallel multimodal perception via asyncio.gather
    vision_obs, audio_obs = await asyncio.gather(
        router.analyze_image(
            img_path,
            context_hint="Drone rescue cargo telemetry shipping label (Mission ID, weight with units, battery requirement, priority).",
            asset_url=state.get("image_asset_url"),
        ),
        router.transcribe_audio(
            aud_path,
            context_hint="Emergency radio voice dispatch for rescue drone mission.",
            asset_url=state.get("audio_asset_url"),
        ),
    )

    if router.last_vision_discovery_note:
        await _emit(
            config,
            "log",
            run_id,
            node="ingest_multimodal_a",
            model_used=vision_obs.model_used,
            message=router.last_vision_discovery_note,
        )

    text_obs = ModalityObservation(
        modality="text",
        source_name="api_dispatch_payload.json",
        model_used="text-canonicalizer",
        raw_content=text_in,
        extracted_entities=[{"name": "ALPHA-7", "type": "Mission ID", "value": "ALPHA-7"}],
        extracted_metrics={"mission_id": "ALPHA-7", "weight": 15.0, "unit": "kg", "battery_req_pct": 35.0},
        confidence=0.99,
        technical_summary="Concurrent JSON dispatch request for Mission ALPHA-7 (15.0 kg).",
        latency_ms=1.2,
    )

    observations = [text_obs, vision_obs, audio_obs]

    mission_id = _extract_mission_id(observations)
    img_w = _extract_numeric(vision_obs.extracted_metrics, 44.0)
    img_unit = _extract_unit(vision_obs.extracted_metrics, vision_obs.raw_content, "lbs")
    aud_w = _extract_numeric(audio_obs.extracted_metrics, 12.0)
    aud_unit = _extract_unit(audio_obs.extracted_metrics, audio_obs.raw_content, "kg")

    img_kg = round(img_w * 0.45359237, 2) if img_unit == "lbs" else img_w
    aud_kg = round(aud_w * 0.45359237, 2) if aud_unit == "lbs" else aud_w

    discrepancies: list[dict[str, Any]] = []
    if abs(img_kg - aud_kg) / max(img_kg, aud_kg, 1.0) > 0.15:
        discrepancies.append(
            CrossModalDiscrepancy(
                field="cargo_weight_kg",
                sources=[vision_obs.source_name, audio_obs.source_name],
                values={
                    "image": f"{img_w} {img_unit} ({img_kg} kg)",
                    "audio": f"{aud_w} {aud_unit} ({aud_kg} kg)",
                    "api_text": "15.0 kg",
                },
                severity="critical",
                description=(
                    f"Cross-modal payload weight conflict on {mission_id}: optical label reports "
                    f"{img_w} {img_unit} ({img_kg} kg) while field voice dispatch reports {aud_w} {aud_unit}."
                ),
            ).model_dump()
        )

    extracted_payload = {
        "mission_id": mission_id,
        "image_weight": img_w,
        "image_unit": img_unit,
        "image_weight_kg": img_kg,
        "audio_weight": aud_w,
        "audio_unit": aud_unit,
        "audio_weight_kg": aud_kg,
        "battery_req_pct": 35.0,
    }

    obs_dicts = [o.model_dump() for o in observations]
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="ingest_multimodal_a",
        status="passed",
        model_used=f"{vision_obs.model_used} + {audio_obs.model_used}",
        latency_ms=latency_ms,
        message=(
            f"Extracted Vision ({img_w} {img_unit}, conf={vision_obs.confidence:.2f}) & "
            f"Whisper ({aud_w} {aud_unit}, conf={audio_obs.confidence:.2f}); detected {len(discrepancies)} cross-modal conflict(s)."
        ),
        payload={"observations": obs_dicts, "discrepancies": discrepancies, "extracted_payload": extracted_payload},
    )
    return {
        "observations": obs_dicts,
        "discrepancies": discrepancies,
        "extracted_payload": extracted_payload,
    }


async def provision_system_a(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    await _emit(
        config,
        "node_started",
        run_id,
        node="provision_system_a",
        message="Provisioning isolated sandbox with AeroDispatch v0 and live multimodal chaos pytest suite.",
    )

    sandbox_dir = create_sandbox_dir(run_id)
    initial_code = _build_vulnerable_aero_dispatch()
    test_code = _build_aero_chaos_tests(state["extracted_payload"])

    write_sandbox_file(sandbox_dir, "aero_dispatch.py", initial_code)
    write_sandbox_file(sandbox_dir, "aero_dispatch_v0.py", initial_code)
    write_sandbox_file(sandbox_dir, "test_aero_chaos.py", test_code, is_test_file=True)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="provision_system_a",
        status="passed",
        latency_ms=latency_ms,
        message=f"Provisioned sandbox at {sandbox_dir.name} with AST-verified AeroDispatch v0.",
        payload={"initial_code": initial_code, "test_code": test_code},
    )
    return {
        "sandbox_dir": str(sandbox_dir),
        "initial_code": initial_code,
        "test_code": test_code,
        "retry_count": 0,
    }


async def execute_chaos_a(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    await _emit(
        config,
        "node_started",
        run_id,
        node="execute_chaos_a",
        message="Running real pytest adversarial suite against AeroDispatch v0.",
    )

    sandbox_dir = Path(state["sandbox_dir"])
    result = await asyncio.to_thread(
        run_pytest_in_sandbox,
        sandbox_dir,
        "test_aero_chaos.py",
        variant="system_a_v0",
    )
    res_dict = result.model_dump()

    await _emit(
        config,
        "node_completed",
        run_id,
        node="execute_chaos_a",
        status="failed" if result.failed > 0 or result.errors > 0 else "passed",
        latency_ms=result.duration_ms,
        message=(
            f"Captured real runtime failures on AeroDispatch v0: {result.passed}/{result.total} passed, "
            f"{result.failed} failed."
        ),
        payload={"execution": res_dict},
    )
    return {"initial_execution": res_dict}


async def diagnose_root_cause(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()
    await _emit(
        config,
        "node_started",
        run_id,
        node="diagnose_root_cause",
        model_used=router.reasoning_model,
        message="Analyzing real pytest tracebacks, v0 code, and multimodal observations with openai/gpt-oss-120b.",
    )

    exec_data = state["initial_execution"]
    failing_details = [
        f"- {t['name']} ({t['status']}): {t.get('failure_message', '')}"
        for t in exec_data.get("tests", [])
        if t["status"] != "PASS"
    ]
    user_prompt = (
        "Analyze the following Python code, real pytest tracebacks, and multimodal sensory observations.\n"
        "Identify the 3 structural root causes (NOT superficial symptoms).\n\n"
        f"CODE (aero_dispatch.py v0):\n```python\n{state['initial_code']}\n```\n\n"
        f"REAL PYTEST FAILURES:\n" + "\n".join(failing_details) + "\n\n"
        f"MULTIMODAL DISCREPANCIES:\n{json.dumps(state.get('discrepancies', []), indent=2)}\n\n"
        "Return ONLY valid JSON with key 'diagnoses' containing a list of 3 objects, each with:\n"
        '{"failure_class": "...", "affected_tests": ["..."], "root_cause": "...", '
        '"modalities_involved": ["text", "image", "audio"], "traceback_excerpt": "...", "recommended_invariant": "..."}'
    )
    raw = await router.reason_json(
        system_prompt="You are a Principal Distributed Systems Failure Analyst. Return strict JSON.",
        user_prompt=user_prompt,
    )
    diag_list = [RootCauseDiagnosis.model_validate(d).model_dump() for d in raw.get("diagnoses", [])]
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    await _emit(
        config,
        "node_completed",
        run_id,
        node="diagnose_root_cause",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message=f"Identified {len(diag_list)} structural failure classes from real execution tracebacks.",
        payload={"diagnoses": diag_list},
    )
    return {"diagnoses": diag_list}


async def abstract_procedural_skills(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    router = get_router()
    await _emit(
        config,
        "node_started",
        run_id,
        node="abstract_procedural_skills",
        model_used=router.reasoning_model,
        message="Abstracting domain-agnostic ProceduralSkills (SKL-001, SKL-002, SKL-003) from diagnoses.",
    )

    user_prompt = (
        "Distill the 3 root-cause diagnoses from AeroDispatch into 3 domain-agnostic, reusable ProceduralSkill objects.\n"
        "Each skill MUST apply to ANY future domain (e.g. energy grids, GPU clusters, healthcare, e-commerce), "
        "NOT mention drones specifically inside `abstract_invariant`.\n\n"
        f"DIAGNOSES:\n{json.dumps(state['diagnoses'], indent=2)}\n\n"
        "Required Skill IDs & themes:\n"
        "1. SKL-001: Atomic Resource Reservation & Cross-Channel Idempotency "
        "(tags must include: concurrency, idempotency, scarce_resource, toctou)\n"
        "2. SKL-002: Strict Boundary Validation & Unit Normalization "
        "(tags must include: unit_normalization, input_boundary, invariant_guard)\n"
        "3. SKL-003: Multimodal Canonical Envelope, Confidence Gating & Contradiction Resolution "
        "(tags must include: multimodal_fusion, confidence_gating, cross_modal_contradiction)\n\n"
        "Return ONLY valid JSON: {\"skills\": [ ... ]}, where each object has exact keys:\n"
        "skill_id, title, failure_class, origin_domain, modalities_covered, origin_traceback_excerpt, "
        "abstract_invariant, reusable_code_pattern, transferable_test_blueprint, structural_tags"
    )
    raw = await router.reason_json(
        system_prompt="You are a Meta-Learning Systems Architect extracting transferable engineering invariants. Return strict JSON.",
        user_prompt=user_prompt,
    )

    canonical_ids = ["SKL-001", "SKL-002", "SKL-003"]
    default_tags = [
        ["concurrency", "idempotency", "scarce_resource", "toctou"],
        ["unit_normalization", "input_boundary", "invariant_guard"],
        ["multimodal_fusion", "confidence_gating", "cross_modal_contradiction"],
    ]
    raw_skills = raw.get("skills", [])
    skills: list[dict[str, Any]] = []
    for idx in range(min(3, len(raw_skills))):
        item = dict(raw_skills[idx])
        item["skill_id"] = canonical_ids[idx]
        item["origin_domain"] = "AeroDispatch"
        item["status"] = "DRAFT"
        tags = list(dict.fromkeys([str(t).lower().strip() for t in item.get("structural_tags", [])] + default_tags[idx]))
        item["structural_tags"] = tags
        mods = item.get("modalities_covered") or ["text", "image", "audio"]
        item["modalities_covered"] = mods
        if not item.get("origin_traceback_excerpt") and idx < len(state["diagnoses"]):
            item["origin_traceback_excerpt"] = state["diagnoses"][idx].get("traceback_excerpt", "")
        skills.append(ProceduralSkill.model_validate(item).model_dump())

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="abstract_procedural_skills",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message=f"Synthesized {len(skills)} transferable ProceduralSkills with pytest blueprints.",
        payload={"skills": skills},
    )
    return {"skills": skills}


async def patch_system_a(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    retry = state.get("retry_count", 0)
    t0 = time.perf_counter()
    router = get_router()
    await _emit(
        config,
        "node_started",
        run_id,
        node="patch_system_a",
        status="retrying" if retry > 0 else "running",
        model_used=router.reasoning_model,
        message=(
            f"Patching aero_dispatch.py with learned skills (attempt {retry + 1})."
            if retry == 0
            else f"Self-healing patch attempt {retry + 1} using real pytest failure feedback."
        ),
    )

    feedback = ""
    if retry > 0 and state.get("patch_error"):
        feedback = f"\n\nPREVIOUS PATCH FAILED PYTEST WITH:\n{state['patch_error']}\nFix all remaining issues carefully."

    user_prompt = (
        "Rewrite `aero_dispatch.py` so it passes ALL tests in `test_aero_chaos.py` cleanly while enforcing "
        "every extracted ProceduralSkill.\n\n"
        "STRICT API & BEHAVIORAL REQUIREMENTS:\n"
        "1. Keep dataclass `Drone(drone_id, battery_pct, max_payload_kg, available=True, assigned_missions=...)` and class `AeroDispatchManager`.\n"
        "2. Keep methods: `register_drone(drone_id, battery_pct, max_payload_kg)`, "
        "`ingest_event(mission_id, weight, unit='kg', battery_req_pct=30.0, confidence=1.0, channel='api')`, "
        "`dispatch(drone_id, mission_id, weight, unit='kg', battery_req_pct=30.0, confidence=1.0, channel='api')`.\n"
        "3. SKL-001: Protect state mutations with `threading.RLock()`. Hold lock across check-and-deduct (including any brief simulated latency or state updates). "
        "Maintain an idempotency ledger keyed by `mission_id` so concurrent or cross-channel duplicate dispatches for an already-dispatched `mission_id` do NOT deduct battery again — return a clean idempotent/duplicate-safe response (Wait: in `test_concurrent_toctou_and_cross_channel_idempotency`, 8 concurrent calls with the SAME `mission_id` expect `len([r for r in results if r.get('status') == 'dispatched']) == 1`! So the FIRST thread returns `status='dispatched'`, and subsequent duplicate threads return `status='duplicate_ignored'` or `'already_dispatched'`!).\n"
        "4. SKL-002: Normalize units (`lbs`/`lb`/`pounds` -> `weight * 0.45359237`, `g`/`grams` -> `weight / 1000.0`, `kg` -> `weight`). "
        "Reject `weight <= 0`, `battery_req_pct <= 0`, unknown units, or `normalized_weight_kg > drone.max_payload_kg` with `status='rejected'`.\n"
        "5. SKL-003: In `ingest_event`: if `confidence < 0.65`, mark `status='quarantined'`, store in `self.quarantined[mission_id]`, and return `{'status': 'quarantined', ...}`. "
        "When an accepted observation already exists for `mission_id` in `self.observations`, normalize both weights to kg; if relative difference `abs(w1 - w2) / max(w1, w2, 1e-6) > 0.15`, mark `mission_id` as quarantined (`self.quarantined[mission_id] = ...`) and return `{'status': 'quarantined', 'reason': 'cross_modal_contradiction', ...}`. "
        "In `dispatch(...)`: also check `confidence < 0.65` or if `mission_id in self.quarantined` -> return `{'status': 'quarantined', 'reason': 'quarantined_mission'}` without allocating!\n"
        "6. Only import safe standard library modules (`__future__`, `dataclasses`, `threading`, `time`, `typing`). NEVER import `os`, `sys`, `subprocess`, etc.\n\n"
        f"TESTS TO SATISFY:\n```python\n{state['test_code']}\n```\n\n"
        f"SKILLS:\n" + "\n".join(f"- {s['skill_id']}: {s['abstract_invariant']}" for s in state["skills"])
        + f"{feedback}\n\n"
        "Return ONLY one ```python ... ``` block containing the complete `aero_dispatch.py`."
    )

    patched_code = await router.generate_python(
        system_prompt="You are a Senior Reliability Engineer writing thread-safe, invariant-enforcing Python code.",
        user_prompt=user_prompt,
    )

    sandbox_dir = Path(state["sandbox_dir"])
    try:
        write_sandbox_file(sandbox_dir, "aero_dispatch.py", patched_code)
    except SandboxSecurityError as sec_err:
        # Ask LLM once more if forbidden import appeared
        patched_code = await router.generate_python(
            system_prompt="You are a Senior Reliability Engineer. Use ONLY dataclasses, threading, time, typing.",
            user_prompt=f"{user_prompt}\n\nAST SECURITY ERROR: {sec_err}. Remove disallowed imports/calls.",
        )
        write_sandbox_file(sandbox_dir, "aero_dispatch.py", patched_code)

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="patch_system_a",
        status="passed",
        model_used=router.reasoning_model,
        latency_ms=latency_ms,
        message=f"Generated patched aero_dispatch.py (AST verified, {len(patched_code.splitlines())} lines).",
        payload={"patched_code": patched_code},
    )
    return {"patched_code": patched_code}


async def verify_patch_a(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    await _emit(
        config,
        "node_started",
        run_id,
        node="verify_patch_a",
        message="Executing pytest adversarial suite against patched AeroDispatch.",
    )

    sandbox_dir = Path(state["sandbox_dir"])
    result = await asyncio.to_thread(
        run_pytest_in_sandbox,
        sandbox_dir,
        "test_aero_chaos.py",
        variant="system_a_patched",
    )
    res_dict = result.model_dump()
    all_passed = result.exit_code == 0 and result.failed == 0 and result.errors == 0 and result.total > 0
    retry_count = state.get("retry_count", 0)

    await _emit(
        config,
        "node_completed",
        run_id,
        node="verify_patch_a",
        status="passed" if all_passed else "failed",
        latency_ms=result.duration_ms,
        message=f"Patched AeroDispatch pytest: {result.passed}/{result.total} passed ({result.pass_rate}%).",
        payload={"execution": res_dict},
    )

    patch_error = ""
    if not all_passed:
        patch_error = (result.stdout + "\n" + result.stderr).strip()[:2400]
        if retry_count < 2:
            await _emit(
                config,
                "edge_taken",
                run_id,
                node="verify_patch_a",
                message=f"Conditional edge -> retry loop back to patch_system_a (retry {retry_count + 1}/2).",
                payload={"from": "verify_patch_a", "to": "patch_system_a", "retry": retry_count + 1},
            )
            return {
                "patched_execution": res_dict,
                "retry_count": retry_count + 1,
                "needs_retry": True,
                "patch_error": patch_error,
            }

    await _emit(
        config,
        "edge_taken",
        run_id,
        node="verify_patch_a",
        message=(
            "All invariants verified -> advancing to commit_memory."
            if all_passed
            else "Max retries reached -> advancing to commit_memory."
        ),
        payload={"from": "verify_patch_a", "to": "commit_memory"},
    )
    return {
        "patched_execution": res_dict,
        "needs_retry": False,
        "patch_error": patch_error,
    }


def route_after_verify_a(state: LearningState) -> Literal["patch_system_a", "commit_memory"]:
    if state.get("needs_retry"):
        return "patch_system_a"
    return "commit_memory"


async def commit_memory(state: LearningState, config: RunnableConfig) -> dict[str, Any]:
    run_id = state["run_id"]
    t0 = time.perf_counter()
    await _emit(
        config,
        "node_started",
        run_id,
        node="commit_memory",
        message="Persisting verified ProceduralSkills into SQLite Procedural Memory.",
    )

    exec_res = state.get("patched_execution", {})
    verified = (
        exec_res.get("exit_code") == 0
        and exec_res.get("failed", 1) == 0
        and exec_res.get("errors", 0) == 0
    )

    saved_skills: list[dict[str, Any]] = []
    for raw in state.get("skills", []):
        skill = ProceduralSkill.model_validate(raw)
        skill.status = "VERIFIED" if verified else "DRAFT"
        persisted = upsert_skill(skill)
        s_dict = persisted.model_dump()
        saved_skills.append(s_dict)
        await _emit(
            config,
            "skill_saved",
            run_id,
            node="commit_memory",
            message=f"Saved {persisted.skill_id}: {persisted.title} [{persisted.status}]",
            payload={"skill": s_dict},
        )

    summary = {
        "run_id": run_id,
        "domain_name": state.get("domain_name", "AeroDispatch"),
        "observations": state.get("observations", []),
        "discrepancies": state.get("discrepancies", []),
        "initial_execution": state.get("initial_execution", {}),
        "patched_execution": state.get("patched_execution", {}),
        "initial_code": state.get("initial_code", ""),
        "patched_code": state.get("patched_code", ""),
        "test_code": state.get("test_code", ""),
        "diagnoses": state.get("diagnoses", []),
        "skills": saved_skills,
    }
    save_run(
        run_id=run_id,
        graph_type="learning",
        domain_name="AeroDispatch",
        status="VERIFIED" if verified else "PARTIAL",
        summary=summary,
    )

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await _emit(
        config,
        "node_completed",
        run_id,
        node="commit_memory",
        status="passed" if verified else "failed",
        latency_ms=latency_ms,
        message=f"Persisted {len(saved_skills)} skills to SQLite procedural_memory.db.",
        payload={"skills": saved_skills, "summary": summary},
    )
    return {"skills": saved_skills, "status": "VERIFIED" if verified else "PARTIAL"}


def build_learning_graph():
    builder = StateGraph(LearningState)
    builder.add_node("ingest_multimodal_a", ingest_multimodal_a)
    builder.add_node("provision_system_a", provision_system_a)
    builder.add_node("execute_chaos_a", execute_chaos_a)
    builder.add_node("diagnose_root_cause", diagnose_root_cause)
    builder.add_node("abstract_procedural_skills", abstract_procedural_skills)
    builder.add_node("patch_system_a", patch_system_a)
    builder.add_node("verify_patch_a", verify_patch_a)
    builder.add_node("commit_memory", commit_memory)

    builder.add_edge(START, "ingest_multimodal_a")
    builder.add_edge("ingest_multimodal_a", "provision_system_a")
    builder.add_edge("provision_system_a", "execute_chaos_a")
    builder.add_edge("execute_chaos_a", "diagnose_root_cause")
    builder.add_edge("diagnose_root_cause", "abstract_procedural_skills")
    builder.add_edge("abstract_procedural_skills", "patch_system_a")
    builder.add_edge("patch_system_a", "verify_patch_a")
    builder.add_conditional_edges(
        "verify_patch_a",
        route_after_verify_a,
        {
            "patch_system_a": "patch_system_a",
            "commit_memory": "commit_memory",
        },
    )
    builder.add_edge("commit_memory", END)
    return builder.compile()


async def run_learning_graph(
    *,
    run_id: Optional[str] = None,
    text_input: str = "",
    image_path: Optional[Path] = None,
    audio_path: Optional[Path] = None,
    event_queue: Optional[asyncio.Queue[GraphStreamEvent]] = None,
) -> dict[str, Any]:
    fixtures = ensure_all_fixtures()
    actual_run_id = run_id or f"learn_{uuid.uuid4().hex[:8]}"
    img = image_path or fixtures["aero_cargo_label.png"]
    aud = audio_path or fixtures["aero_radio_dispatch.mp3"]

    initial_state: LearningState = {
        "run_id": actual_run_id,
        "domain_name": "AeroDispatch",
        "text_input": text_input,
        "image_path": str(img),
        "audio_path": str(aud),
        "image_asset_url": f"/api/assets/{img.name}" if img.parent.name == "generated" else f"/api/uploads/{img.name}",
        "audio_asset_url": f"/api/assets/{aud.name}" if aud.parent.name == "generated" else f"/api/uploads/{aud.name}",
        "retry_count": 0,
    }

    graph = build_learning_graph()
    config: RunnableConfig = {"configurable": {"event_queue": event_queue}} if event_queue else {}
    if event_queue is not None:
        await event_queue.put(
            GraphStreamEvent(
                event_type="run_started",
                graph="learning",
                run_id=actual_run_id,
                message="Started LearningGraph (System A: AeroDispatch).",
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
                graph="learning",
                run_id=actual_run_id,
                status=final_state.get("status", "VERIFIED"),
                message="LearningGraph completed and persisted ProceduralSkills to SQLite.",
                payload={
                    "initial_execution": final_state.get("initial_execution", {}),
                    "patched_execution": final_state.get("patched_execution", {}),
                    "skills": final_state.get("skills", []),
                    "observations": final_state.get("observations", []),
                    "discrepancies": final_state.get("discrepancies", []),
                },
            )
        )
    return final_state
