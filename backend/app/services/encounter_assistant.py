"""Local encounter lookups and reviewable writes for the clinician's case assistant."""
from __future__ import annotations

import json
import re
from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, select

from backend.app.api.schemas import CaseUpdateRequest
from backend.app.database.models import (
    AgentDocumentRecord, AgentEventRecord, AgentRunRecord, AssistantConversationRecord, CasePatientRecord, CaseRecord,
    EncounterActivityRecord, EncounterLinkRecord, EncounterMaterialRecord,
)
from backend.app.services import encounter as visits
from backend.app.services.encounter_document import VISIT_REPORT_TITLE, build_report
from backend.app.services.knowledge.candidates import PAD_LABELS


VISIT_FIELDS = {
    "主诉": "chief_complaint", "现病史": "present_illness", "专科查体": "examination",
    "皮损形态": "morphology", "病灶部位": "lesion_site", "分布": "distribution",
    "辅助检查": "investigations", "临床评估": "assessment", "诊疗与随访计划": "plan",
}
OTHER_FIELDS = {"既往史": "medical_history", "过敏史": "allergy_history"}
CASE_FIELDS = {"chief_complaint", "lesion_site"}
AXES = {"长径": "long_mm", "短径": "short_mm"}
DEFAULT_CONVERSATION = "default"
CONVERSATION_PREFIX = "chat_"
IDENTITY = {
    "name": ("姓名", r"姓名|名字|(?:患者|病人|她|他|这位|这人).{0,5}叫(?:什么|啥)|叫什么名字"),
    "age": ("年龄", r"年龄|几岁|多大年纪|今年多大|(?:患者|病人|她|他|这位)(?:有|现在|今年)?多大"),
    "sex": ("性别", r"性别|男的还是女的|是男是女|男还是女"),
    "outpatient_no": ("门诊号", r"门诊号|病历号"),
    "visit_number": ("就诊号", r"就诊号|就诊编号|本次编号"),
}
NOTE_ALIASES = {
    "主诉": r"为什么(?:来|就诊)|什么原因(?:来|就诊)|(?:来|来看|来看诊)(?:干嘛|做什么|看什么|看啥|是因为什么)|来看什么|就诊原因|来诊原因|哪里不舒服|来医院干什么",
    "现病史": r"怎么(?:开始|发病|起病)|(?:从|是)?什么时候(?:开始|出现)|持续(?:了)?多久|病情经过|病史经过|哪里开始|多久了",
    "既往史": r"以前(?:得|有|患)过|之前(?:得|有|患)过|基础病|既往病史",
    "过敏史": r"过敏|对什么药过敏",
    "病灶部位": r"(?:皮损|病灶|疹子|斑|痣).{0,5}(?:在哪|在什么位置|长在|长哪)|哪里长了",
    "专科查体": r"查体|体格检查",
    "皮损形态": r"(?:病灶|皮损|疹子)(?:是什么样|长什么样)",
    "辅助检查": r"做过什么检查|查过什么|检查记录|化验",
    "临床评估": r"初步(?:判断|诊断)|诊断是什么|诊断结果|医生(?:是)?怎么(?:评估|判断)|医生考虑什么",
    "诊疗与随访计划": r"怎么随访|随访安排|下一次复诊|什么时候复诊|治疗计划|怎么安排",
}
PHOTO_QUESTION = re.compile(r"照片|图片|皮损图|这张图|图里|图中|皮损候选|图像|识图|拍的")
PHOTO_RESULT = re.compile(r"候选|分析|结果|识别|看(?:出|到|见)|照(?:的|片)(?:上|里)|是(?:什么|啥)(?!时候)|像(?:什么|啥)|有(?:什么|啥)|图里|图中")
MEASUREMENT_TERMS = ("测量", "长径", "短径", "尺寸", "大小", "多大", "多少毫米", "增大", "缩小")
LOOKUP_TERMS = {
    "note": (*VISIT_FIELDS, *OTHER_FIELDS, "病程", "病历", "症状", "复诊记录", "就诊经过"),
    "measurements": (*MEASUREMENT_TERMS, "直径", "量过", "尺寸"),
    "phenotypes": ("表型", "已确认", "待核对", "明确无", "临床线索"),
    "materials": ("材料", "扫描件", "摘录", "照片", "附件", "皮损候选", "图像分析", "检测结果"),
    "reports": ("报告", "定稿", "草稿"),
}
EVIDENCE_QUESTION = re.compile(r"线索|证据|依据|出处|来源|引用|为什么.*(?:判断|候选|排序)")
OVERVIEW_QUESTION = re.compile(r"总结|概括|梳理|概览|综合|整体情况|有(?:哪|什么)问题|(?:病情|情况|现在)怎么样")
FOLLOW_UP = re.compile(r"上次|上回|之前|这次|本次|初诊|变化|刚才|前面|继续|展开|详细|还有|它|这些|这个|那(?:么|个|条)|呢[？?。]?$|说明白|再说一遍|^(?:那)?(?:为什么|怎么判断)[？?。\s]*$")
LOOKUP_PERIODS = {
    "initial": "初诊", "prior": "上次", "current": "本次", "comparison": "本次与上次对比",
}
NOTE_EDIT = re.compile(r"(?P<field>" + "|".join(VISIT_FIELDS) +
                       r")\s*(?P<verb>改为|修改为|更新为|更正为|补充|追加|增加|写为|改成)\s*[:：]?\s*(?P<value>.+)")
AXIS_EDIT = re.compile(r"(长径|短径)\s*(?:改为|修改为|更新为|更正为|设为|写为|改成)\s*"
                       r"(\d+(?:\.\d+)?)\s*(毫米|厘米|mm|cm)(?![a-z])", re.IGNORECASE)
NOTE_PREFIX = re.compile(r"^\s*(?:并|同时|再)?\s*(?:请|帮我|把|将)*\s*(补充|追加|增加)\s*("
                         + "|".join(VISIT_FIELDS) + r")\s*[:：]?\s*(.+)")
