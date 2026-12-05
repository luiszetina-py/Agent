from __future__ import annotations

import asyncio
import json
import mimetypes
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from config import UPLOADS_DIR
from database import get_run, init_db, list_runs, list_skills, reset_memory
from fixtures.multimodal_assets import ensure_all_fixtures, get_asset_path
from graphs.learning_graph import run_learning_graph
from graphs.transfer_graph import run_transfer_graph
from llm_router import get_router
from models import GraphStreamEvent

app = FastAPI(title="STRATA — Multimodal Self-Evolving Agent Engine", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RunBroadcaster:
    """Buffers emitted SSE events per run_id and fans out live updates to subscribers."""

    def __init__(self) -> None:
        self.buffers: dict[str, list[GraphStreamEvent]] = {}
        self.subscribers: dict[str, list[asyncio.Queue[Optional[GraphStreamEvent]]]] = {}
        self.done: set[str] = set()
        self.tasks: dict[str, asyncio.Task[Any]] = {}

    def register(self, run_id: str) -> asyncio.Queue[GraphStreamEvent]:
        self.buffers[run_id] = []
        self.subscribers[run_id] = []
        q: asyncio.Queue[GraphStreamEvent] = asyncio.Queue()

        async def _pump() -> None:
            while True:
                evt = await q.get()
                self.buffers[run_id].append(evt)
                for sub in list(self.subscribers.get(run_id, [])):
                    await sub.put(evt)
                if evt.event_type in ("run_completed", "run_error"):
                    self.done.add(run_id)
                    for sub in list(self.subscribers.get(run_id, [])):
                        await sub.put(None)
                    break

        asyncio.create_task(_pump())
        return q

    async def subscribe(self, run_id: str) -> AsyncIterator[str]:
        if run_id not in self.buffers:
            raise HTTPException(status_code=404, detail=f"Unknown stream run_id: {run_id}")

        sub_q: asyncio.Queue[Optional[GraphStreamEvent]] = asyncio.Queue()
        self.subscribers[run_id].append(sub_q)
        try:
            # Replay buffered events first so zero early transitions are lost
            for past in list(self.buffers[run_id]):
                yield f"data: {past.model_dump_json()}\n\n"
                if past.event_type in ("run_completed", "run_error"):
                    return

            if run_id in self.done:
                return

            while True:
                try:
                    evt = await asyncio.wait_for(sub_q.get(), timeout=20.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if evt is None:
                    break
                yield f"data: {evt.model_dump_json()}\n\n"
                if evt.event_type in ("run_completed", "run_error"):
                    break
        finally:
            if run_id in self.subscribers and sub_q in self.subscribers[run_id]:
                self.subscribers[run_id].remove(sub_q)


broadcaster = RunBroadcaster()


@app.on_event("startup")
async def _startup() -> None:
    init_db()
    ensure_all_fixtures()


async def _save_upload(upload: Optional[UploadFile], prefix: str) -> Optional[Path]:
    if upload is None or not upload.filename:
        return None
    raw = await upload.read()
    if not raw:
        return None
    orig = Path(upload.filename).name
    ext = Path(orig).suffix.lower() or (".webm" if "audio" in prefix else ".png")
    safe_name = f"{prefix}_{uuid.uuid4().hex[:8]}{ext}"
    out_path = (UPLOADS_DIR / safe_name).resolve()
    out_path.write_bytes(raw)
    return out_path


@app.get("/api/health")
async def health() -> dict[str, Any]:
    router = get_router()
    skills = list_skills()
    runs = list_runs(limit=10)
    return {
        "status": "ok",
        "service": "STRATA",
        "models": {
            "reasoning": router.reasoning_model,
            "vision_configured": router.configured_vision_model,
            "vision_active": router.active_vision_model,
            "audio": router.audio_model,
        },
        "skills_count": len(skills),
        "runs_count": len(runs),
    }


@app.get("/api/assets/{filename}")
async def serve_fixture_asset(filename: str) -> FileResponse:
    asset = get_asset_path(filename)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    mime, _ = mimetypes.guess_type(str(asset))
    return FileResponse(path=str(asset), media_type=mime or "application/octet-stream")


@app.get("/api/uploads/{filename}")
async def serve_upload_asset(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    if safe_name != filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    target = (UPLOADS_DIR / safe_name).resolve()
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Upload not found")
    mime, _ = mimetypes.guess_type(str(target))
    return FileResponse(path=str(target), media_type=mime or "application/octet-stream")


@app.get("/api/skills")
async def api_list_skills() -> dict[str, Any]:
    return {"skills": [s.model_dump() for s in list_skills()]}


@app.get("/api/runs")
async def api_list_runs() -> dict[str, Any]:
    return {"runs": list_runs(limit=25)}


@app.get("/api/runs/{run_id}")
async def api_get_run(run_id: str) -> dict[str, Any]:
    run = get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@app.get("/api/state")
async def api_state() -> dict[str, Any]:
    skills = [s.model_dump() for s in list_skills()]
    runs = list_runs(limit=20)
    latest_learning = next((r for r in runs if r["graph_type"] == "learning"), None)
    latest_transfer = next((r for r in runs if r["graph_type"] == "transfer"), None)
    return {
        "skills": skills,
        "latest_learning": latest_learning,
        "latest_transfer": latest_transfer,
        "fixtures": {
            "aero_image": "/api/assets/aero_cargo_label.png",
            "aero_audio": "/api/assets/aero_radio_dispatch.mp3",
            "grid_image": "/api/assets/grid_scada_meter.png",
            "grid_audio": "/api/assets/grid_operator_voice.mp3",
        },
    }


@app.post("/api/memory/reset")
async def api_reset_memory() -> dict[str, Any]:
    reset_memory()
    return {"status": "reset", "skills": []}


@app.post("/api/learning/run")
async def start_learning_run(
    text_input: str = Form(""),
    image: Optional[UploadFile] = File(None),
    audio: Optional[UploadFile] = File(None),
) -> dict[str, Any]:
    run_id = f"learn_{uuid.uuid4().hex[:8]}"
    img_path = await _save_upload(image, f"{run_id}_img")
    aud_path = await _save_upload(audio, f"{run_id}_aud")
    event_q = broadcaster.register(run_id)

    async def _runner() -> None:
        try:
            await run_learning_graph(
                run_id=run_id,
                text_input=text_input,
                image_path=img_path,
                audio_path=aud_path,
                event_queue=event_q,
            )
        except Exception as exc:
            await event_q.put(
                GraphStreamEvent(
                    event_type="run_error",
                    graph="learning",
                    run_id=run_id,
                    status="error",
                    message=f"LearningGraph failed: {type(exc).__name__}: {exc}",
                )
            )

    broadcaster.tasks[run_id] = asyncio.create_task(_runner())
    return {"run_id": run_id, "stream_url": f"/api/stream/{run_id}"}


@app.post("/api/transfer/run")
async def start_transfer_run(
    domain_hint: str = Form(""),
    text_input: str = Form(""),
    use_default_grid: bool = Form(False),
    image: Optional[UploadFile] = File(None),
    audio: Optional[UploadFile] = File(None),
) -> dict[str, Any]:
    if not list_skills():
        raise HTTPException(
            status_code=400,
            detail="Procedural memory is empty. Run System A (AeroDispatch) first to extract skills.",
        )

    run_id = f"xfer_{uuid.uuid4().hex[:8]}"
    img_path = await _save_upload(image, f"{run_id}_img")
    aud_path = await _save_upload(audio, f"{run_id}_aud")
    event_q = broadcaster.register(run_id)

    async def _runner() -> None:
        try:
            await run_transfer_graph(
                run_id=run_id,
                domain_hint=domain_hint,
                text_input=text_input,
                image_path=img_path,
                audio_path=aud_path,
                use_default_grid=use_default_grid,
                event_queue=event_q,
            )
        except Exception as exc:
            await event_q.put(
                GraphStreamEvent(
                    event_type="run_error",
                    graph="transfer",
                    run_id=run_id,
                    status="error",
                    message=f"TransferSynthesisGraph failed: {type(exc).__name__}: {exc}",
                )
            )

    broadcaster.tasks[run_id] = asyncio.create_task(_runner())
    return {"run_id": run_id, "stream_url": f"/api/stream/{run_id}"}


@app.post("/api/demo/run")
async def start_full_demo() -> dict[str, Any]:
    stream_id = f"demo_{uuid.uuid4().hex[:8]}"
    event_q = broadcaster.register(stream_id)

    async def _forward_and_chain() -> None:
        learn_q: asyncio.Queue[GraphStreamEvent] = asyncio.Queue()
        xfer_q: asyncio.Queue[GraphStreamEvent] = asyncio.Queue()

        async def _relay(src: asyncio.Queue[GraphStreamEvent], suppress_completed: bool) -> None:
            while True:
                evt = await src.get()
                if evt.event_type == "run_completed" and suppress_completed:
                    await event_q.put(
                        GraphStreamEvent(
                            event_type="log",
                            graph=evt.graph,
                            run_id=evt.run_id,
                            status=evt.status,
                            message="Phase 1 complete -> transitioning directly into System B (GridBalance) transfer.",
                            payload=evt.payload,
                        )
                    )
                    break
                await event_q.put(evt)
                if evt.event_type in ("run_completed", "run_error"):
                    break

        try:
            # Phase 1: LearningGraph
            relay_1 = asyncio.create_task(_relay(learn_q, suppress_completed=True))
            await run_learning_graph(run_id=f"{stream_id}_a", event_queue=learn_q)
            await relay_1

            # Phase 2: TransferSynthesisGraph (GridBalance)
            relay_2 = asyncio.create_task(_relay(xfer_q, suppress_completed=False))
            await run_transfer_graph(run_id=f"{stream_id}_b", use_default_grid=True, event_queue=xfer_q)
            await relay_2
        except Exception as exc:
            await event_q.put(
                GraphStreamEvent(
                    event_type="run_error",
                    graph="transfer",
                    run_id=stream_id,
                    status="error",
                    message=f"Full demo failed: {type(exc).__name__}: {exc}",
                )
            )

    broadcaster.tasks[stream_id] = asyncio.create_task(_forward_and_chain())
    return {"run_id": stream_id, "stream_url": f"/api/stream/{stream_id}"}


@app.get("/api/stream/{run_id}")
async def stream_events(run_id: str) -> StreamingResponse:
    return StreamingResponse(
        broadcaster.subscribe(run_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
