"""Inspect actual PDF evidence and the currently active LightRAG release."""

import json
import re
from time import monotonic
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend.app.api.dependencies import Runtime
from backend.app.auth import require_user
from backend.app.services.knowledge import pdf_jobs
from backend.app.services.knowledge.light_embeddings import BY_VERSION
from backend.app.services.knowledge.light_index import reader
from backend.app.services.knowledge.public_documents import PUBLIC
from backend.app.services.knowledge.retrieval import persistent_retrieval

router = APIRouter(prefix="/v1/knowledge/publications", tags=["publications"])
User = Annotated[dict, Depends(require_user)]


def file_for(digest, name):
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise HTTPException(404, "文献不存在")
    path = PUBLIC / digest / name
    if not path.is_file():
        raise HTTPException(404, "文献不存在")
    return path


def release_info(app):
    index = persistent_retrieval(app.services.knowledge.retriever)
    if not index or not (release := index.active()):
        return None, {}
    with index.store.engine.connect() as conn:
        rows = conn.execute(
            text("""SELECT document_id,count(*) FROM knowledge_chunk
            WHERE version=:v AND document_id LIKE 'PUB:%' GROUP BY document_id"""),
            {"v": release[0]},
        ).all()
    return release, dict(rows)


@router.get("")
def publications(_: User, app: Runtime):
    release, counts = release_info(app)
    items = []
    for path in PUBLIC.glob("*/publication.json"):
        m = json.loads(path.read_text())
        items.append(
            {k: m[k] for k in ("id", "title", "author", "year", "parsed_at", "counts")}
            | {"pages": len(m["pages"]), "indexed": counts.get("PUB:" + m["id"], 0)}
        )
    return {
        "items": sorted(items, key=lambda i: i["parsed_at"], reverse=True),
        "release": release[0] if release else None,
    }


@router.post("/jobs", status_code=202)
def import_job(
    _: User,
    file: UploadFile = File(...),
    title: str = Form(min_length=1, max_length=400),
    author: str = Form(min_length=1, max_length=300),
    year: str = Form(pattern=r"^\d{4}$"),
    source: str = Form(min_length=9, max_length=1200),
    license: str = Form(min_length=1, max_length=150),
):
    if urlsplit(source).scheme != "https" or not urlsplit(source).hostname:
        raise HTTPException(422, "请填写 HTTPS 出版来源")
    data = file.file.read(32 * 1024**2 + 1)
    if len(data) > 32 * 1024**2 or b"%PDF-" not in data[:1024]:
        raise HTTPException(422, "请选择 32 MB 以内的 PDF 文件")
    return pdf_jobs.submit(
        data,
        dict(
            title=title.strip(),
            author=author.strip(),
            year=year,
            source=source,
            license=license.strip(),
        ),
    )


@router.get("/jobs/{job}")
def progress(job: str, _: User):
    if (
        not re.fullmatch(r"[a-f0-9]{32}", job)
        or not (path := pdf_jobs.JOBS / job / "status.json").is_file()
    ):
        raise HTTPException(404, "任务不存在")
    return json.loads(path.read_text())


@router.get("/{digest}")
def publication(digest: str, _: User, app: Runtime):
    m = json.loads(file_for(digest, "publication.json").read_text())
    records = json.loads(file_for(digest, "records.json").read_text())
    release, counts = release_info(app)
    if release and counts.get("PUB:" + digest):
        index = persistent_retrieval(app.services.knowledge.retriever)
        with index.store.engine.connect() as conn:
            descriptions = dict(conn.execute(text("""SELECT id,payload->>'visual_description'
                FROM knowledge_chunk WHERE version=:v AND document_id=:doc
                AND payload ? 'visual_description'"""), {"v": release[0], "doc": "PUB:" + digest}).all())
        for record in records:
            if description := descriptions.get(record["id"]):
                record["visual_description"] = description
    return {
        **m,
        "records": records,
        "indexed": counts.get("PUB:" + digest, 0),
        "release": release[0] if release else None,
    }


@router.get("/{digest}/original")
def original(digest: str, _: User):
    return FileResponse(
        file_for(digest, "original.pdf"),
        media_type="application/pdf",
        filename="publication.pdf",
    )


class Question(BaseModel):
    query: str = Field(min_length=1, max_length=500)


@router.post("/{digest}/search")
def search(digest: str, body: Question, _: User, app: Runtime):
    file_for(digest, "publication.json")
    release, counts = release_info(app)
    embedding = BY_VERSION.get(release[1].get("embedding")) if release else None
    if (
        not release
        or not counts.get("PUB:" + digest)
        or not embedding
    ):
        raise HTTPException(409, "这份文献尚未发布到混合检索索引")
    started = monotonic()
    try:
        ids = reader.search(
            release[0],
            embedding,
            [body.query.strip()],
            45,
        )
    except (TimeoutError, RuntimeError, OSError) as exc:
        raise HTTPException(503, "本机混合检索暂未就绪，请重试") from exc
    records = {
        r["id"]: r for r in json.loads(file_for(digest, "records.json").read_text())
    }
    hits = [{"rank": rank, "id": id} for rank, id in enumerate(ids, 1) if id in records]
    return {
        "hits": hits,
        "returned": len(ids),
        "release": release[0],
        "engine": "LightRAG mix",
        "milliseconds": round(1000 * (monotonic() - started)),
    }