HISTORY_APPEND = re.compile(r"^(?:并|同时|再)?\s*(?:补充|追加)(?:病史)?\s*[:：]?\s*(.+)")
EDIT_INTENT = re.compile(r"改为|修改为|更新为|更正为|设为|改成|补充|追加|写为|删除|清除|更改|把.*(?:改|更新)")
CASE_REFERENCE = re.compile(
    r"(?:(?:这位|这个|这名|该|本|当前|我的|他的|她的|患者的)(?:病例|病历|患者|病人|病史|就诊|照片|扫描件|报告)"
    r"|(?:本次|这次|上次|上回|前次)(?:的)?(?:就诊|主诉|现病史|测量|长径|短径|表型|记录|照片|材料|报告)"
    r"|本例|这个人|这张(?:照片|图|扫描件)|"
    r"(?:门诊号|就诊号|病历号|身份证号|联系电话|患者姓名|姓名|主诉|现病史|既往史)\s*[:：]"
    r"|\b(?:CASE|PAT|RPT)_[\da-f]+\b)", re.I)
GENERAL_QUESTION = re.compile(
    r"(?:^(?:你好|您好|嗨|在吗|早上好|晚上好|谢谢|hi\b|hello\b|thanks\b|你是谁|你叫什么|你能做什么|"
    r"你能帮我做什么|介绍一下你自己|什么是|为什么|怎么理解|如何理解|请解释|解释一下|再举|举个例子|讲个|"
    r"请计算|算一下|what is\b|why\b)|^[\d\s()+\-×*/÷.]+[=?？。]?$|"
    r"是什么|是什么意思|有何区别|有什么区别|怎么计算|在哪(?:里|个国家)|几等于几|等于几)", re.I)
RECORD_QUESTION = re.compile(
    r"^(?:请问[，, ]*)?(?:主诉|现病史|病灶部位|既往史|过敏史|病例报告)(?:是什么|写了|记录了)"
    r"|(?:照片|扫描件|病历)\s*(?:里|中|的)(?:写|记|显示)"
    r"|照片分析结果|扫描件提取结果")


def _case_turns(case_id):
    return select(EncounterActivityRecord).where(
        EncounterActivityRecord.case_id == case_id, EncounterActivityRecord.kind == "assistant_turn")


def _turns(case_id, conversation_id):
    return _case_turns(case_id).where(
        EncounterActivityRecord.conversation_id == (None if conversation_id == DEFAULT_CONVERSATION else conversation_id))


def _conversation(db, user_id, case_id, conversation_id):
    key = _legacy_key(user_id, case_id) if conversation_id == DEFAULT_CONVERSATION else conversation_id
    row = db.get(AssistantConversationRecord, key)
    if (row is None and conversation_id != DEFAULT_CONVERSATION) or (
        row is not None and (row.user_id != user_id or row.case_id != case_id or row.deleted_at is not None)
    ):
        raise KeyError("对话不存在")
    return row


def _legacy_key(user_id, case_id):
    return f"legacy_{user_id}_{case_id or 'general'}"


def _conversation_public(row):
    return {"id": row.conversation_id, "title": row.title or "新对话"}


def _touch_conversation(row, text):
    if not row.title:
        summary = " ".join(text.split())
        row.title = summary[:30] + ("…" if len(summary) > 30 else "")
    row.updated_at = datetime.utcnow()


def conversations(repo, user_id, case_id=None, *, focus_turn=None):
    with repo.sessions() as db:
        if case_id:
            repo.case_version(case_id, db=db, owner=user_id)
        rows = db.scalars(select(AssistantConversationRecord).where(
            AssistantConversationRecord.user_id == user_id, AssistantConversationRecord.case_id == case_id,
            AssistantConversationRecord.deleted_at.is_(None),
            AssistantConversationRecord.conversation_id.startswith(CONVERSATION_PREFIX),
        ).order_by(AssistantConversationRecord.updated_at.desc(), AssistantConversationRecord.conversation_id)).all()
        selected = None
        if case_id and focus_turn:
            turn = db.scalar(_case_turns(case_id).where(EncounterActivityRecord.activity_id == focus_turn))
            if turn:
                selected = turn.conversation_id or DEFAULT_CONVERSATION
        items = [_conversation_public(row) for row in rows]
        legacy = db.get(AssistantConversationRecord, _legacy_key(user_id, case_id))
        if legacy is None or legacy.deleted_at is None:
            items.append({"id": DEFAULT_CONVERSATION, "title": legacy.title if legacy and legacy.title else "原对话"})
        if selected not in {item["id"] for item in items}:
            selected = None
        return {"items": items, "selected": selected}


def create_conversation(repo, user_id, case_id=None):
    with repo.sessions.begin() as db:
        if case_id:
            repo.case_version(case_id, db=db, owner=user_id, lock=True)
        row = AssistantConversationRecord(conversation_id=CONVERSATION_PREFIX + uuid4().hex, user_id=user_id, case_id=case_id)
        db.add(row)
        db.flush()
        return _conversation_public(row)


def general_conversation(repo, user_id, conversation_id, *, title=None):
    # Earlier clients already use account-scoped, client-generated IDs.
    if conversation_id != DEFAULT_CONVERSATION and not conversation_id.startswith(CONVERSATION_PREFIX):
        return []
    with repo.sessions.begin() as db:
        row = _conversation(db, user_id, None, conversation_id)
        if row and title:
            _touch_conversation(row, title)
        return json.loads(row.base_json) if row and row.base_json else []


