"""Authenticated encounter materials, clinician actions and hospital simulation."""
import asyncio
import io
import json
import os
from pathlib import Path
from subprocess import SubprocessError
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.api.dependencies import Runtime, schedule_agent_run
from backend.app.api.responses import http_error
from backend.app.auth import require_user
from backend.app.database.models import CasePatientRecord, EncounterActivityRecord, EncounterMaterialRecord, WorkspaceExtensionRecord
from backend.app.harness.dsh_plugins import case_token
from backend.app.harness.dsh_runtime import BUNDLE, PROFILE, WORKFLOWS
from backend.app.services import encounter as visits, encounter_assistant as assistant, encounter_ocr as ocr
from backend.app.services.privacy.egress import sanitize_for_storage

router = APIRouter(tags=["encounters"])
User = Annotated[dict, Depends(require_user)]
MAX_FILE = 10 * 1024 * 1024
PRIVATE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
AssistantThread = Annotated[str, Query(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


def _owner(app, case_id, user):
    repo = app.services.repository
    if not repo.case_belongs_to_user(case_id, int(user["id"])):
        raise HTTPException(404, "就诊不存在")
    return repo


def _attachment(db, case_id, material_id):
    row = db.get(EncounterMaterialRecord, material_id)
    if row is None or row.case_id != case_id:
        raise HTTPException(404, "材料不存在")
    return row


def _latest_ocr(db, case_id, material_id):
    return db.scalar(select(EncounterActivityRecord).where(
        EncounterActivityRecord.case_id == case_id, EncounterActivityRecord.material_id == material_id,
        EncounterActivityRecord.kind == "ocr").order_by(EncounterActivityRecord.created_at.desc()).limit(1))


class SubmitVisit(BaseModel):
    version: str = Field(pattern=r"^[a-f0-9]{64}$")


class Measurements(BaseModel):
    site: str = Field(default="", max_length=120)
    long_mm: float | None = Field(default=None, gt=0, le=200)
    short_mm: float | None = Field(default=None, gt=0, le=200)


class AssistantMessage(BaseModel):
    message: str = Field(min_length=1, max_length=3000, pattern=r"\S")
    model: Literal["auto", "local", "dsh-default", "dsh-reasoning"] = "auto"
    scope: Literal["case", "auto"] = "case"
    conversation_id: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")
    deliverable: Literal["visit_report"] | None = None


class AssistantDecision(BaseModel):
    confirm: bool
    conversation_id: str = Field(default=assistant.DEFAULT_CONVERSATION, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class AssistantRename(BaseModel):
    title: str = Field(min_length=1, max_length=80, pattern=r"\S")


class AssistantCheckpoint(BaseModel):
    turn_id: str = Field(min_length=1, max_length=96)


def _assistant_models(configured):
    labels = {"deepseek-flash": "DeepSeek Flash", "deepseek-v4-pro": "DeepSeek V4 Pro"}
    return [
        {"id": key, "label": labels.get(model, model), "reasoning": key == "dsh-reasoning"}
        for key, model in configured.items()
    ]


@router.get("/assistant/models")
def general_assistant_models(app: Runtime, user: User, response: Response):
    response.headers.update(PRIVATE_HEADERS)
    return _assistant_models(app.clinical.case_lookup_models())


@router.get("/encounters/{case_id}/assistant/models")
def assistant_models(case_id: str, app: Runtime, user: User, response: Response):
    _owner(app, case_id, user)
    return general_assistant_models(app, user, response)


def _start_general_chat(app, body, user):
    if assistant.references_case(body.message):
        raise HTTPException(422, "问题涉及具体就诊，请在病例对话里发送。")
    configured = app.clinical.case_lookup_models()
    model_id = "dsh-default" if body.model in {"auto", "local"} else body.model
    model = configured.get(model_id)
    if not model:
        raise HTTPException(503, "通用对话的模型暂未连接。")
    uid = int(user["id"])
    mode = "deep" if model_id == "dsh-reasoning" else "standard"
    conversation_id = body.conversation_id or assistant.DEFAULT_CONVERSATION
    try:
        assistant.general_conversation(app.services.repository, uid, conversation_id,
                                       title=sanitize_for_storage(body.message))
    except KeyError as exc:
        raise http_error(exc) from exc
    thread = "assistant-public:" + conversation_id
    initial = app.clinical.create_run(user_id=uid, case_id=None, message=body.message.strip(), reasoning_mode=mode,
                                      public_thread=thread)
    schedule_agent_run(app, app.clinical.execute(
        run_id=initial.run_id, user_id=uid, case_id=None, message=body.message.strip(), model=model,
        reasoning_mode=mode, detail_level="concise", general_chat=True,
        conversation_id=thread,
    ))
    return {"general_run_id": initial.run_id, "model": model}


@router.post("/assistant/general", status_code=202)
async def ask_general_assistant(body: AssistantMessage, app: Runtime, user: User, response: Response):
    response.headers.update(PRIVATE_HEADERS)
    return _start_general_chat(app, body, user)


@router.get("/assistant/general/history")
def general_history(app: Runtime, user: User, response: Response,
                    conversation_id: AssistantThread = assistant.DEFAULT_CONVERSATION):
    response.headers.update(PRIVATE_HEADERS)
    uid = int(user["id"])
    try:
        return app.clinical.public_history(uid, "assistant-public:" + conversation_id)
    except KeyError as exc:
        raise http_error(exc) from exc


@router.get("/assistant/general/conversations")
def general_conversations(app: Runtime, user: User, response: Response):
    response.headers.update(PRIVATE_HEADERS)
    return assistant.conversations(app.services.repository, int(user["id"]))


@router.post("/assistant/general/conversations", status_code=201)
def create_general_conversation(app: Runtime, user: User, response: Response):
    response.headers.update(PRIVATE_HEADERS)
    return assistant.create_conversation(app.services.repository, int(user["id"]))


@router.get("/encounters/{case_id}/assistant/conversations")
def case_conversations(case_id: str, app: Runtime, user: User, response: Response,
                       focus_turn: Annotated[str | None, Query(max_length=96)] = None):
    repo = _owner(app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    try:
        return assistant.conversations(repo, int(user["id"]), case_id, focus_turn=focus_turn)
    except KeyError as exc:
        raise http_error(exc) from exc


@router.post("/encounters/{case_id}/assistant/conversations", status_code=201)
def create_case_conversation(case_id: str, app: Runtime, user: User, response: Response):
    repo = _owner(app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    try:
        return assistant.create_conversation(repo, int(user["id"]), case_id)
    except KeyError as exc:
        raise http_error(exc) from exc


def _modify_conversation(app, user, response, conversation_id, case_id=None, *, title=None, turn_id=None):
    repo = _owner(app, case_id, user) if case_id else app.services.repository
    response.headers.update(PRIVATE_HEADERS)
    uid = int(user["id"])
    try:
        if title is not None:
            return assistant.rename_conversation(repo, uid, conversation_id, title, case_id)
        if turn_id is not None:
            public = (app.clinical.public_history(uid, "assistant-public:" + conversation_id, include_profile=True)
                      if not case_id else None)
            return assistant.restore_conversation(repo, uid, conversation_id, turn_id, case_id, public_turns=public)
        assistant.delete_conversation(repo, uid, conversation_id, case_id)
        return {"deleted": True}
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise http_error(exc) from exc


@router.delete("/assistant/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, app: Runtime, user: User, response: Response, case_id: str | None = None):
    return _modify_conversation(app, user, response, conversation_id, case_id)


@router.patch("/assistant/conversations/{conversation_id}")
def rename_conversation(conversation_id: str, body: AssistantRename, app: Runtime, user: User, response: Response,
                        case_id: str | None = None):
    return _modify_conversation(app, user, response, conversation_id, case_id, title=body.title)


@router.post("/assistant/conversations/{conversation_id}/restore", status_code=201)
def restore_conversation(conversation_id: str, body: AssistantCheckpoint, app: Runtime, user: User, response: Response,
                         case_id: str | None = None):
    return _modify_conversation(app, user, response, conversation_id, case_id, turn_id=body.turn_id)


@router.get("/encounters/{case_id}/assistant")
def assistant_history(case_id: str, app: Runtime, user: User, response: Response,
                      conversation_id: AssistantThread = assistant.DEFAULT_CONVERSATION):
    repo = _owner(app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    try:
        uid = int(user["id"])
        turns = assistant.history(repo, case_id, uid, conversation_id)
        completed = {turn["id"] for turn in turns}
        for run in reversed(repo.clinical_agent_runs(uid, case_id, conversation_id="assistant-case:" + conversation_id)):
            if run["status"] == "RUNNING" and run["run_id"] not in completed:
                state = run["state"]
                turns.append({"id": run["run_id"], "question": state["assistant_question"], "model": state.get("model"),
                              "status": run["status"], "conversation_id": conversation_id})
        return turns
    except KeyError as exc:
        raise http_error(exc) from exc


@router.post("/encounters/{case_id}/assistant", status_code=201)
async def ask_assistant(case_id: str, body: AssistantMessage, app: Runtime, user: User, response: Response):
    repo = await asyncio.to_thread(_owner, app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    text = body.message.strip()
    if body.deliverable or assistant.wants_document(text):
        try:
            return await asyncio.to_thread(
                assistant.create_visit_document, app.services, case_id, int(user["id"]), text,
                body.conversation_id or assistant.DEFAULT_CONVERSATION,
            )
        except KeyError as exc:
            raise http_error(exc) from exc
    if (body.scope == "auto" and body.model != "local"
            and not body.conversation_id.startswith(assistant.CONVERSATION_PREFIX)
            and await asyncio.to_thread(assistant.is_general_question, repo, case_id, text)):
        response.status_code = 202
        return _start_general_chat(app, body, user)
    try:
        conversation = body.conversation_id or assistant.DEFAULT_CONVERSATION
        uid = int(user["id"])
        if assistant.wants_edit(text):
            return await asyncio.to_thread(assistant.propose_edit, app.services, case_id, uid, text, conversation)
        await asyncio.to_thread(assistant.validate_case_conversation, repo, case_id, uid, conversation)
        configured = app.clinical.case_lookup_models()
        model_id = "dsh-default" if body.model in {"auto", "local"} else body.model
        if model_id not in configured:
            raise HTTPException(503, "病例助手模型暂未连接。")
        mode = "deep" if model_id == "dsh-reasoning" else "standard"
        thread = "assistant-case:" + conversation
        initial = app.clinical.create_run(user_id=uid, case_id=case_id, message=text, reasoning_mode=mode, assistant_thread=thread)
        schedule_agent_run(app, app.clinical.execute(
            run_id=initial.run_id, user_id=uid, case_id=case_id, message=text, model=configured[model_id],
            reasoning_mode=mode, detail_level="concise", case_assistant=True, conversation_id=thread,
        ))
        response.status_code = 202
        return {"assistant_run_id": initial.run_id, "model": configured[model_id]}
    except KeyError as exc:
        raise http_error(exc) from exc


@router.post("/encounters/{case_id}/assistant/{turn_id}/decision")
def decide_assistant_edit(case_id: str, turn_id: str, body: AssistantDecision, app: Runtime, user: User, response: Response):
    _owner(app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    try:
        return assistant.resolve(app.services, case_id, int(user["id"]), turn_id, body.confirm, body.conversation_id)
    except KeyError as exc:
        raise http_error(exc) from exc


@router.get("/hospital/simulation/visits")
def simulation_list(user: User):
    enabled = visits.simulation_enabled()
    return {"enabled": enabled, "visits": [
        {"visit_number": id, "visit_type": kind, "label": label, "patient": "林晓岚（虚构）",
         "summary": "左面颊皮损约三个月。"}
        for id, (label, kind) in visits.EXAMPLES.items()
    ] if enabled else []}


@router.post("/hospital/simulation/visits/{external_id}/launch")
def simulation_launch(external_id: str, app: Runtime, user: User):
    try:
        return {"case_id": visits.start_simulation(app.services.repository, int(user["id"]), external_id)}
    except (KeyError, ValueError) as exc:
        raise http_error(exc) from exc


@router.get("/encounters/{case_id}")
def encounter_view(case_id: str, app: Runtime, user: User, response: Response):
    _owner(app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    try:
        return visits.read_encounter(app.services, case_id, int(user["id"]))
    except KeyError as exc:
        raise http_error(exc) from exc


@router.post("/encounters/{case_id}/submit")
def submit_visit(case_id: str, body: SubmitVisit, app: Runtime, user: User, response: Response):
    _owner(app, case_id, user)
    response.headers.update(PRIVATE_HEADERS)
    try:
        return visits.submit_encounter(app.services, case_id, int(user["id"]), body.version)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise http_error(exc) from exc


@router.post("/encounters/{case_id}/materials", status_code=201)
def add_material(
    case_id: str, app: Runtime, user: User, file: Annotated[UploadFile, File()],
    kind: Annotated[Literal["photo", "scan", "markdown"], Form()],
    site: Annotated[str, Form(max_length=120)] = "",
    long_mm: Annotated[float | None, Form(gt=0, le=200)] = None,
    short_mm: Annotated[float | None, Form(gt=0, le=200)] = None,
    lesion_id: Annotated[str, Form(max_length=64)] = "",
):
    repo = _owner(app, case_id, user)
    raw = file.file.read(MAX_FILE + 1)
    if not raw or len(raw) > MAX_FILE:
        raise HTTPException(422, "请选择 10 MB 以内的文件")
    metadata = {}
    try:
        if kind == "markdown":
            raw.decode("utf-8")
            media = "text/plain"
        elif kind == "scan" and raw.startswith(b"%PDF-"):
            media = "application/pdf"
            metadata["pages"] = ocr.page_count(raw, media)
            if not 1 <= metadata["pages"] <= 12:
                raise ValueError("请选择 1–12 页的扫描件")
        else:
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in {"JPEG", "PNG"} or image.width * image.height > 25_000_000:
                    raise ValueError("请选择 JPEG 或 PNG 图片，像素数不超过 2500 万")
                media = Image.MIME[image.format]
                image.verify()
        if kind == "photo":
            if long_mm and short_mm and long_mm < short_mm:
                raise ValueError("长径应大于或等于短径")
            metadata.update(site=site.strip(), long_mm=long_mm, short_mm=short_mm)
    except (ValueError, OSError, Image.DecompressionBombError, SubprocessError) as exc:
        raise HTTPException(422, "请选择可读取的原始材料，扫描件最多 12 页") from exc
    name = Path((file.filename or "未命名材料").replace("\\", "/")).name[:180]
    with repo.sessions.begin() as db:
        case_token(app.services, case_id, int(user["id"]), db=db, lock=True)
        if kind == "photo" and lesion_id:
            anchor = _attachment(db, case_id, lesion_id)
            if anchor.kind != "photo":
                raise HTTPException(422, "请选择已有皮损")
            measured = json.loads(anchor.metadata_json)
            metadata.update({key: measured.get(key) for key in ("site", "long_mm", "short_mm")})
            metadata["lesion_id"] = measured.get("lesion_id") or anchor.material_id
        row = visits.material(db, case_id, kind, name, media, raw, metadata)
        db.flush()
        return visits.material_public(row)


@router.put("/encounters/{case_id}/materials/{material_id}/measurements")
def update_measurements(case_id: str, material_id: str, body: Measurements, app: Runtime, user: User):
    repo = _owner(app, case_id, user)
    if body.long_mm and body.short_mm and body.short_mm > body.long_mm:
        raise HTTPException(422, "长径应大于或等于短径")
    with repo.sessions.begin() as db:
        case_token(app.services, case_id, int(user["id"]), db=db, lock=True)
        row = _attachment(db, case_id, material_id)
        if row.kind != "photo":
            raise HTTPException(422, "测量仅适用于皮损照片")
        visits.save_measurements(db, row, body.model_dump())
        return visits.material_public(row)


@router.get("/encounters/{case_id}/materials/{material_id}/original")
def original_material(case_id: str, material_id: str, app: Runtime, user: User):
    repo = _owner(app, case_id, user)
    with repo.sessions() as db:
        row = _attachment(db, case_id, material_id)
        return Response(row.data, media_type=row.media_type, headers=PRIVATE_HEADERS)


@router.get("/encounters/{case_id}/materials/{material_id}/pages/{page}")
def original_page(case_id: str, material_id: str, page: int, app: Runtime, user: User):
    repo = _owner(app, case_id, user)
    with repo.sessions() as db:
        row = _attachment(db, case_id, material_id)
        if row.kind != "scan" or not 1 <= page <= json.loads(row.metadata_json).get("pages", 1):
            raise HTTPException(404, "原页不存在")
        raw, media = row.data, row.media_type
    try:
        return Response(ocr.render_page(raw, media, page), media_type="image/png", headers=PRIVATE_HEADERS)
    except (ValueError, OSError, SubprocessError) as exc:
        raise HTTPException(422, "原页渲染失败") from exc


@router.post("/encounters/{case_id}/materials/{material_id}/extract")
def extract_scan(case_id: str, material_id: str, app: Runtime, user: User):
    repo = _owner(app, case_id, user)
    with repo.sessions() as db:
        row = _attachment(db, case_id, material_id)
        if row.kind != "scan":
            raise HTTPException(422, "请选择扫描件")
        existing = _latest_ocr(db, case_id, material_id)
        if existing:
            return visits.activity_public(existing)
        raw, media, input_hash = row.data, row.media_type, row.sha256
    try:
        output = ocr.extract(raw, media)
        if not output["lines"]:
            raise ValueError("empty")
    except (ValueError, OSError, SubprocessError) as exc:
        with repo.sessions.begin() as db:
            case_token(app.services, case_id, int(user["id"]), db=db, lock=True)
            _attachment(db, case_id, material_id)
            visits.activity(db, case_id, "ocr_failed", {"tool": "local_ocr", "input_sha256": input_hash,
                            "failure": type(exc).__name__}, material_id=material_id)
        raise HTTPException(422, "未能提取扫描件文字，可在原材料上重试") from exc
    with repo.sessions.begin() as db:
        case_token(app.services, case_id, int(user["id"]), db=db, lock=True)
        _attachment(db, case_id, material_id)
        existing = _latest_ocr(db, case_id, material_id)
        row = existing or visits.activity(db, case_id, "ocr", {"tool": "local_ocr", "input_sha256": input_hash, **output},
                                          material_id=material_id)
        db.flush()
        return visits.activity_public(row)


@router.post("/encounters/{case_id}/materials/{material_id}/ocr/{line_id}/confirm")
def confirm_line(case_id: str, material_id: str, line_id: str, app: Runtime, user: User):
    repo = _owner(app, case_id, user)
    with repo.sessions.begin() as db:
        case_token(app.services, case_id, int(user["id"]), db=db, lock=True)
        _attachment(db, case_id, material_id)
        extraction = _latest_ocr(db, case_id, material_id)
        lines = json.loads(extraction.payload_json)["lines"] if extraction else []
        line = next((line for line in lines if line["id"] == line_id), None)
        if not line:
            raise HTTPException(404, "摘录不存在")
        key = "OCR-" + visits.digest([case_id, material_id, line_id])[:32]
        confirmed = db.get(EncounterActivityRecord, key)
        if not confirmed:
            note = db.get(CasePatientRecord, case_id)
            fields = json.loads(note.visit_note_json or "{}")
            text = fields.get("present_illness", "")
            lines = text.splitlines()
            if line["text"] not in lines:
                lines.append(line["text"])
            if len("\n".join(lines)) > 5000:
                raise HTTPException(422, "现病史已达长度上限")
            fields.update(present_illness="\n".join(lines), template_version=visits.template(fields))
            note.visit_note_json = json.dumps(fields, ensure_ascii=False)
            confirmed = visits.activity(db, case_id, "ocr_confirmed", {**line, "field": "present_illness",
                                        "clinician_id": int(user["id"]), "extraction_id": extraction.activity_id},
                                        material_id=material_id, activity_id=key)
        db.flush()
        return visits.activity_public(confirmed)


@router.post("/encounters/{case_id}/materials/{material_id}/analyze", status_code=202)
async def analyze_photo(case_id: str, material_id: str, app: Runtime, user: User):
    repo = _owner(app, case_id, user)
    uid = int(user["id"])
    with repo.sessions() as db:
        row = _attachment(db, case_id, material_id)
        if row.kind != "photo":
            raise HTTPException(422, "请选择皮损照片")
        raw, sha = row.data, row.sha256
    initial = app.clinical.create_run(user_id=uid, case_id=case_id, message="", reasoning_mode="standard")
    with repo.sessions.begin() as db:
        case_token(app.services, case_id, uid, db=db, lock=True)
        _attachment(db, case_id, material_id)
        visits.activity(db, case_id, "visual_run", {"tool": "xinfu_visual", "run_id": initial.run_id,
                        "input_sha256": sha, "task_mode": "image_only"}, material_id=material_id)
    schedule_agent_run(app, app.clinical.execute(
        run_id=initial.run_id, user_id=uid, case_id=case_id, message="", model="auto", detail_level="concise",
        image_bytes=raw, task_mode="image_only"))
    return {"run_id": initial.run_id}


def _extension_catalog():
    plugins = json.loads((BUNDLE / "plugins.json").read_text(encoding="utf-8"))
    public_url = os.getenv("XINFU_PUBLIC_URL", "").strip()
    try:
        parsed = urlsplit(public_url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or
                parsed.password is not None or parsed.query or parsed.fragment):
            public_url = None
    except ValueError:
        public_url = None
    skills = {key: {field: skill[field] for field in ("name", "description", "category", "icon", "tools")}
              for key, skill in WORKFLOWS.items()}
    catalog = {"skills": skills, "public_url": public_url}
    workflows = {key: [skill["name"] for skill in WORKFLOWS.values()
                       if set(plugin["tools"]).intersection(skill["tools"])] for key, plugin in plugins.items()}
    return {**catalog, "profile": PROFILE, "workflows": workflows,
            "plugins": {key: {**value, "tool_ids": list(value["tools"])} for key, value in plugins.items()},
            "interfaces": {"public_knowledge": "LightRAG", "ocr": "Tesseract", "hospital_simulation": visits.simulation_enabled()}}


@router.get("/extensions")
def browse_extensions(_: User):
    return _extension_catalog()


ExtensionKind = Literal["plugins", "skills"]


class ExtensionPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["xinfu-extension"]
    version: Literal[1]
    kind: ExtensionKind
    id: str = Field(max_length=64, pattern=r"^[a-z0-9-]+$")


def _extension_entry(kind: ExtensionKind, extension_id: str):
    catalog = _extension_catalog()
    entry = catalog[kind].get(extension_id)
    if entry is None:
        raise HTTPException(404, "未找到扩展")
    return entry


def _add_extension(app, user, kind, extension_id):
    _extension_entry(kind, extension_id)
    identity = (int(user["id"]), kind, extension_id)
    repo = app.services.repository
    try:
        with repo.sessions.begin() as db:
            if db.get(WorkspaceExtensionRecord, identity) is None:
                db.add(WorkspaceExtensionRecord(user_id=identity[0], kind=kind, extension_id=extension_id))
    except IntegrityError:
        with repo.sessions() as db:
            if db.get(WorkspaceExtensionRecord, identity) is None:
                raise
    return {"kind": kind, "id": extension_id}


@router.get("/extensions/installed")
def installed_extensions(app: Runtime, user: User):
    with app.services.repository.sessions() as db:
        rows = db.scalars(select(WorkspaceExtensionRecord)
            .where(WorkspaceExtensionRecord.user_id == int(user["id"]))
            .order_by(WorkspaceExtensionRecord.kind, WorkspaceExtensionRecord.extension_id))
        return [{"kind": row.kind, "id": row.extension_id} for row in rows]


@router.put("/extensions/installed/{kind}/{extension_id}")
def install_extension(kind: ExtensionKind, extension_id: str, app: Runtime, user: User):
    return _add_extension(app, user, kind, extension_id)


@router.delete("/extensions/installed/{kind}/{extension_id}", status_code=204)
def remove_extension(kind: ExtensionKind, extension_id: str, app: Runtime, user: User):
    with app.services.repository.sessions.begin() as db:
        row = db.get(WorkspaceExtensionRecord, (int(user["id"]), kind, extension_id))
        if row is not None:
            db.delete(row)
    return Response(status_code=204)


@router.get("/extensions/package/{kind}/{extension_id}")
def download_extension(kind: ExtensionKind, extension_id: str, _: User):
    _extension_entry(kind, extension_id)
    package = ExtensionPackage(format="xinfu-extension", version=1, kind=kind, id=extension_id)
    return Response(package.model_dump_json(), media_type="application/json", headers={
        **PRIVATE_HEADERS,
        "Content-Disposition": f'attachment; filename="{extension_id}.xinfu.json"',
    })


@router.post("/extensions/import")
def import_extension(package: ExtensionPackage, app: Runtime, user: User):
    return _add_extension(app, user, package.kind, package.id)
