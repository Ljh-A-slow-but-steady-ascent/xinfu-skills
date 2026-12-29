from __future__ import annotations

from pathlib import Path
import re
from fastapi.responses import FileResponse
from backend.app.services.knowledge.public_documents import PUBLIC, MEDIA
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from backend.app.api.dependencies import Runtime, check_case_owner, schedule_agent_run
from backend.app.auth import require_user
from backend.app.database.models import EncounterMaterialRecord
from backend.app.services import knowledge_catalog as kb
from backend.app.services.knowledge.retrieval import persistent_retrieval

router = APIRouter(prefix="/v1/knowledge", tags=["knowledge"])
User = Annotated[dict, Depends(require_user)]


@router.get("/overview")
def knowledge_overview(_: User, app: Runtime) -> dict:
    knowledge = app.services.knowledge
    index = persistent_retrieval(knowledge.retriever)
    return {**kb.overview(), "graph": knowledge.graph_stats(), "active_index": index.overview() if index else None}

@router.get("/items")
def knowledge_items(
    _: User, app: Runtime, source: str = Query("", max_length=200), risk: str = Query("", max_length=30),
    query: str = Query("", max_length=300), category: str = Query("", max_length=40),
) -> dict:
    index = persistent_retrieval(app.services.knowledge.retriever)
    published = index.library(query, source, risk, category) if index else None
    if published is not None:
        return {"data_source": "published_index", **published}
    return {"data_source": "filesystem_snapshot", "sources": [item["short_name"] for item in kb.overview()["sources"]],
            "items": [] if category else kb.items(source, risk, query)}


@router.get("/items/{document_id}")
def knowledge_item(document_id: str, _: User, app: Runtime, index_version: str | None = Query(None, max_length=80)) -> dict:
    index = persistent_retrieval(app.services.knowledge.retriever)
    published = index.library_document(document_id, index_version) if index else None
    if published is not None:
        return {"data_source": "published_index", **published}
    if index_version:
        raise HTTPException(404, "该索引版本中没有这份资料")
    value = kb.item(document_id)
    if value is None:
        raise HTTPException(404, "资料不存在")
    return {"data_source": "filesystem_snapshot", **value}


