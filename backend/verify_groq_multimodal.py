from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixtures.multimodal_assets import ensure_all_fixtures
from llm_router import get_router


async def main() -> None:
    fixtures = ensure_all_fixtures()
    router = get_router()

    print("=== 1. Verifying Reasoning Model (openai/gpt-oss-120b) + JSON Parsing ===")
    json_res = await router.reason_json(
        system_prompt="Return ONLY valid JSON.",
        user_prompt=(
            'Return {"status": "verified", "engine": "STRATA", '
            '"modalities": ["text", "image", "audio"], "score": 100}'
        ),
    )
    assert json_res.get("status") == "verified" and json_res.get("engine") == "STRATA"
    print("PASS Reasoning JSON:", json.dumps(json_res))

    print("\n=== 2. Verifying Groq Vision (with resilient autodiscovery) on aero_cargo_label.png ===")
    img_obs = await router.analyze_image(
        fixtures["aero_cargo_label.png"],
        context_hint="Rescue drone cargo label",
    )
    if router.last_vision_discovery_note:
        print("INFO:", router.last_vision_discovery_note)
    combined_img = (img_obs.raw_content + " " + json.dumps(img_obs.extracted_metrics)).upper()
    assert "ALPHA-7" in combined_img and ("44.0" in combined_img or "44" in combined_img), (
        f"Vision did not extract expected fields: {img_obs.model_dump()}"
    )
    print(f"PASS Vision ({img_obs.model_used}, conf={img_obs.confidence}, {img_obs.latency_ms}ms):")
    print("  OCR:", img_obs.raw_content)
    print("  Metrics:", img_obs.extracted_metrics)

    print("\n=== 3. Verifying Groq Whisper (whisper-large-v3-turbo) on aero_radio_dispatch.mp3 ===")
    aud_obs = await router.transcribe_audio(
        fixtures["aero_radio_dispatch.mp3"],
        context_hint="Emergency radio dispatch",
    )
    assert len(aud_obs.raw_content.strip()) > 10, f"Empty transcription: {aud_obs.model_dump()}"
    print(
        f"PASS Audio ({aud_obs.model_used}, lang={aud_obs.detected_language}, "
        f"dur={aud_obs.duration_sec}s, conf={aud_obs.confidence}, {aud_obs.latency_ms}ms):"
    )
    print("  Transcript:", aud_obs.raw_content)
    print("  Metrics:", aud_obs.extracted_metrics)

    print("\nALL 3 GROQ MULTIMODAL MODALITIES VERIFIED LIVE.")


if __name__ == "__main__":
    asyncio.run(main())