def delete_conversation(repo, user_id, conversation_id, case_id=None):
    scope = "assistant-case:" if case_id else "assistant-public:"
    with repo.sessions.begin() as db:
        if case_id:
            repo.case_version(case_id, db=db, owner=user_id, lock=True)
        row = _conversation(db, user_id, case_id, conversation_id)
        if row is None:
            row = AssistantConversationRecord(conversation_id=_legacy_key(user_id, case_id),
                                              user_id=user_id, case_id=case_id)
            db.add(row)
        thread = repo.agent_conversation_filter(scope + conversation_id)
        runs = select(AgentRunRecord).where(AgentRunRecord.user_id == user_id, AgentRunRecord.case_id == case_id, thread)
        saved = db.scalars(runs).all()
        if any(run.status == "RUNNING" for run in saved):
            raise RuntimeError("对话正在回复，请稍后再删除。")
        if saved:
            run_ids = [run.run_id for run in saved]
            db.execute(delete(AgentEventRecord).where(AgentEventRecord.run_id.in_(run_ids)))
            db.execute(delete(AgentRunRecord).where(AgentRunRecord.run_id.in_(run_ids)))
        if case_id:
            turns = _turns(case_id, conversation_id).with_only_columns(EncounterActivityRecord.activity_id)
            db.execute(delete(EncounterActivityRecord).where(EncounterActivityRecord.activity_id.in_(turns)))
        row.deleted_at = datetime.utcnow()
        row.title = ""
        row.base_json = None


def rename_conversation(repo, user_id, conversation_id, title, case_id=None):
    with repo.sessions.begin() as db:
        if case_id:
            repo.case_version(case_id, db=db, owner=user_id, lock=True)
        row = _conversation(db, user_id, case_id, conversation_id)
        if row is None:
            row = AssistantConversationRecord(conversation_id=_legacy_key(user_id, case_id),
                                              user_id=user_id, case_id=case_id)
            db.add(row)
        row.title = title.strip()
        return {"id": conversation_id, "title": row.title}


def restore_conversation(repo, user_id, conversation_id, turn_id, case_id=None, *, public_turns=None):
    with repo.sessions.begin() as db:
        if case_id:
            repo.case_version(case_id, db=db, owner=user_id, lock=True)
        _conversation(db, user_id, case_id, conversation_id)
        if case_id:
            rows = db.scalars(_turns(case_id, conversation_id).order_by(
                EncounterActivityRecord.created_at, EncounterActivityRecord.activity_id)).all()
            turns = [{"id": row.activity_id, **json.loads(row.payload_json), "created_at": row.created_at} for row in rows]
        else:
            turns = [item for item in public_turns or [] if item["status"] == "COMPLETED"]
        index = next((i for i, item in enumerate(turns) if item["id"] == turn_id), None)
        if index is None:
            raise KeyError("对话版本不存在")
        title = "回滚 · " + " ".join(turns[index]["question"].split())[:30]
        thread = AssistantConversationRecord(conversation_id=CONVERSATION_PREFIX + uuid4().hex,
                                             user_id=user_id, case_id=case_id, title=title)
        db.add(thread)
        if case_id:
            for turn in turns[:index + 1]:
                payload = {key: value for key, value in turn.items() if key not in {"id", "created_at"}}
                if (payload.get("action") or {}).get("status") == "pending":
                    payload["action"]["status"] = "dismissed"
                row = visits.activity(db, case_id, "assistant_turn", payload)
                row.conversation_id = thread.conversation_id
                row.created_at = turn["created_at"]
        else:
            thread.base_json = json.dumps(turns[:index + 1], ensure_ascii=False)
        db.flush()
        return _conversation_public(thread)


def _public(row):
    payload = json.loads(row.payload_json)
    payload.pop("context", None)
    payload.pop("agent_text", None)
    if payload["action"]:
        action = payload["action"]
        payload["action"] = {key: action[key] for key in ("status", "changes")}
    return {"id": row.activity_id, "created_at": row.created_at.isoformat(),
            "conversation_id": row.conversation_id or DEFAULT_CONVERSATION, **payload}


def history(repo, case_id, user_id, conversation_id=DEFAULT_CONVERSATION):
    with repo.sessions() as db:
        repo.case_version(case_id, db=db, owner=user_id)
        _conversation(db, user_id, case_id, conversation_id)
        rows = db.scalars(_turns(case_id, conversation_id).order_by(
            EncounterActivityRecord.created_at, EncounterActivityRecord.activity_id))
        return [_public(row) for row in rows]


def validate_case_conversation(repo, case_id, user_id, conversation_id):
    with repo.sessions() as db:
        repo.case_version(case_id, db=db, owner=user_id)
        _conversation(db, user_id, case_id, conversation_id)


def references_case(text):
    return bool(CASE_REFERENCE.search(text))


def is_general_question(repo, case_id, text):
    if len(text) > 240 or "\n" in text or references_case(text) or RECORD_QUESTION.search(text) or not GENERAL_QUESTION.search(text):
        return False
    if EDIT_INTENT.search(text) and any(key in text for key in (*VISIT_FIELDS, *OTHER_FIELDS, *AXES, "表型")):
        return False
    patient = repo.get_case_patient(case_id) or {}
    note = patient.get("visit_note") or {}
    identifiers = [patient.get(key) for key in ("name", "outpatient_no", "phone")]
    narrative = [patient.get("chief_complaint"), *(note.get(key) for key in ("present_illness", "examination"))]
    if any(value and len(value) >= 2 and value.casefold() in text.casefold() for value in identifiers):
        return False
    return not any(value and len(value) >= 8 and value in text for value in narrative)


def _photos(db, case_ids):
    groups = {}
    rows = db.scalars(select(EncounterMaterialRecord).where(
        EncounterMaterialRecord.case_id.in_(case_ids), EncounterMaterialRecord.kind == "photo"
    ).order_by(EncounterMaterialRecord.created_at, EncounterMaterialRecord.material_id))
    for row in rows:
        meta = json.loads(row.metadata_json)
        group = groups.setdefault(row.case_id, {})
        lesion_id = meta.get("lesion_id") or row.material_id
        prior = group.get(lesion_id)
        meta["photo_ids"] = [*(prior[1]["photo_ids"] if prior else []), row.material_id]
        group[lesion_id] = (row, meta)
    return groups


def _site_filter(items, text):
    named = [pair for pair in items if pair[1].get("site") and pair[1]["site"] in text]
    if not named:
        return items
    length = max(len(meta["site"]) for _, meta in named)
    return [pair for pair in named if len(pair[1]["site"]) == length]


