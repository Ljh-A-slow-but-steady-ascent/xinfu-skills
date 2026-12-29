"""One local case is the encounter, including the simulated hospital adapter."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.database.models import (
    AgentDocumentRecord, AgentRunRecord, CasePatientRecord, CasePhenotypeRecord, EncounterActivityRecord,
    EncounterLinkRecord, EncounterMaterialRecord, EncounterReceiptRecord, PhenotypeRankingRecord, ReportRecord,
)
from backend.app.harness.dsh_plugins import case_token
from backend.app.services.encounter_ocr import simulated_scan
from backend.app.services.rare_disease_service import replay_public_bcc

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = {"SIM-DERM-0101": ("初诊", "first"), "SIM-DERM-0102": ("复诊", "followup")}


def simulation_enabled():
    return os.getenv("XINFU_ENCOUNTER_SIM", "0") == "1"


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def template(note):
    return note.get("template_version") or ("skin-followup@1" if note.get("visit_type") == "followup" else "skin-first@1")


def activity(db, case_id, kind, payload, *, material_id=None, activity_id=None):
    record = EncounterActivityRecord(activity_id=activity_id or uuid4().hex, case_id=case_id,
                                     kind=kind, material_id=material_id,
                                     payload_json=json.dumps(payload, ensure_ascii=False))
    db.add(record)
    return record


def material(db, case_id, kind, filename, media, raw, metadata=None):
    material_id = uuid4().hex
    values = dict(metadata or {})
    if kind == "photo":
        values.setdefault("lesion_id", material_id)
    row = EncounterMaterialRecord(material_id=material_id, case_id=case_id, kind=kind, filename=filename,
                                  media_type=media, sha256=hashlib.sha256(raw).hexdigest(), data=raw,
                                  metadata_json=json.dumps(values, ensure_ascii=False))
    db.add(row)
    activity(db, case_id, "material", {"filename": filename, "kind": kind}, material_id=row.material_id)
    return row


def start_simulation(repo, user_id, external_id):
    if external_id not in EXAMPLES or not simulation_enabled():
        raise KeyError("模拟就诊不存在")
    query = select(EncounterLinkRecord).where(EncounterLinkRecord.user_id == user_id,
                                              EncounterLinkRecord.external_id == external_id)
    try:
        with repo.sessions.begin() as db:
            existing = db.scalar(query)
            if existing:
                return existing.case_id
            title, kind = EXAMPLES[external_id]
            fields = {
                "name": "林晓岚（虚构）", "outpatient_no": f"SIM-P104-{user_id}", "sex": "女", "age": 42,
                "phone": "", "medical_history": "", "allergy_history": "", "lesion_site": "左面颊",
                "chief_complaint": "左面颊皮损约三个月。",
                "visit_note": {"visit_type": kind, "template_version": template({"visit_type": kind}),
                               "present_illness": "", "examination": "左面颊可见单个丘疹。"},
            }
            case_id = repo.create_outpatient_case(fields, user_id, db=db)
            db.add(EncounterLinkRecord(case_id=case_id, user_id=user_id, external_id=external_id,
                                       visit_number=external_id, source="simulation"))
            activity(db, case_id, "launch", {"source": "模拟院内工作站", "visit_number": external_id,
                                             "summary": title + " · 左面颊皮损"})
            material(db, case_id, "scan", "模拟转诊单原页.png", "image/png", simulated_scan())
            filename = ROOT / "frontend/public/review/cases/case-b.png"
            if filename.is_file():
                photo = material(db, case_id, "photo", "公开教学皮损样例.png", "image/png", filename.read_bytes(),
                                 {"site": "左面颊", "long_mm": 6, "short_mm": 4, "fixture": True})
                replay = replay_public_bcc()
                activity(db, case_id, "visual_replay", {"tool": "PAD 批量推理归档", "source": "公开样例历史推理",
                         "version": replay["model_version"], "candidate_set": replay["candidate_set"],
                         "input_sha256": photo.sha256, "predictions": replay["top_predictions"]},
                         material_id=photo.material_id)
            # Imported clinical fact from the explicitly fictional encounter.
            db.add(CasePhenotypeRecord(case_id=case_id, hpo_id="HP:0000992", label="皮肤光敏",
                                      status="present", source_type="clinician", source_text="模拟转诊摘要已确认",
                                      evidence_id="", knowledge_version="", updated_by=user_id))
            activity(db, case_id, "phenotype", {"hpo_id": "HP:0000992", "label": "皮肤光敏",
                                               "before": None, "after": "present", "source": "模拟转诊摘要"})
            return case_id
    except IntegrityError:
        with repo.sessions() as db:
            existing = db.scalar(query)
            if existing:
                return existing.case_id
        raise


def material_public(row):
    return {"id": row.material_id, "kind": row.kind, "filename": row.filename, "media_type": row.media_type,
            "sha256": row.sha256, "metadata": json.loads(row.metadata_json), "created_at": row.created_at.isoformat()}


def activity_public(row):
    return {"id": row.activity_id, "kind": row.kind, "material_id": row.material_id,
            "data": json.loads(row.payload_json), "created_at": row.created_at.isoformat()}


def save_measurements(db, row, values):
    old = json.loads(row.metadata_json)
    previous = {key: old.get(key) for key in values}
    if previous == values:
        return
    group = old.get("lesion_id") or row.material_id
    photos = db.scalars(select(EncounterMaterialRecord).where(
        EncounterMaterialRecord.case_id == row.case_id, EncounterMaterialRecord.kind == "photo"))
    for photo in photos:
        linked = json.loads(photo.metadata_json)
        if (linked.get("lesion_id") or photo.material_id) == group:
            photo.metadata_json = json.dumps({**linked, **values}, ensure_ascii=False)
    activity(db, row.case_id, "measurements", {**values, "previous": previous}, material_id=row.material_id)


def receipt_public(row):
    return {"receipt_id": row.receipt_id, "case_id": row.case_id, "version": row.case_version,
            "status": "accepted", "received_at": row.created_at.isoformat(), **{
                key: value for key, value in json.loads(row.snapshot_json).items()
                if key in {"visit_number", "template_version", "source"}
            }}


def _evidence_state(services, db, case_id, user_id, *, lock=False):
    seal = case_token(services, case_id, user_id, db=db, lock=lock)
    attachment = list(db.scalars(select(EncounterMaterialRecord).where(
        EncounterMaterialRecord.case_id == case_id).order_by(EncounterMaterialRecord.material_id)))
    reports = list(db.scalars(select(ReportRecord).where(ReportRecord.case_id == case_id,
                                                        ReportRecord.created_by == user_id)))
    identifies = [[row.report_id, row.status, row.updated_at.isoformat()] for row in reports]
    return digest([seal, [[row.material_id, row.sha256, row.metadata_json] for row in attachment],
                   sorted(identifies)]), attachment, reports


def read_encounter(services, case_id, user_id):
    repo = services.repository
    with repo.sessions() as db:
        version, attachments, reports = _evidence_state(services, db, case_id, user_id)
        note_version = repo.case_version(case_id, db=db)
        link = db.get(EncounterLinkRecord, case_id)
        entries = list(db.scalars(select(EncounterActivityRecord).where(
            EncounterActivityRecord.case_id == case_id, EncounterActivityRecord.kind != "assistant_turn"
        ).order_by(EncounterActivityRecord.created_at.desc())))
        history = list(db.scalars(select(EncounterReceiptRecord).where(
            EncounterReceiptRecord.case_id == case_id).order_by(EncounterReceiptRecord.created_at.desc())))
        docs = db.scalars(select(AgentDocumentRecord).where(AgentDocumentRecord.case_id == case_id,
                                                            AgentDocumentRecord.user_id == user_id)
                          .order_by(AgentDocumentRecord.updated_at.desc()))
        historical = [{"id": row.document_id, "title": row.title, "filename": row.filename,
                       "revision": row.revision} for row in docs]
        rankings = db.scalars(select(PhenotypeRankingRecord).where(
            PhenotypeRankingRecord.case_id == case_id, PhenotypeRankingRecord.status == "COMPLETED"
        ).order_by(PhenotypeRankingRecord.updated_at.desc()).limit(2)).all()
        rank_pairs = [{"job_id": row.job_id, "snapshot": row.snapshot, "input": json.loads(row.input_json),
                       "result": json.loads(row.result_json)} for row in rankings]
        patient = repo.get_case_patient(case_id, db=db)
        observations = services.phenotypes.observations(case_id, db=db)
        runs = repo.clinical_agent_runs(user_id, case_id, include_assistant=False)
        by_run = {r["run_id"]: r for r in runs}
        timeline = [activity_public(row) for row in entries]
        for item in timeline:
            if item["kind"] == "visual_run":
                run = by_run.get(item["data"]["run_id"])
                if run:
                    package = run["state"].get("package") or {}
                    item["data"].update(status=run["status"], predictions=package.get("top_predictions", []))
        run_meta = [{"id": r["run_id"], "status": r["status"], "node": r["current_node"],
                     "created_at": r["created_at"], "model": r["state"].get("model")} for r in runs]
        return {
            "case_id": case_id, "visit_number": link.visit_number if link else case_id,
            "source": link.source if link else "local", "version": version, "note_version": note_version, "patient": patient,
            "workspace_visible": not repo.is_fixture_case(case_id, db=db),
            "template_version": template(patient.get("visit_note", {})),
            "materials": [material_public(row) for row in reversed(attachments)],
            "timeline": timeline,
            "receipts": [receipt_public(row) for row in history],
            "reports": [{key: value for key, value in repo._report_public(row).items() if key != "content"} for row in reports],
            "observations": observations, "rankings": rank_pairs, "documents": historical, "runs": run_meta,
        }


def submit_encounter(services, case_id, user_id, expected_version):
    repo = services.repository
    with repo.sessions.begin() as db:
        version, attachments, reports = _evidence_state(services, db, case_id, user_id, lock=True)
        prior = db.scalar(select(EncounterReceiptRecord).where(
            EncounterReceiptRecord.case_id == case_id, EncounterReceiptRecord.case_version == expected_version))
        if prior:
            return receipt_public(prior)
        if expected_version != version:
            raise ValueError("就诊记录已更新，请刷新后重新核对")
        link = db.get(EncounterLinkRecord, case_id)
        record = db.get(CasePatientRecord, case_id)
        note = json.loads(record.visit_note_json)
        snapshot = {"visit_number": link.visit_number if link else case_id,
                    "source": link.source if link else "local", "template_version": template(note),
                    "patient_id": record.patient_id, "chief_complaint": record.chief_complaint, "visit_note": note,
                    "materials": [material_public(row) for row in attachments],
                    "observations": services.phenotypes.observations(case_id, db=db),
                    "report_revisions": [{"id": row.report_id, "status": row.status, "updated_at": row.updated_at.isoformat(),
                                          "sha256": hashlib.sha256(row.content.encode()).hexdigest()} for row in reports]}
        prefix = "SIM-RCPT" if link and link.source == "simulation" else "RCPT"
        receipt = EncounterReceiptRecord(receipt_id=f"{prefix}-{digest([case_id, version])[:16].upper()}",
                                          case_id=case_id, case_version=version, submitted_by=user_id,
                                          snapshot_json=json.dumps(snapshot, ensure_ascii=False))
        db.add(receipt)
        activity(db, case_id, "receipt", {"receipt_id": receipt.receipt_id, "version": version})
        db.flush()
        return receipt_public(receipt)
