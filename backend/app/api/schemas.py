from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.care.schemas import ClinicalMetadata


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PatientCreate(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    sex: Literal["男", "女", "其他"]
    age: int = Field(ge=0, le=130)
    outpatient_no: str = Field(min_length=1, max_length=80)
    phone: str = Field(default="", max_length=40)
    medical_history: str = Field(default="", max_length=3000)
    allergy_history: str = Field(default="", max_length=2000)


class AgentDocumentUpdateRequest(StrictModel):
    content: str = Field(min_length=1, max_length=60000)
    title: str = Field(default="", max_length=160)


class VisitNote(StrictModel):
    visit_type: Literal["first", "followup"] = "first"
    template_version: Literal["skin-first@1", "skin-followup@1"] | None = None
    followup_interval: str = Field(default="", max_length=3000)
    present_illness: str = Field(default="", max_length=5000)
    morphology: str = Field(default="", max_length=120)
    distribution: str = Field(default="", max_length=120)
    examination: str = Field(default="", max_length=5000)
    investigations: str = Field(default="", max_length=3000)
    assessment: str = Field(default="", max_length=3000)
    plan: str = Field(default="", max_length=3000)


    @model_validator(mode="after")
    def versioned(self):
        version = "skin-followup@1" if self.visit_type == "followup" else "skin-first@1"
        if self.template_version and self.template_version != version:
            raise ValueError("模板版本与就诊类型不匹配")
        self.template_version = version
        return self


class OutpatientCase(PatientCreate):
    lesion_site: str = Field(default="", max_length=120)
    chief_complaint: str = Field(min_length=1, max_length=5000)
    visit_note: VisitNote


class CaseUpdateRequest(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    sex: Literal["男", "女", "其他"] | None = None
    age: int | None = Field(default=None, ge=0, le=130)
    outpatient_no: str | None = Field(default=None, min_length=1, max_length=80)
    phone: str | None = Field(default=None, max_length=40)
    medical_history: str | None = Field(default=None, max_length=3000)
    allergy_history: str | None = Field(default=None, max_length=2000)
    lesion_site: str | None = Field(default=None, max_length=120)
    chief_complaint: str | None = Field(default=None, max_length=5000)
    clinical_profile: ClinicalMetadata | None = None
    visit_note: VisitNote | None = None


class CaseDeleteRequest(StrictModel):
    confirm_case_id: str


class FolderCreateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: str | None = Field(default=None, max_length=64)


class WorkspaceMoveRequest(StrictModel):
    resource_type: Literal["case", "document"]
    resource_id: str = Field(min_length=1, max_length=100)
    folder_id: str | None = Field(default=None, max_length=64)


class AgentActionRequest(StrictModel):
    action_id: str = Field(min_length=1, max_length=80)
    phenotype_status: Literal["present", "absent"] | None = None