def _source(case_id, label, text, *, tab="note", material_id=None, report_id=None):
    return {"case_id": case_id, "label": label, "text": text,
            "tab": tab, "material_id": material_id, "report_id": report_id}


def _measurement_source(row, meta, label, measured_at=None):
    date = (measured_at or row.created_at).date().isoformat()
    site = meta.get("site") or "未填写部位"
    text = "，".join(f"{title} {meta[field]:g} mm" for title, field in AXES.items()
                     if meta.get(field) is not None)
    return _source(row.case_id, f"{date} · {label} · {site}", text, tab="materials", material_id=row.material_id)


def _prior_visits(db, case_id):
    link, current = db.get(CasePatientRecord, case_id), db.get(CaseRecord, case_id)
    return db.scalars(select(CaseRecord).join(CasePatientRecord, CasePatientRecord.case_id == CaseRecord.case_id).where(
        CasePatientRecord.patient_id == link.patient_id, CaseRecord.created_at < current.created_at,
    ).order_by(CaseRecord.created_at.desc()).limit(10)).all()


def _measurement_events(db, photo_groups):
    photo_ids = {}
    for group, (photo, meta) in photo_groups.items():
        for photo_id in meta["photo_ids"]:
            photo_ids[photo_id] = group
    events = {}
    if photo_ids:
        rows = db.scalars(select(EncounterActivityRecord).where(
            EncounterActivityRecord.material_id.in_(photo_ids), EncounterActivityRecord.kind == "measurements"
        ).order_by(EncounterActivityRecord.created_at.desc()))
        for row in rows:
            events.setdefault(photo_ids[row.material_id], []).append(row)
    return events


def _measurements(db, case_id, prior, text, scope):
    groups = _photos(db, [case_id, *(row.case_id for row in prior)])
    lookup = {group: photo for photos in groups.values() for group, photo in photos.items()}
    events = _measurement_events(db, lookup)
    current = _site_filter(list(groups.get(case_id, {}).values()), scope)
    measured = [(row, meta) for row, meta in current if any(meta.get(key) is not None for key in AXES.values())]
    sources, changes = [], []
    compare = any(x in text for x in ("变化", "比", "增大", "缩小", "上次", "上回", "之前", "初诊"))
    previous_only = compare and not any(x in text for x in ("这次", "本次", "变化", "比", "增大", "缩小"))
    visits_in_order = list(reversed(prior)) if "初诊" in text else prior
    for row, meta in measured:
        site = meta.get("site")
        group = meta.get("lesion_id") or row.material_id
        updates = events.get(group, [])
        if not previous_only:
            sources.append(_measurement_source(row, meta, "本次测量", updates[0].created_at if updates else None))
        if not compare:
            continue
        previous = None
        if site and sum(data.get("site") == site for _, data in current) == 1:
            for visit in visits_in_order:
                matching = [(photo, data) for photo, data in groups.get(visit.case_id, {}).values() if data.get("site") == site]
                if len(matching) == 1 and any(matching[0][1].get(key) is not None for key in AXES.values()):
                    prev_photo, prev_meta = matching[0]
                    prev_events = events.get(prev_meta.get("lesion_id") or prev_photo.material_id, [])
                    previous = (prev_photo, prev_meta, "此前就诊测量", prev_events[0].created_at if prev_events else None)
                    break
        if not previous and updates and "初诊" not in text:
            last = json.loads(updates[0].payload_json)
            snapshot = last.get("previous") or (json.loads(updates[1].payload_json) if len(updates) > 1 else {})
            if any(snapshot.get(key) is not None for key in AXES.values()):
                previous = (row, snapshot, "本次就诊的前一版",
                            updates[1].created_at if len(updates) > 1 else row.created_at)
        if previous:
            before_photo, before, label, date = previous
            sources.append(_measurement_source(before_photo, before, label, date))
            if not previous_only:
                for title, key in AXES.items():
                    if before.get(key) is not None and meta.get(key) is not None:
                        delta = meta[key] - before[key]
                        changes.append(f"{site or '皮损'} · {title} {before[key]:g} → {meta[key]:g} mm（{delta:+.4g} mm）")
    if previous_only and not sources and not current:
        for visit in visits_in_order:
            sources = [_measurement_source(row, meta, "此前就诊测量")
                       for row, meta in _site_filter(list(groups.get(visit.case_id, {}).values()), scope)
                       if any(meta.get(key) is not None for key in AXES.values())]
            if sources:
                break
    if not sources:
        return "病例中没有找到这次查询所需的皮损测量。", []
    if changes:
        return ("\n".join(changes) + "\n跨次就诊按记录部位对照，可打开照片核对。", sources)
    if compare:
        return ("以下是此前记录的测量。" if previous_only else "以下是现有测量，缺少可对照的前次数据。"), sources
    return "当前就诊记录了以下皮损测量。", sources


