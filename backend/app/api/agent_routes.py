from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import StreamingResponse

from backend.app.api.dependencies import Runtime, check_case_owner
from backend.app.api.responses import http_error
from backend.app.api.schemas import AgentActionRequest
from backend.app.auth import require_user
from backend.app.harness.schemas import HarnessResponse


router = APIRouter(tags=["agent"])


@router.post("/agent/runs", response_model=HarnessResponse)
async def start_agent_run(
    app: Runtime,
    user: dict = Depends(require_user),
    message: str = Form(default="", max_length=5000),
    case_id: str = Form(default="", max_length=64),
    model: str = Form(default="auto"),
    detail_level: Literal["concise", "detailed"] = Form(default="concise"),
    reasoning_mode: Literal["standard", "deep"] = Form(default="standard"),
    conversation_id: str = Form(default="", max_length=128),
    task_mode: Literal["image_only", "image_text", "text_only", "zero_shot"] | None = Form(default=None),
    package_id: str = Form(default="", max_length=80),
    image: UploadFile | None = File(default=None),
) -> HarnessResponse:
    case_id = case_id.strip() or None
    if case_id:
        check_case_owner(case_id, app, user)
    try:
        image_bytes = await image.read(10 * 1024 * 1024 + 1) if image else None
        user_id = int(user["id"])
        initial = app.clinical.create_run(
            user_id=user_id, case_id=case_id, message=message, reasoning_mode=reasoning_mode,
        )
        return await app.clinical.execute(
            run_id=initial.run_id, user_id=user_id, case_id=case_id, message=message,
            model=model, detail_level=detail_level, image_bytes=image_bytes, reasoning_mode=reasoning_mode,
            conversation_id=conversation_id.strip() or initial.run_id,
            task_mode=task_mode, package_id=package_id or None,
        )
    except Exception as exc:
        raise http_error(exc) from exc


@router.get("/agent/runs/{run_id}", response_model=HarnessResponse)
async def get_agent_run(
    run_id: str, app: Runtime, user: dict = Depends(require_user)
) -> HarnessResponse:
    try:
        user_id = int(user["id"])
        if run_id.startswith("DSH_"):
            app.clinical._owned(run_id, user_id)
            return app.clinical.response(run_id)

        # Existing material timelines can still reference archived execution IDs.
        repository = app.services.repository
        archived = repository.get_agent_run(run_id)
        if not archived or archived["user_id"] != user_id:
            raise KeyError("执行记录不存在")
        if archived["case_id"]:
            check_case_owner(archived["case_id"], app, user)
        result = archived["state"].get("last_result") or {}
        return HarnessResponse(
            run_id=run_id, status=archived["status"], current_node=archived["current_node"],
            case_id=archived["case_id"], version=archived["version"], result=result,
            message=(result.get("chat") or {}).get("response") or "历史执行记录",
            events=repository.list_agent_events(run_id),
        )
    except Exception as exc:
        raise http_error(exc) from exc


@router.get("/agent/runs/{run_id}/stream")
async def stream_agent_run(run_id: str, request: Request, app: Runtime, user: dict = Depends(require_user)):
    try:
        await asyncio.to_thread(app.clinical._owned, run_id, int(user["id"]))
    except KeyError as exc:
        raise http_error(exc) from exc

    async def snapshots():
        cursor = None
        while not await request.is_disconnected():
            snapshot = await asyncio.to_thread(app.clinical.response, run_id)
            tail = snapshot.events[-1].sequence if snapshot.events else 0
            reasoning = tuple((block.id, len(block.text), block.running) for block in snapshot.reasoning)
            marker = (snapshot.version, tail, snapshot.assistant_text, reasoning)
            if marker != cursor:
                yield snapshot.model_dump_json() + "\n"
                cursor = marker
            if snapshot.status != "RUNNING":
                return
            await asyncio.sleep(0.15)

    return StreamingResponse(
        snapshots(), media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/agent/runs/{run_id}/confirm", response_model=HarnessResponse)
async def confirm_agent_action(
    run_id: str, payload: AgentActionRequest, app: Runtime,
    user: dict = Depends(require_user),
) -> HarnessResponse:
    try:
        return await app.clinical.confirm(run_id, int(user["id"]), payload.action_id, payload.phenotype_status)
    except Exception as exc:
        raise http_error(exc) from exc


@router.post("/agent/runs/{run_id}/reject", response_model=HarnessResponse)
async def reject_agent_action(
    run_id: str, app: Runtime, user: dict = Depends(require_user)
) -> HarnessResponse:
    try:
        return app.clinical.reject(run_id, int(user["id"]))
    except Exception as exc:
        raise http_error(exc) from exc
