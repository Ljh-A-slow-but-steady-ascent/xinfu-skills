"""Read one authorized R4 encounter and its patient from the configured hospital."""
import os
import re
from datetime import date

import httpx
from fastapi import HTTPException
from backend.app.services.privacy.network import hospital_endpoint

ID = re.compile(r"[A-Za-z0-9.-]{1,64}")


def config(user_id):
    base = os.getenv("XINFU_FHIR_URL", "")
    token = os.getenv(f"XINFU_FHIR_TOKEN_{user_id}", "")
    system = os.getenv("XINFU_FHIR_VISIT_IDENTIFIER_SYSTEM", "")
    if base and token and system:
        return hospital_endpoint(base), token, system
    return None


def read_encounter(user_id, encounter_id):
    settings = config(user_id)
    if not settings:
        raise HTTPException(503, "当前账号尚未连接院内门诊系统")
    base, token, identifier_system = settings
    def read(client, kind, id):
        if not ID.fullmatch(id) or id in {".", ".."}:
            raise ValueError("院内资源编号无效")
        r = client.get(f"{base}/{kind}/{id}")
        if r.status_code in {401, 403, 404}:
            raise HTTPException(404, "未找到当前账号可读取的就诊记录")
        r.raise_for_status()
        data = r.json()
        if data.get("resourceType") != kind or data.get("id") != id:
            raise ValueError("院内资源与申请的记录不匹配")
        return data
    try:
        with httpx.Client(timeout=6, trust_env=False, follow_redirects=False, headers={
                "Authorization": "Bearer " + token, "Accept": "application/fhir+json"}) as client:
            visit = read(client, "Encounter", encounter_id)
            ref = visit.get("subject", {}).get("reference", "")
            if not ref.startswith("Patient/"):
                raise ValueError("就诊缺少院内患者引用")
            patient = read(client, "Patient", ref.removeprefix("Patient/"))
        names = patient.get("name") or [{}]
        name = next((n for n in names if n.get("use") == "official"), names[0])
        dob = patient.get("birthDate", "")
        age = None
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dob):
            birth = date.fromisoformat(dob)
            today = date.fromisoformat(visit["period"]["start"][:10]) if visit.get("period", {}).get("start") else date.today()
            age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
        return dict(name=name.get("text") or (name.get("family", "") + "".join(name.get("given", []))),
                    sex={"male": "男", "female": "女", "other": "其他"}.get(patient.get("gender"), ""),
                    age=age, outpatient_no=next((i["value"] for i in visit.get("identifier", [])
                    if i.get("system") == identifier_system and i.get("value")), ""))
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, "院内门诊服务返回了无法读取的记录") from exc
