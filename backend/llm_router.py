from __future__ import annotations

import ast
import asyncio
import base64
import json
import math
import mimetypes
import re
import time
from pathlib import Path
from typing import Any, Optional, Type, TypeVar

from groq import AsyncGroq, Groq, NotFoundError, BadRequestError, RateLimitError
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from pydantic import BaseModel

from config import (
    GROQ_API_KEY,
    GROQ_AUDIO_MODEL,
    GROQ_REASONING_MODEL,
    GROQ_VISION_MODEL,
)
from models import ModalityObservation

T = TypeVar("T", bound=BaseModel)


def _strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def extract_json_payload(raw_text: str) -> Any:
    """Tolerantly extract a JSON object or array from an LLM response."""
    cleaned = _strip_thinking(raw_text)
    # Strip markdown code fences if present
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    candidates = fenced + [cleaned]

    for candidate in candidates:
        candidate = candidate.strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

        # Find outermost {...} or [...]
        obj_start = candidate.find("{")
        arr_start = candidate.find("[")
        starts = [i for i in (obj_start, arr_start) if i != -1]
        if not starts:
            continue
        start = min(starts)
        open_ch = candidate[start]
        close_ch = "}" if open_ch == "{" else "]"
        depth = 0
        in_str = False
        escape = False
        for idx in range(start, len(candidate)):
            ch = candidate[idx]
            if escape:
                escape = False
                continue
            if ch == "\\" and in_str:
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    snippet = candidate[start : idx + 1]
                    try:
                        return json.loads(snippet)
                    except json.JSONDecodeError:
                        # Remove trailing commas before } or ]
                        repaired = re.sub(r",\s*([}\]])", r"\1", snippet)
                        try:
                            return json.loads(repaired)
                        except json.JSONDecodeError:
                            break
    raise ValueError(f"Could not extract valid JSON from LLM response: {cleaned[:400]}")


