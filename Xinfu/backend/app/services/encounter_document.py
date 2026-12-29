"""Build editable visit documents from the current clinician-owned record."""
from __future__ import annotations

import json
from urllib.parse import urlencode

from sqlalchemy import select

from backend.app.database.models import AgentRunRecord, EncounterLinkRecord


VISIT_REPORT_TITLE = "皮肤科就诊报告"


def _reference_link(citation):
    if citation.get("index_version") and citation.get("id"):
        return "/#knowledge?" + urlencode({
            "chunk": citation["id"], "index": citation["index_version"],
        })
    if citation.get("graph_version") and citation.get("id"):
        link = citation.get("workbench_url", "")
        if link.startswith("/#knowledge?") and not any(char in link for char in " \r\n()"):
            return link
    return ""


def build_report(services, db, case_id, user_id, patient):
    """Use the local chart and evidence already read for this visit."""
    note = patient.get("visit_note") or {}
    link = db.get(EncounterLinkRecord, case_id)
    visit_number = link.visit_number if link else case_id
    title = VISIT_REPORT_TITLE
    lines = [
        f"# {title}", "",
        f"患者：{patient['name']}　·　{patient['sex']}　·　{patient['age']} 岁",
        f"就诊号：{visit_number}", "",
    ]
    fields = [
        ("主诉", patient.get("chief_complaint")), ("现病史", note.get("present_illness")),
        ("既往史", patient.get("medical_history")), ("过敏史", patient.get("allergy_history")),
        ("病灶部位", patient.get("lesion_site")), ("专科查体", note.get("examination")),
        ("皮损形态", note.get("morphology")), ("分布", note.get("distribution")),
        ("辅助检查", note.get("investigations")), ("临床评估", note.get("assessment")),
        ("诊疗与随访计划", note.get("plan")),
    ]
    for label, value in fields:
        if value:
            lines.extend([f"## {label}", value, ""])

    observations = services.phenotypes.observations(case_id, db=db)
    confirmed = [item for item in observations if item["status"] in {"present", "absent"}]
    if confirmed:
        lines.extend(["## 已核对表型", ""])
        for item in confirmed:
            status = "已确认有" if item["status"] == "present" else "明确无"
            lines.append(f"- {item['label']}（{item['hpo_id']}）· {status}")
        lines.append("")

    latest = db.scalars(select(AgentRunRecord.state_json).where(
        AgentRunRecord.case_id == case_id, AgentRunRecord.user_id == user_id,
        AgentRunRecord.status == "COMPLETED",
    ).order_by(AgentRunRecord.updated_at.desc()).limit(25))
    references = {}
    for state in latest:
        for citation in json.loads(state).get("citations") or []:
            url = _reference_link(citation)
            if url:
                references.setdefault(url, citation.get("title") or citation["id"])
        if len(references) >= 8:
            break
    if references:
        lines.extend(["## 本次就诊查阅资料", ""])
        for url, label in list(references.items())[:8]:
            label = " ".join(label.split()).replace("[", r"\[").replace("]", r"\]")
            lines.append(f"- [{label}]({url})")

    return title, "\n".join(lines).strip() + "\n"
