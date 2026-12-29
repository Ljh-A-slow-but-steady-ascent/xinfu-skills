from __future__ import annotations

from backend.app.database.case_repository import StaleVisitVersion

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response

from backend.app.api.dependencies import Runtime, require_case_owner
from backend.app.api.schemas import OutpatientCase
from backend.app.services import hospital_fhir
from backend.app.api.responses import http_error, lesion_image_response
from backend.app.api.schemas import (
    CaseDeleteRequest,
    CaseUpdateRequest,
)
from backend.app.auth import require_user
from backend.app.services.dermfm_candidate_sets import DISPLAY_LABELS_ZH
from backend.app.services.privacy_service import PrivacyReport


router = APIRouter(tags=["cases"])


@router.get("/hospital/connection")
def hospital_connection(user: dict = Depends(require_user)):
    return {"fhir": bool(hospital_fhir.config(user["id"]))}


@router.post("/hospital/encounters/{encounter_id}/preview")
def hospital_preview(encounter_id: str, app: Runtime, user: dict = Depends(require_user)):
    allowed = False
    try:
        record = hospital_fhir.read_encounter(user["id"], encounter_id)
        allowed = True
        return record
    finally:
        app.services.repository.add_audit_event(dict(event_type="hospital_encounter_preview", channel="intranet",
            tool_name=f"clinician:{user['id']}", destination="hospital_fhir", privacy_action="READ",
            allowed=allowed))


@router.post("/outpatient-cases", status_code=201)
def create_outpatient(payload: OutpatientCase, app: Runtime, user: dict = Depends(require_user)):
    try:
        return {"case_id": app.services.repository.create_outpatient_case(payload.model_dump(), int(user["id"]))}
    except ValueError as exc:
        raise http_error(exc) from exc


@router.get("/cases")
async def list_cases(
    app: Runtime, user: dict = Depends(require_user),
    query: str = Query(default="", max_length=120),
    sex: str = Query(default="", max_length=20),
    lesion_site: str = Query(default="", max_length=120),
    min_age: int | None = Query(default=None, ge=0, le=130),
    max_age: int | None = Query(default=None, ge=0, le=130),
    diagnosis: str = Query(default="", max_length=120),
    triage_level: str = Query(default="", max_length=40),
    folder_id: str = Query(default="", max_length=64),
) -> list[dict[str, Any]]:
    normalized_diagnosis = next(
        (key for key, label in DISPLAY_LABELS_ZH.items() if diagnosis.strip() and diagnosis.strip() in label),
        diagnosis,
    )
    items = app.services.repository.list_cases(
        query=query, sex=sex, lesion_site=lesion_site, min_age=min_age,
        max_age=max_age, diagnosis=normalized_diagnosis, triage_level=triage_level,
        folder_id=folder_id, user_id=int(user["id"]),
    )
    locations = app.services.repository.workspace_locations(int(user["id"]), "case")
    return [{**item, "folder_id": locations.get(item["case_id"])} for item in items]


@router.get("/cases/{case_id}/patient", dependencies=[Depends(require_case_owner)])
async def get_case_patient(case_id: str, app: Runtime) -> dict[str, Any]:
    patient = app.services.repository.get_case_patient(case_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="该病例尚未关联患者")
    return patient


@router.put("/cases/{case_id}", dependencies=[Depends(require_case_owner)])
async def update_case(case_id: str, payload: CaseUpdateRequest, app: Runtime, if_match: str | None = Header(None)) -> dict[str, Any]:
    try:
        return app.services.repository.update_case_record(
            case_id, payload.model_dump(exclude_unset=True, mode="json"),
            expected_version=if_match.strip('"') if if_match else None,
        )
    except StaleVisitVersion as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise http_error(exc) from exc


@router.delete("/cases/{case_id}", dependencies=[Depends(require_case_owner)])
async def delete_case(
    case_id: str, payload: CaseDeleteRequest, app: Runtime,
    user: dict = Depends(require_user),
) -> dict[str, Any]:
    if payload.confirm_case_id != case_id:
        raise HTTPException(status_code=409, detail="病例编号确认不匹配")
    try:
        app.services.cases.delete(case_id, int(user["id"]))
        return {"status": "deleted", "case_id": case_id, "reports_and_image_deleted": True}
    except Exception as exc:
        raise http_error(exc) from exc


@router.get("/cases/{case_id}/image", dependencies=[Depends(require_case_owner)])
async def get_case_image(
    case_id: str, app: Runtime, user: dict = Depends(require_user),
) -> Response:
    try:
        if not app.services.repository.case_belongs_to_user(case_id, int(user["id"])):
            raise KeyError("病例不存在或当前账号无权访问")
        path = app.services.cases.get_local_image_path(case_id)
        return lesion_image_response(path)
    except Exception as exc:
        raise http_error(exc) from exc


@router.get("/cases/{case_id}/privacy", response_model=PrivacyReport, dependencies=[Depends(require_case_owner)])
async def get_privacy(case_id: str, app: Runtime) -> PrivacyReport:
    try:
        return app.services.privacy.report(case_id)
    except Exception as exc:
        raise http_error(exc) from exc