@router.post("/uploads")
async def knowledge_upload(_: User, file: UploadFile = File(...)) -> dict:
    allowed = {".md", ".txt", ".json", ".csv", ".jpg", ".jpeg", ".png", ".webp"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(422, "资料上传仅支持 Markdown、TXT、JSON、CSV、JPG、PNG 和 WebP")
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(422, "资料上传文件不能超过 5 MB")
    return kb.save_upload(file.filename or "upload.bin", raw)


@router.get("/graph/stats")
def graph_stats(_: User, app: Runtime) -> dict:
    return app.services.knowledge.graph_stats()


@router.get("/graph/entities")
def graph_entities(_: User, app: Runtime, query: str = Query("", max_length=160),
                   kind: str = Query("", max_length=30), scope: str = Query("", max_length=30),
                   limit: int = Query(24, ge=1, le=60), offset: int = Query(0, ge=0)) -> dict:
    return app.services.knowledge.graph_search(query=query, kind=kind, scope=scope, limit=limit, offset=offset)


@router.get("/graph/entities/{entity_id}")
def graph_entity(entity_id: str, _: User, app: Runtime, kind: str = Query("", max_length=30),
                 relation: str = Query("", max_length=40), version: str | None = Query(None, max_length=160),
                 limit: int = Query(20, ge=1, le=60), offset: int = Query(0, ge=0)) -> dict:
    result = app.services.knowledge.graph_entity(entity_id, kind=kind, relation=relation,
                                                 version=version, offset=offset, limit=limit)
    if result is None:
        raise HTTPException(404, "图谱条目不存在")
    return result


@router.get("/graph/entities/{entity_id}/knowledge")
def graph_entity_knowledge(entity_id: str, _: User, app: Runtime,
                           version: str | None = Query(None, max_length=160), related: bool = False) -> dict:
    from backend.app.services.knowledge.entity_knowledge import read_entity_knowledge
    from backend.app.services.knowledge.store import knowledge_store

    try:
        result = read_entity_knowledge(knowledge_store(), app.services.knowledge.retriever, entity_id, version, related=related)
    except (RuntimeError, TimeoutError, OSError) as exc:
        raise HTTPException(503, "暂时无法检索相关资料，请重试") from exc
    if result is None:
        raise HTTPException(404, "图谱条目不存在")
    return result


@router.get("/graph/evidence/{evidence_id}")
def graph_evidence(evidence_id: str, _: User, app: Runtime, version: str | None = Query(None, max_length=160)) -> dict:
    result = app.services.knowledge.graph_evidence(evidence_id, version)
    if result is None:
        raise HTTPException(404, "证据不存在")
    return result


@router.get("/chunks/{chunk_id}")
def knowledge_chunk(chunk_id: str, _: User, app: Runtime,
                    index_version: str | None = Query(None, max_length=80),
                    include_neighbors: bool = False, include_graph: bool = False) -> dict:
    if index_version:
        index = persistent_retrieval(app.services.knowledge.retriever)
        result = index.read([chunk_id], include_neighbors, index_version=index_version) if index else []
    else:
        result = app.services.knowledge.read_evidence([chunk_id], include_neighbors=False)["chunks"]
    if not result:
        raise HTTPException(404, "资料片段不存在")
    selected = result[0]
    if index_version and include_neighbors:
        selected = {**selected, "neighbors": [{
            "id": neighbor["id"], "citation": neighbor["citation"],
            "direction": "previous" if neighbor["chunk_index"] < selected["chunk_index"] else "next",
        } for neighbor in result[1:]]}
    if index_version and include_graph:
        from backend.app.services.knowledge.chunk_graph import chunk_graph
        selected = {**selected, "chunk_graph": chunk_graph(index, index_version, chunk_id)}
    return selected


class EvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field("", max_length=500)
    entity_ids: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(default_factory=list, max_length=6)
    intent: Literal["public", "case"] = "public"
    case_id: str | None = Field(None, max_length=64)
    use_confirmed_clues: bool = False
    photo_material_id: str | None = Field(None, max_length=64)


@router.post("/agentic-evidence")
async def start_evidence(body: EvidenceRequest, user: User, app: Runtime):
    user_id = int(user["id"])
    if body.photo_material_id and body.intent != "case":
        raise HTTPException(422, "仅病例检索可关联照片")
    if body.intent == "public":
        if body.case_id or body.use_confirmed_clues:
            raise HTTPException(422, "公共检索使用独立请求")
        if not body.query and not body.entity_ids:
            raise HTTPException(422, "请输入检索词或选择一个条目")
    else:
        if not body.case_id or not body.use_confirmed_clues:
            raise HTTPException(403, "需要授权读取本次就诊的已确认表型")
        check_case_owner(body.case_id, app, user)
        if body.query:
            raise HTTPException(422, "病例检索直接使用已确认的结构化线索")
        if body.photo_material_id:
            with app.services.repository.sessions() as db:
                photo = db.get(EncounterMaterialRecord, body.photo_material_id)
                if photo is None or photo.case_id != body.case_id or photo.kind != "photo":
                    raise HTTPException(404, "就诊照片不存在")
    initial = app.clinical.create_run(user_id=user_id, case_id=body.case_id, message=body.query)
    schedule_agent_run(app, app.clinical.execute(
        run_id=initial.run_id, user_id=user_id, case_id=body.case_id, message=body.query,
        model="auto", detail_level="concise", conversation_id=initial.run_id,
        evidence_entities=body.entity_ids, evidence_intent=body.intent,
        evidence_photo_id=body.photo_material_id,
    ))
    return {"mode": "dsh", "run_id": initial.run_id}


@router.get("/public-assets/{digest}/{name}")
def public_asset(digest: str, name: str, _: User):
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or not re.fullmatch(r"[0-9a-f]{64}\.(?:png|jpg|jpeg|webp|gif)", name):
        raise HTTPException(404, "图版不存在")
    asset = PUBLIC / digest / name
    if not (asset.parent / "records.json").is_file() or not asset.is_file():
        raise HTTPException(404, "图版不存在")
    return FileResponse(asset, media_type=MEDIA[asset.suffix[1:]])


@router.get("/graph/atlas")
def graph_atlas(_: User, group: str = Query("", max_length=160), offset: int = Query(0, ge=0)):
    from backend.app.services.knowledge.graph_views import global_view
    from backend.app.services.knowledge.store import knowledge_store
    result = global_view(knowledge_store(), group, offset)
    if result is None:
        raise HTTPException(404, "目录分组不存在")
    return result


@router.get("/graph/neighborhood/{entity_id}")
def graph_neighborhood(entity_id: str, _: User, depth: int = Query(1, ge=1, le=2),
                       kind: str = Query("", max_length=30), relation: str = Query("", max_length=40),
                       batches: str = Query("", max_length=500), version: str | None = Query(None, max_length=160)):
    from backend.app.services.knowledge.graph_views import local_view
    from backend.app.services.knowledge.store import knowledge_store
    counts = {}
    for item in filter(None,batches.split(",")):
        if not re.fullmatch(r"[a-z_]{1,40}:[0-9]{1,5}",item):
            raise HTTPException(422,"无效的展开数量")
        name,amount=item.split(":")
        counts[name]=int(amount)
    result=local_view(knowledge_store(),entity_id,depth,kind,relation,counts,version)
    if result is None:
        raise HTTPException(404,"图谱条目不存在")
    return result