def extract_python_code(raw_text: str) -> str:
    """Extract clean Python code and verify it parses via ast.parse."""
    cleaned = _strip_thinking(raw_text)
    fenced = re.findall(r"```(?:python|py)?\s*\n([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fenced:
        # Pick the longest valid python block, or longest block if checking syntax
        blocks = sorted(fenced, key=len, reverse=True)
        for blk in blocks:
            code = blk.strip() + "\n"
            try:
                ast.parse(code)
                return code
            except SyntaxError:
                continue
        code = blocks[0].strip() + "\n"
        ast.parse(code)  # raise SyntaxError with context for retry
        return code

    code = cleaned.strip() + "\n"
    ast.parse(code)
    return code


class MultimodalGroqRouter:
    """All-terrain multimodal router backed by a single Groq API key."""

    def __init__(self) -> None:
        if not GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is missing. Check backend/.env.")
        self.api_key = GROQ_API_KEY
        self.reasoning_model = GROQ_REASONING_MODEL
        self.configured_vision_model = GROQ_VISION_MODEL
        self._resolved_vision_model: Optional[str] = None
        self.last_vision_discovery_note: Optional[str] = None
        self.audio_model = GROQ_AUDIO_MODEL

        self.chat_llm = ChatGroq(
            model=self.reasoning_model,
            temperature=0.1,
            api_key=self.api_key,
            reasoning_effort="low",
            max_tokens=2048,
            request_timeout=45.0,
            max_retries=0,
        )
        self.sync_client = Groq(api_key=self.api_key, timeout=45.0)
        self.async_client = AsyncGroq(api_key=self.api_key, timeout=45.0)

    @property
    def active_vision_model(self) -> str:
        return self._resolved_vision_model or self.configured_vision_model

    async def _discover_vision_model(self) -> str:
        """Query Groq /models to autodiscover an active vision-capable model."""
        models_resp = await self.async_client.models.list()
        candidates: list[tuple[int, str]] = []
        for m in models_resp.data:
            md = m.model_dump() if hasattr(m, "model_dump") else {}
            if not md.get("active", True):
                continue
            mid = m.id
            low = mid.lower()
            input_mods = [x.lower() for x in (md.get("input_modalities") or [])]
            has_image = "image" in input_mods or "vision" in low or "scout" in low or "maverick" in low
            if not has_image:
                continue
            if "llama-4-scout" in low:
                priority = 0
            elif "llama-4-maverick" in low:
                priority = 1
            elif "vision" in low:
                priority = 2
            elif "qwen" in low:
                priority = 3
            else:
                priority = 4
            candidates.append((priority, mid))

        if not candidates:
            raise RuntimeError("No active vision-capable model found via Groq models.list().")
        candidates.sort(key=lambda item: (item[0], item[1]))
        chosen = candidates[0][1]
        self._resolved_vision_model = chosen
        self.last_vision_discovery_note = (
            f"Autodiscovered active vision model '{chosen}' via groq.models.list() "
            f"(configured '{self.configured_vision_model}' unavailable)."
        )
        return chosen

    @staticmethod
    def _parse_rate_limit_wait(err_text: str, attempt: int) -> float:
        m = re.search(r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|s)", err_text, flags=re.IGNORECASE)
        if m:
            val = float(m.group(1))
            unit = m.group(2).lower()
            sec = val / 1000.0 if unit == "ms" else val
            return min(max(sec + 0.6, 1.0), 65.0)
        return min(3.0 * (2**attempt), 30.0)

    async def reason_text(
        self,
        system_prompt: str,
        user_prompt: str,
        max_attempts: int = 4,
    ) -> str:
        last_err: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                resp = await self.chat_llm.ainvoke(
                    [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
                )
                return _strip_thinking(str(resp.content))
            except RateLimitError as e:
                last_err = e
                await asyncio.sleep(self._parse_rate_limit_wait(str(e), attempt))
            except Exception as e:
                last_err = e
                err_s = str(e)
                if "429" in err_s or "rate" in err_s.lower():
                    await asyncio.sleep(self._parse_rate_limit_wait(err_s, attempt))
                elif attempt < max_attempts - 1:
                    await asyncio.sleep(0.8 * (attempt + 1))
                else:
                    raise
        raise RuntimeError(f"Groq reasoning failed after {max_attempts} attempts: {last_err}")

    async def reason_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: Optional[Type[T]] = None,
        max_attempts: int = 3,
    ) -> Any:
        prompt = user_prompt
        last_err: Optional[Exception] = None
        for attempt in range(max_attempts):
            raw = await self.reason_text(system_prompt, prompt, max_attempts=2)
            try:
                data = extract_json_payload(raw)
                if schema is not None:
                    return schema.model_validate(data)
                return data
            except Exception as e:
                last_err = e
                prompt = (
                    f"{user_prompt}\n\n"
                    f"PREVIOUS OUTPUT FAILED PARSING ({type(e).__name__}: {e}). "
                    f"Return ONLY strict valid JSON matching the schema with NO markdown prose."
                )
        raise ValueError(f"Failed to parse structured JSON after {max_attempts} retries: {last_err}")

    async def generate_python(
        self,
        system_prompt: str,
        user_prompt: str,
        max_attempts: int = 3,
    ) -> str:
        prompt = user_prompt
        last_err: Optional[Exception] = None
        for attempt in range(max_attempts):
            raw = await self.reason_text(system_prompt, prompt, max_attempts=2)
            try:
                return extract_python_code(raw)
            except SyntaxError as e:
                last_err = e
                prompt = (
                    f"{user_prompt}\n\n"
                    f"PREVIOUS PYTHON CODE HAD A SYNTAX ERROR: {e}. "
                    f"Return ONLY a single valid ```python ... ``` block with zero syntax errors."
                )
        raise ValueError(f"Failed to generate syntactically valid Python after {max_attempts} attempts: {last_err}")

    async def analyze_image(
        self,
        image_path: Path,
        context_hint: str = "",
        asset_url: Optional[str] = None,
    ) -> ModalityObservation:
        """Analyze a real image file via Groq Vision with automatic model autodiscovery."""
        t0 = time.perf_counter()
        raw_bytes = image_path.read_bytes()
        mime_type, _ = mimetypes.guess_type(str(image_path))
        if not mime_type or not mime_type.startswith("image/"):
            mime_type = "image/png"
        b64 = base64.b64encode(raw_bytes).decode("utf-8")
        data_uri = f"data:{mime_type};base64,{b64}"

        vision_prompt = (
            "You are a precision technical optical telemetry & document inspector.\n"
            f"Context hint: {context_hint or 'Extract all operational specs, IDs, quantities, units, and constraints.'}\n"
            "Analyze the image carefully and return ONLY valid JSON with exact keys:\n"
            "{\n"
            '  "ocr_text": "exact verbatim text visible in the image",\n'
            '  "entities": [{"name": "...", "type": "...", "value": "..."}],\n'
            '  "metrics": {"entity_id": "...", "numeric_value": 0.0, "unit": "...", ...},\n'
            '  "confidence": 0.95,\n'
            '  "technical_summary": "concise 1-2 sentence technical summary"\n'
            "}\n"
            "Preserve raw units exactly as shown (e.g. LBS, kg, kW, MW, GB, MB). Do not convert units yet."
        )

        model_to_use = self.active_vision_model
        response_text = ""
        last_err: Optional[Exception] = None

        for attempt in range(4):
            try:
                completion = await self.async_client.chat.completions.create(
                    model=model_to_use,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": vision_prompt},
                                {"type": "image_url", "image_url": {"url": data_uri}},
                            ],
                        }
                    ],
                    temperature=0.1,
                    max_tokens=900,
                )
                response_text = completion.choices[0].message.content or ""
                self._resolved_vision_model = model_to_use
                break
            except (NotFoundError, BadRequestError) as e:
                last_err = e
                err_str = str(e).lower()
                if any(k in err_str for k in ("not exist", "not_found", "deprecated", "decommissioned", "access", "404", "invalid model")):
                    model_to_use = await self._discover_vision_model()
                    continue
                raise
            except RateLimitError as e:
                last_err = e
                await asyncio.sleep(1.5 * (2**attempt))
            except Exception as e:
                last_err = e
                if "404" in str(e) or "model_not_found" in str(e).lower():
                    model_to_use = await self._discover_vision_model()
                    continue
                if "429" in str(e):
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                raise

        if not response_text:
            raise RuntimeError(f"Groq Vision analysis failed: {last_err}")

        parsed = extract_json_payload(response_text)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        confidence = float(parsed.get("confidence", 0.92))
        confidence = max(0.0, min(1.0, confidence))

        return ModalityObservation(
            modality="image",
            source_name=image_path.name,
            asset_url=asset_url,
            model_used=model_to_use,
            raw_content=str(parsed.get("ocr_text", "")),
            extracted_entities=_coerce_entities_list(parsed.get("entities")),
            extracted_metrics=_coerce_metrics_dict(parsed.get("metrics")),
            confidence=confidence,
            technical_summary=str(parsed.get("technical_summary", "")),
            latency_ms=latency_ms,
        )

    async def transcribe_audio(
        self,
        audio_path: Path,
        context_hint: str = "",
        asset_url: Optional[str] = None,
    ) -> ModalityObservation:
        """Transcribe real audio via Groq Whisper (whisper-large-v3-turbo) and extract structured metrics."""
        t0 = time.perf_counter()
        audio_bytes = audio_path.read_bytes()

        last_err: Optional[Exception] = None
        tr_dict: dict[str, Any] = {}
        for attempt in range(3):
            try:
                transcription = await self.async_client.audio.transcriptions.create(
                    model=self.audio_model,
                    file=(audio_path.name, audio_bytes),
                    response_format="verbose_json",
                )
                tr_dict = transcription.model_dump() if hasattr(transcription, "model_dump") else dict(transcription)
                break
            except RateLimitError as e:
                last_err = e
                await asyncio.sleep(1.5 * (2**attempt))
            except Exception as e:
                last_err = e
                if "429" in str(e):
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                raise

        if not tr_dict:
            raise RuntimeError(f"Groq Whisper transcription failed: {last_err}")

        transcript = str(tr_dict.get("text", "")).strip()
        language = tr_dict.get("language")
        duration = tr_dict.get("duration")
        segments = tr_dict.get("segments") or []

        # Derive genuine acoustic confidence from Whisper segment logprobs and no_speech_prob
        if segments:
            scores: list[float] = []
            for seg in segments:
                avg_lp = float(seg.get("avg_logprob", -0.35))
                no_speech = float(seg.get("no_speech_prob", 0.05))
                prob = math.exp(max(-3.0, min(0.0, avg_lp))) * (1.0 - max(0.0, min(0.95, no_speech)))
                scores.append(prob)
            whisper_conf = sum(scores) / len(scores)
            confidence = round(max(0.05, min(0.99, whisper_conf + 0.15 if whisper_conf > 0.5 else whisper_conf)), 3)
        else:
            confidence = 0.88 if transcript else 0.1

        # Extract structured entities & metrics from the live transcript using gpt-oss-120b
        extracted = await self.reason_json(
            system_prompt=(
                "You extract structured operational entities and metrics from a real voice transcription. "
                "Return ONLY valid JSON."
            ),
            user_prompt=(
                f"Context hint: {context_hint or 'Operational incident or specification voice report.'}\n"
                f"Transcript: {transcript}\n\n"
                "Return JSON object (NOT a list for metrics) with exact keys:\n"
                "{\n"
                '  "entities": [{"name": "...", "type": "...", "value": "..."}],\n'
                '  "metrics": {"entity_id": "...", "numeric_value": 0.0, "unit": "..."},\n'
                '  "technical_summary": "concise 1-sentence technical summary"\n'
                "}\n"
                "Keep raw units explicitly as spoken (e.g. kilograms, pounds, MW, kW, GB)."
            ),
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        return ModalityObservation(
            modality="audio",
            source_name=audio_path.name,
            asset_url=asset_url,
            model_used=self.audio_model,
            raw_content=transcript,
            extracted_entities=_coerce_entities_list(extracted.get("entities")),
            extracted_metrics=_coerce_metrics_dict(extracted.get("metrics")),
            confidence=confidence,
            technical_summary=str(extracted.get("technical_summary", transcript)),
            detected_language=str(language) if language else None,
            duration_sec=float(duration) if duration is not None else None,
            latency_ms=latency_ms,
        )


def _coerce_entities_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [item if isinstance(item, dict) else {"value": str(item)} for item in raw]
    if isinstance(raw, dict):
        return [raw]
    return []


def _coerce_metrics_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        merged: dict[str, Any] = {}
        for idx, item in enumerate(raw):
            if isinstance(item, dict):
                key = str(item.get("name") or item.get("metric") or item.get("key") or f"metric_{idx}")
                merged[key] = item
        return merged
    return {}


_router_singleton: Optional[MultimodalGroqRouter] = None


def get_router() -> MultimodalGroqRouter:
    global _router_singleton
    if _router_singleton is None:
        _router_singleton = MultimodalGroqRouter()
    return _router_singleton