def _read_section(services, db, case_id, user_id, patient, reports, text, scope, section, period=None):
    timing = LOOKUP_PERIODS[period] if period else text
    if section == "identity":
        label, _ = IDENTITY[scope]
        link = db.get(EncounterLinkRecord, case_id) if scope == "visit_number" else None
        value = (link.visit_number if link else case_id) if scope == "visit_number" else patient.get(scope)
        return (f"{label}：{value}{' 岁' if scope == 'age' else ''}" if value not in (None, "") else f"病历尚未记录{label}。"), []
    if section == "measurements":
        return _measurements(db, case_id, _prior_visits(db, case_id), timing, scope)
    if section == "phenotypes":
        items = services.phenotypes.observations(case_id, db=db)
        statuses = {"present": "已确认有", "absent": "明确无", "pending": "待核对"}
        state_filter = next((key for key, label in statuses.items() if label in text), None)
        sources = [_source(case_id, f"{statuses[item['status']]} · {item['label']}",
                           item.get("source_text") or item["hpo_id"], tab="phenotypes")
                   for item in items if state_filter in (None, item["status"])]
        return ("本次就诊记录的表型如下。" if sources else "没有符合问题的已记录表型。"), sources
    if section == "materials":
        snapshot = visits.read_encounter(services, case_id, user_id)
        photos = bool(PHOTO_QUESTION.search(scope))
        analyze = bool(PHOTO_RESULT.search(scope))
        if photos and analyze:
            items = {item["id"]: item for item in snapshot["materials"]}
            seen = set()
            sources = []
            for event in snapshot["timeline"]:
                material_id = event["material_id"]
                if event["kind"] != "visual_run" or material_id in seen:
                    continue
                predictions = event["data"].get("predictions")
                if not predictions or material_id not in items:
                    continue
                seen.add(material_id)
                labels = "、".join(PAD_LABELS.get(item.get("raw_label"), ("", item["label"]))[1]
                                   for item in predictions if item.get("label"))
                sources.append(_source(case_id, f"{items[material_id]['filename']} · 已保存分析候选",
                                       labels, tab="materials", material_id=material_id))
            return ("找到以下已有的照片分析记录。" if sources else "还没有照片分析结果。可在照片卡片发起分析。"), sources
        kinds = {"photo"} if photos else {"scan"} if any(term in scope for term in ("扫描件", "摘录")) else {"photo", "scan", "markdown"}
        sources = [_source(case_id, item["filename"], item["created_at"][:10],
                           tab="materials", material_id=item["id"])
                   for item in snapshot["materials"] if item["kind"] in kinds]
        return ("找到以下就诊材料。" if sources else "本次就诊没有符合问题的材料。"), sources
    if section == "reports":
        ordered = sorted(reports, key=lambda row: row.updated_at, reverse=True)[:6]
        sources = [_source(case_id, row.updated_at.date().isoformat() + " · 报告",
                           row.filename, tab="reports", report_id=row.report_id) for row in ordered]
        lines = [f"{'已定稿' if row.status == 'final' else '待审核'}：{row.filename}" for row in ordered]
        documents = db.scalars(select(AgentDocumentRecord).where(
            AgentDocumentRecord.case_id == case_id, AgentDocumentRecord.user_id == user_id,
            AgentDocumentRecord.filename == f"{VISIT_REPORT_TITLE}.md",
        ).order_by(AgentDocumentRecord.updated_at.desc()).limit(6))
        for document in documents:
            lines.append(f"{document.title} · 第 {document.revision} 版")
            sources.append({**_source(case_id, document.title, document.filename, tab="materials"),
                            "document_id": document.document_id})
        return "\n".join(lines) or "本次就诊还没有报告。", sources
    fields = {**VISIT_FIELDS, **OTHER_FIELDS}
    selected = [(label, fields[label]) for label in _note_fields(scope)]
    if not selected:
        selected = [(label, fields[label]) for label in ("主诉", "现病史", "专科查体", "诊疗与随访计划")]
    ids = [case_id]
    earlier = any(term in timing for term in ("变化", "对比", "上次", "之前", "初诊"))
    if earlier:
        prior = _prior_visits(db, case_id)
        previous = prior[-1:] if "初诊" in timing else prior[:1]
        ids = ([row.case_id for row in previous] if not any(word in timing for word in ("这次", "本次", "变化", "对比"))
               else [case_id, *(row.case_id for row in previous)])
    sources = []
    for visit_id in ids:
        record = patient if visit_id == case_id else services.repository.get_case_patient(visit_id, db=db)
        date = db.get(CaseRecord, visit_id).created_at.date().isoformat()
        for label, key in selected:
            value = record.get(key) or (record.get("visit_note") or {}).get(key)
            if value:
                sources.append(_source(visit_id, f"{date} · {'本次' if visit_id == case_id else '此前'} · {label}", value))
    return ("找到以下病历记录。" if sources else "所选就诊尚未记录" + "、".join(label for label, _ in selected) + "。"), sources


def _overview(services, case_id, user_id, patient, *, include_evidence):
    snapshot = visits.read_encounter(services, case_id, user_id)
    lines, sources = [], []
    if chief := patient.get("chief_complaint"):
        lines.append(f"主诉：{chief[:280]}")
        sources.append(_source(case_id, "门诊病历 · 主诉", chief))
    if history_text := (patient.get("visit_note") or {}).get("present_illness"):
        lines.append(f"现病史：{history_text[:280]}")
        sources.append(_source(case_id, "门诊病历 · 现病史", history_text))
    confirmed = [item for item in snapshot["observations"] if item["status"] == "present"][:6]
    if confirmed:
        lines.append("已确认表型：" + "、".join(item["label"] for item in confirmed) + "。")
        sources.extend(_source(case_id, "表型 · " + item["label"], item.get("source_text") or item["hpo_id"],
                               tab="phenotypes") for item in confirmed)
    materials = {item["id"]: item for item in snapshot["materials"]}
    used_photos, visual_entities = set(), set()
    for event in snapshot["timeline"]:
        material_id = event["material_id"]
        candidates = event["data"].get("predictions", [])
        if event["kind"] != "visual_run" or not candidates or material_id not in materials or material_id in used_photos:
            continue
        used_photos.add(material_id)
        top = candidates[0]
        if top.get("entity_id"):
            visual_entities.add(top["entity_id"])
        label = PAD_LABELS.get(top.get("raw_label"), ("", top["label"]))[1]
        detail = f"{label}（模型得分 {top['score']:.1%}）"
        lines.append("照片首选候选：" + detail + "。")
        sources.append(_source(case_id, materials[material_id]["filename"], detail, tab="materials", material_id=material_id))
        if len(used_photos) == 2:
            break
    if include_evidence:
        cited_reports = [item for item in snapshot["reports"] if (item.get("structured") or {}).get("citations")]
        report = max(cited_reports, key=lambda item: item["updated_at"], default=None)
        if report:
            structured = report["structured"]
            citations = structured["citations"]
            by_id = {citation["id"]: citation for citation in citations}
            relations = [claim for claim in structured.get("evidence_claims", [])
                         if claim.get("evidence_id") in by_id and claim.get("claim_supported", True)]
            lines.append(f"本次报告附有 {len(citations)} 条引用。")
            relations.sort(key=lambda claim: claim.get("object_id") not in visual_entities)
            if relations:
                claim = relations[0]
                lines.append(f"报告引用的医学关系：{claim['subject']} → {claim['relation']} → {claim['object']}。")
                citations = [by_id[claim["evidence_id"]], *(item for item in citations if item["id"] != claim["evidence_id"])]
            for citation in citations[:3]:
                sources.append(_source(case_id, citation["title"], citation.get("locator") or citation.get("origin") or "报告引用",
                                       tab="reports", report_id=report["report_id"]))
        else:
            lines.append("本次报告尚无已保存引用。")
    return "\n".join(lines) or "本次就诊暂无线索。", sources


