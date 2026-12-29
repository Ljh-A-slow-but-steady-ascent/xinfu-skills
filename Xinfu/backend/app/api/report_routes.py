from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response

from backend.app.api.dependencies import Runtime
from backend.app.api.responses import lesion_image_response
from backend.app.auth import require_user


router = APIRouter(tags=["reports"])


@router.get("/reports")
async def list_reports(
    app: Runtime, user: dict = Depends(require_user),
    query: str = Query(default="", max_length=120),
    folder_id: str = Query(default="", max_length=64),
) -> list[dict[str, Any]]:
    items = app.services.repository.list_reports(query=query, user_id=int(user["id"]))
    if folder_id:
        ids = set(app.services.repository.folder_resource_ids(int(user["id"]), folder_id, "report"))
        items = [item for item in items if item["report_id"] in ids]
    locations = app.services.repository.workspace_locations(int(user["id"]), "report")
    return [{**item, "folder_id": locations.get(item["report_id"])} for item in items]


@router.get("/reports/{report_id}")
async def get_report(report_id: str, app: Runtime, user: dict = Depends(require_user)) -> dict[str, Any]:
    report = app.services.repository.get_report_for_user(report_id, int(user["id"]))
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report


@router.get("/reports/{report_id}/image")
async def get_report_image(report_id: str, app: Runtime, user: dict = Depends(require_user)) -> Response:
    report = app.services.repository.get_report_for_user(report_id, int(user["id"]))
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    path = app.services.cases.get_local_image_path(report["case_id"])
    return lesion_image_response(path)


@router.get("/reports/{report_id}/download")
async def download_report(report_id: str, app: Runtime, user: dict = Depends(require_user)) -> PlainTextResponse:
    report = app.services.repository.get_report_for_user(report_id, int(user["id"]))
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return PlainTextResponse(
        report["content"],
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={report['report_id']}.md"},
    )
