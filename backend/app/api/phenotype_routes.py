"""Authenticated case phenotype and independent ranking endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.app.api.dependencies import Runtime
from backend.app.api.responses import http_error
from backend.app.auth import require_user
from backend.app.services.knowledge.phenotypes import StaleRankingError

router = APIRouter(tags=["case phenotypes"])
User = Annotated[dict, Depends(require_user)]


class PhenotypeConfirmation(BaseModel):
    status: Literal["present", "absent", "pending"]
    source_type: Literal["clinician", "history", "graph"] = "clinician"
    source_text: str = Field(default="", max_length=2000)
    evidence_id: str = Field(default="", max_length=190)
    ranking_job_id: str | None = Field(default=None, pattern=r"^LIR-[a-f0-9]{32}$")


def _case_service(app, case_id, user):
    if not app.services.repository.case_belongs_to_user(case_id, int(user["id"])):
        raise HTTPException(404, "病例不存在")
    return app.services.phenotypes


@router.get("/cases/{case_id}/phenotypes")
def case_phenotypes(case_id: str, app: Runtime, user: User):
    return _case_service(app, case_id, user).state(case_id)


@router.get("/cases/{case_id}/phenotypes/suggestions")
def phenotype_suggestions(case_id: str, app: Runtime, user: User,
                          proposed_id: str = Query("", max_length=24), excerpt_ref: str = Query("", max_length=64)):
    service = _case_service(app, case_id, user)
    suggested = service.suggestions(case_id, proposed_id=proposed_id, excerpt_ref=excerpt_ref) if proposed_id else []
    seen = {item["hpo_id"] for item in suggested}
    suggestions = [*suggested, *(item for item in service.suggestions(case_id) if item["hpo_id"] not in seen)]
    return {"suggestions": suggestions, "questions": service.questions(case_id),
            "starter_features": [] if suggestions else service.starter_features(case_id)}


@router.put("/cases/{case_id}/phenotypes/{hpo_id}")
def confirm_phenotype(case_id: str, hpo_id: str, body: PhenotypeConfirmation, app: Runtime, user: User):
    service = _case_service(app, case_id, user)
    try:
        return service.confirm(case_id, hpo_id, user_id=int(user["id"]), **body.model_dump())
    except StaleRankingError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise http_error(exc) from exc


@router.post("/cases/{case_id}/phenotype-rankings", status_code=202)
def rank_phenotypes(case_id: str, app: Runtime, user: User, retry: bool = False):
    service = _case_service(app, case_id, user)
    try:
        return service.start(case_id, retry=retry)
    except ValueError as exc:
        raise http_error(exc) from exc


@router.get("/cases/{case_id}/phenotype-rankings/{job_id}")
def phenotype_ranking(case_id: str, job_id: str, app: Runtime, user: User):
    job = _case_service(app, case_id, user).get_job(case_id, job_id)
    if job is None:
        raise HTTPException(404, "排序记录不存在")
    return job