def _proposal(db, case_id, patient, text, version):
    note = {}
    measurements = {}
    sites = set()
    unparsed = []
    for clause in re.split(r"[；;\n]|[，,。]\s*(?=(?:并|同时|再|把|将|补充|追加|(?:" + "|".join(VISIT_FIELDS) + r")))", text):
        clause = clause.strip()
        axes = list(AXIS_EDIT.finditer(clause))
        match = NOTE_EDIT.search(clause)
        if match and not axes:
            field, verb, value = match.group("field", "verb", "value")
            note[VISIT_FIELDS[field]] = (field, verb, value.strip(" \t“”\""))
            continue
        # Also accept common Chinese command order, such as “补充现病史：……”.
        prefix = NOTE_PREFIX.search(clause)
        if prefix and not axes:
            verb, field, value = prefix.groups()
            note[VISIT_FIELDS[field]] = (field, verb, value.strip(" \t“”\""))
            continue
        append = HISTORY_APPEND.fullmatch(clause)
        if append and measurements and not axes:
            value = append.group(1).strip(" \t“”\"")
            if not value.startswith((*OTHER_FIELDS, "长径", "短径", "姓名", "报告")):
                note["present_illness"] = ("现病史", "补充", value)
                continue
        if axes and not match:
            before = clause[:axes[0].start()].strip(" ，,、")
            site = re.sub(r"^(?:(?:并|同时|再|请|帮我|把|将|本次|当前)\s*)+", "", before)
            site = re.sub(r"(?:的|皮损|病灶|照片|测量|\s)+$", "", site)
            if site:
                sites.add(site)
            gaps = [clause[start.end():end.start()] for start, end in zip(axes, axes[1:])]
            if any(re.sub(r"[ ，,、和及与]", "", gap) for gap in gaps) or clause[axes[-1].end():].strip(" 。.!！?？"):
                unparsed.append(clause)
                continue
            for axis in axes:
                field, value, unit = axis.groups()
                measurements[AXES[field]] = float(value) * (10 if unit.lower() in {"cm", "厘米"} else 1)
        elif clause:
            unparsed.append(clause)
    if unparsed or not (note or measurements) or any(not value for _, _, value in note.values()):
        return "请明确要改的字段和新值，例如「长径改为 8 mm；现病史补充：近两周增大」。", None
    changes = []
    update = {}
    visit_note = patient["visit_note"].copy()
    for key, (label, verb, value) in note.items():
        old = patient.get(key, "") if key in CASE_FIELDS else visit_note.get(key, "")
        if old and verb in {"补充", "追加", "增加"}:
            value = old + "\n" + value
        if old != value:
            changes.append({"label": label, "before": old, "after": value})
            if key in CASE_FIELDS:
                update[key] = value
            else:
                visit_note[key] = value
                update["visit_note"] = visit_note
    try:
        update = CaseUpdateRequest.model_validate(update).model_dump(exclude_unset=True)
    except ValueError:
        return "修改内容超出了病历字段的格式或长度，请缩短后再提交。", None
    material_id = None
    values = None
    if measurements:
        current = list(_photos(db, [case_id]).get(case_id, {}).values())
        photos = [(row, meta) for row, meta in current if not sites or sites == {meta.get("site")}]
        if not photos and current:
            return "没有找到唯一匹配的皮损部位，请使用照片卡片上的部位名称。", None
        if len(photos) != 1:
            return ("本次就诊有多处皮损，请在消息里写明唯一的部位，或在照片卡片编辑测量。" if photos
                    else "本次就诊还没有可关联的皮损照片，请先在病历与材料中添加。"), None
        row, meta = photos[0]
        material_id = row.material_id
        values = {"site": meta.get("site") or "", **{key: measurements.get(key, meta.get(key)) for key in AXES.values()}}
        long, short = values["long_mm"], values["short_mm"]
        if any(not 0 < value <= 200 for value in measurements.values()) or (long and short and long < short):
            return "请核对测量单位与数值。长径应大于或等于短径。", None
        for label, key in AXES.items():
            if key in measurements and meta.get(key) != values[key]:
                changes.append({"label": f"{meta.get('site') or '皮损'} · {label}",
                                "before": f"{meta[key]:g} mm" if meta.get(key) is not None else "",
                                "after": f"{values[key]:g} mm"})
    if not changes:
        return "这项内容已与病例一致。", None
    return "已整理下列变更，确认后写入本次就诊。", {
        "status": "pending", "version": version, "changes": changes, "material_id": material_id,
        "measurements": values, "note": update,
    }


def _identity_fields(text):
    fields = [key for key, (_, pattern) in IDENTITY.items() if re.search(pattern, text)]
    if not fields and re.fullmatch(r"\s*(?:(?:请问|告诉我)\s*)?(?:多大了?|叫什么|是男是女)[？?。！!\s]*", text):
        fields = ["age" if "多大" in text else "sex" if "男" in text else "name"]
    return fields


def _note_fields(text):
    return [label for label in (*VISIT_FIELDS, *OTHER_FIELDS)
            if label in text or (label in NOTE_ALIASES and re.search(NOTE_ALIASES[label], text))]


def _sections(text):
    identity = _identity_fields(text)
    sections = [section for section, terms in LOOKUP_TERMS.items() if any(term in text for term in terms)]
    if "age" in identity and "measurements" in sections and not any(
        term in text for term in ("测量", "长径", "短径", "尺寸", "大小", "毫米", "直径", "皮损多大", "病灶多大")
    ):
        sections.remove("measurements")
    if PHOTO_QUESTION.search(text) and "materials" not in sections:
        sections.append("materials")
    if _note_fields(text) and "note" not in sections:
        sections.append("note")
    if identity:
        sections.insert(0, "identity")
    if EVIDENCE_QUESTION.search(text) and (not sections or re.search(r"证据|依据|出处|来源|引用", text)):
        sections.append("evidence")
    if not sections and OVERVIEW_QUESTION.search(text):
        sections.append("overview")
    return sections


def _period(text):
    prior = any(term in text for term in ("上次", "上回", "前次", "之前", "此前"))
    current = any(term in text for term in ("本次", "这次", "当前"))
    if any(term in text for term in ("对比", "变化", "相比")) or (prior and current):
        return "comparison"
    if prior:
        return "prior"
    if "初诊" in text:
        return "initial"
    return "current" if current else None


def _read_context(db, case_id, conversation_id, text):
    sections, period = _sections(text), _period(text)
    if sections or not FOLLOW_UP.search(text):
        return {"sections": sections, "scope": text, "period": period}
    recent = db.scalars(_turns(case_id, conversation_id).order_by(EncounterActivityRecord.created_at.desc(),
        EncounterActivityRecord.activity_id.desc()).limit(12))
    for row in recent:
        turn = json.loads(row.payload_json)
        if turn.get("action") or turn.get("document") or (not turn.get("context") and wants_edit(turn["question"])):
            continue
        context = turn.get("context") or {"sections": _sections(turn["question"]), "scope": turn["question"], "period": _period(turn["question"])}
        if context["sections"]:
            return {"sections": ["evidence"] if re.search(r"为什么|怎么判断", text) else context["sections"],
                    "scope": context["scope"], "period": period or context["period"]}
    return {"sections": [], "scope": text, "period": period}


def _read(services, db, case_id, user_id, patient, reports, text, context):
    sections, scope, period = context["sections"], context["scope"], context["period"]
    if not sections:
        if FOLLOW_UP.search(text):
            return "你想接着看哪项记录？可以说出刚才提到的内容，或直接问病史、照片结果或报告。", []
        return "我还没定位到对应的病历记录。可以补充你要查的时间、症状或皮损部位。", []
    messages, sources = [], []
    for section in sections:
        if section == "identity":
            for field in _identity_fields(scope):
                answer, _ = _read_section(services, db, case_id, user_id, patient, reports, text, field, section)
                messages.append(answer)
            continue
        if section in {"overview", "evidence"}:
            answer, found = _overview(services, case_id, user_id, patient, include_evidence=section == "evidence")
            messages.append(answer)
            sources.extend(found)
            continue
        answer, found = _read_section(services, db, case_id, user_id, patient, reports, text, scope, section, period)
        if section == "note" and found:
            answer = "\n".join(f"{item['label'].split(' · ', 1)[-1]}：{item['text'][:260]}" for item in found[:6])
        elif section == "phenotypes" and found:
            answer = "\n".join(item["label"] for item in found[:6])
        elif section == "materials" and found:
            answer = "\n".join(f"{item['label']}：{item['text']}" if "分析候选" in item["label"] else item["label"] for item in found[:6])
        messages.append(answer)
        sources.extend(found)
    return "\n\n".join(messages), sources[:18]


DOCUMENT_INTENT = re.compile(
    r"(?:生成|导出|起草|写|制作|保存|整理成|出)(?:一[份个篇]|个|份)?[\s]*(?:本次|当前|这个)?(?:就诊|病历|病例|皮肤科)?报告"
)


def wants_document(text):
    match = DOCUMENT_INTENT.search(text)
    if not match:
        return False
    prefix = text[:match.start()]
    return not re.search(r"(?:怎么|如何|不用|不要|无需|先别|不需要)\s*$", prefix)


def create_visit_document(services, case_id, user_id, text, conversation_id):
    repo = services.repository
    with repo.sessions.begin() as db:
        repo.case_version(case_id, db=db, owner=user_id, lock=True)
        thread = _conversation(db, user_id, case_id, conversation_id)
        patient = repo.get_case_patient(case_id, db=db)
        title, content = build_report(services, db, case_id, user_id, patient)
        document = repo.create_agent_document(
            user_id=user_id, case_id=case_id, conversation_id=conversation_id,
            title=title, filename=f"{title}.md", content=content, db=db,
        )
        row = visits.activity(db, case_id, "assistant_turn", {
            "question": text, "answer": "已生成可编辑的病例报告，并归档到本次就诊。",
            "action": None, "sources": [],
            "document": {key: document[key] for key in ("document_id", "title", "filename")},
        })
        if conversation_id != DEFAULT_CONVERSATION:
            row.conversation_id = conversation_id
        if thread:
            _touch_conversation(thread, text)
        db.flush()
        return _public(row)


def wants_edit(text):
    if text.rstrip().endswith(("？", "?")) and re.search(r"什么|哪些|怎么|如何|要不要|需不需要", text):
        return False
    return bool(NOTE_EDIT.search(text) or NOTE_PREFIX.search(text) or AXIS_EDIT.search(text))


def agent_prompt(repo, case_id, user_id, conversation_id, question):
    with repo.sessions() as db:
        repo.case_version(case_id, db=db, owner=user_id)
        _conversation(db, user_id, case_id, conversation_id)
        patient = repo.get_case_patient(case_id, db=db)
        link = db.get(EncounterLinkRecord, case_id)
        records = db.scalars(select(EncounterMaterialRecord.filename).where(EncounterMaterialRecord.case_id == case_id))
        private = [case_id, link.visit_number if link else "", *records]
        private.extend(patient.get(key, "") for key in ("name", "outpatient_no", "patient_id", "phone"))
        private.extend(value for value in (patient.get("visit_note") or {}).values() if isinstance(value, str))
        private.extend(patient.get(key, "") for key in ("chief_complaint", "medical_history", "allergy_history"))
        identifiers = sorted({piece.strip() for value in private if value
                              for piece in str(value).splitlines() if len(piece.strip()) >= 2}, key=len, reverse=True)

        def mask(text):
            for value in identifiers:
                text = re.sub(re.escape(value), "〔本地记录〕", text, flags=re.I)
            # Inline pasted chart fields are read through the local case tool.
            return re.sub(r"(?:姓名|电话|身份证号|住址|现病史|主诉)\s*[：:]\s*[^\n。；]+", "〔本地记录〕", text)

        recent = list(db.scalars(_turns(case_id, conversation_id).order_by(
            EncounterActivityRecord.created_at.desc(), EncounterActivityRecord.activity_id.desc()).limit(4)))
        context = []
        for row in reversed(recent):
            turn = json.loads(row.payload_json)
            item = {"question": mask(turn["question"])[:300]}
            if turn.get("agent_text"):
                item["answer"] = mask(turn["agent_text"])[:450]
            context.append(item)
        return {"question": mask(question)[:1400], "previous": context}


def agent_local_lookup(services, case_id, user_id, conversation_id, question, section):
    repo = services.repository
    with repo.sessions() as db:
        _, _, reports = visits._evidence_state(services, db, case_id, user_id)
        _conversation(db, user_id, case_id, conversation_id)
        patient = repo.get_case_patient(case_id, db=db)
        context = _read_context(db, case_id, conversation_id, question)
        if not section:
            sections = ["overview" if item == "evidence" else item for item in context["sections"]]
            context = {**context, "sections":list(dict.fromkeys(sections))}
            return _read(services, db, case_id, user_id, patient, reports, question, context) if sections else ("", [])
        if section == "identity" and section not in context["sections"]:
            question = "姓名、性别、年龄、就诊号"
            context = {**context, "scope": question}
        if section == "materials" and not PHOTO_QUESTION.search(context["scope"]):
            context = {**context, "scope": "照片分析结果"}
        context = {**context, "sections": [section]}
        return _read(services, db, case_id, user_id, patient, reports, question, context)


def save_agent_reply(services, request, message, tools, model):
    repo = services.repository
    conversation_id = request.conversation_id.removeprefix("assistant-case:")
    sources = []
    for item in tools.citations.values():
        if item.get("workbench_url"):
            sources.append({"label": item["title"], "text": item.get("quote") or item.get("locator") or "",
                            "workbench_url": item["workbench_url"]})
    local_answers = []
    for answer, citations in tools.assistant_facts.values():
        local_answers.append(answer)
        sources.extend(citations)
    # Keep the original model reply separate so private values never become SDK history.
    blocks = list(dict.fromkeys(local_answers))
    if not blocks or message.strip() not in {"已读取病例记录。", "已读取病例记录"}:
        blocks.insert(0, message)
    answer = "\n\n".join(blocks)
    tools.assistant_sources = sources[:18]
    with repo.sessions.begin() as db:
        repo.case_version(request.case_id, db=db, owner=request.user_id, lock=True)
        thread = _conversation(db, request.user_id, request.case_id, conversation_id)
        visits.activity(db, request.case_id, "assistant_turn", {
            "question": request.message, "answer": answer, "sources": tools.assistant_sources, "action": None,
            "model": model, "agent_text": message,
            "context": _read_context(db, request.case_id, conversation_id, request.message),
        }, activity_id=request.run_id).conversation_id = None if conversation_id == DEFAULT_CONVERSATION else conversation_id
        if thread:
            _touch_conversation(thread, request.message)
    return answer


def propose_edit(services, case_id, user_id, text, conversation_id):
    repo = services.repository
    with repo.sessions.begin() as db:
        version, _, _ = visits._evidence_state(services, db, case_id, user_id, lock=True)
        thread = _conversation(db, user_id, case_id, conversation_id)
        patient = repo.get_case_patient(case_id, db=db)
        answer, action = _proposal(db, case_id, patient, text, version)
        row = visits.activity(db, case_id, "assistant_turn", {
            "question": text, "answer": answer, "sources": [], "action": action,
        })
        if conversation_id != DEFAULT_CONVERSATION:
            row.conversation_id = conversation_id
        if thread:
            _touch_conversation(thread, text)
        db.flush()
        return _public(row)


def resolve(services, case_id, user_id, turn_id, confirm, conversation_id=DEFAULT_CONVERSATION):
    repo = services.repository
    with repo.sessions.begin() as db:
        version, _, _ = visits._evidence_state(services, db, case_id, user_id, lock=True)
        _conversation(db, user_id, case_id, conversation_id)
        row = db.scalar(_turns(case_id, conversation_id).where(EncounterActivityRecord.activity_id == turn_id))
        if row is None:
            raise KeyError("变更记录不存在")
        payload = json.loads(row.payload_json)
        action = payload["action"]
        if not action:
            raise KeyError("此消息没有待处理变更")
        if action["status"] != "pending":
            return _public(row)
        if not confirm:
            action["status"] = "dismissed"
        elif action["version"] != version:
            action["status"] = "stale"
        else:
            if action["note"]:
                repo.update_case_record(case_id, action["note"], db=db)
            if action["measurements"]:
                material = db.get(EncounterMaterialRecord, action["material_id"])
                visits.save_measurements(db, material, action["measurements"])
            action["status"] = "applied"
            visits.activity(db, case_id, "assistant_edit", {
                "clinician_id": user_id, "changes": action["changes"],
                "label": "、".join(item["label"] for item in action["changes"]),
            }, material_id=action["material_id"])
        row.payload_json = json.dumps(payload, ensure_ascii=False)
        return _public(row)
