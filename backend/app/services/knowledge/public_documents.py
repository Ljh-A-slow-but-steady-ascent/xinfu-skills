"""Source-addressed multimodal publication bundles. Only populated by the import CLI."""
import base64
import asyncio
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import tempfile
from urllib.parse import urlsplit

from backend.app.services.knowledge.light_roles import DEEPSEEK_CHAT_ENDPOINT, role_endpoint
from backend.app.services.privacy.network import hospital_endpoint

PUBLIC = Path(os.getenv("XINFU_PUBLIC_DOCUMENTS_ROOT") or
              Path(__file__).resolve().parents[4] / "data/knowledge/public_documents")
MEDIA = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


def approved_pdf(original):
    """Verify an operator-listed public file before allowing off-host ingestion."""
    allowed = set(os.getenv("XINFU_PUBLIC_INGEST_SHA256", "").split())
    if not allowed or original.suffix.lower() != ".pdf" or not original.is_file():
        return False
    with original.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() in allowed


async def describe_figure(rag, asset):
    return await rag.role_llm_funcs["vlm"](
        "Describe observable content of this published figure for search indexing. "
        "Transcribe visible labels and distinguish them from interpretation. Do not infer a diagnosis.",
        image_inputs=[{"base64": base64.b64encode(asset.read_bytes()).decode(),
                       "mime_type": MEDIA[asset.suffix.lower().lstrip(".")]}],
    )


def pdf_figures(bundle, records, vision):
    from backend.app.services.knowledge.light_index import open_engine

    if vision is None or (vision[0] == DEEPSEEK_CHAT_ENDPOINT and not approved_pdf(bundle / "original.pdf")):
        return {}
    images = [item for item in records if item["modality"] == "image" and item.get("asset_url")]
    if not images:
        return {}
    revision = hashlib.sha256(f"figure-v1\0{vision[0]}\0{vision[1]}".encode()).hexdigest()[:16]
    cache = bundle / f"vision-{revision}.json"
    if cache.is_file():
        return json.loads(cache.read_text(encoding="utf-8"))

    async def annotate():
        with tempfile.TemporaryDirectory() as scratch:
            rag = await open_engine(Path(scratch), bundle.name, public_ingest=True)
            try:
                descriptions = {}
                for item in images:
                    asset = bundle / item["asset_url"].rsplit("/", 1)[-1]
                    if asset.suffix.lower().lstrip(".") not in MEDIA or not asset.is_file():
                        raise ValueError("公开图版资源不存在或格式不受支持")
                    description = (await describe_figure(rag, asset)).strip()
                    if not description:
                        raise ValueError("公开图版未返回可索引描述")
                    descriptions[item["id"]] = description
                return descriptions
            finally:
                await rag.finalize_storages()

    descriptions = asyncio.run(annotate())
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=bundle, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(descriptions, stream, ensure_ascii=False)
            stream.flush()
            temporary.replace(cache)
        finally:
            temporary.unlink(missing_ok=True)
    return descriptions


def published_chunks(directory):
    for manifest in sorted(directory.glob("*/records.json")) if directory.is_dir() else ():
        records = json.loads(manifest.read_text(encoding="utf-8"))
        if (manifest.parent / "publication.json").is_file():
            descriptions = pdf_figures(manifest.parent, records, role_endpoint("vlm", public_ingest=True))
            for item in records:
                if item["id"] in descriptions:
                    item = {**item, "visual_description": descriptions[item["id"]]}
                yield item
            continue
        prose = {}
        for item in records:
            if item["modality"] == "text":
                prose.setdefault(item["parent_block"], []).append(item)
        for items in prose.values():
            body = "".join(i["content"] for i in items)
            # The SDK also writes each figure/table/equation as a dedicated sidecar.
            body = re.sub(r"<(table|drawing|equation)\b[^>]*>.*?</\1>", "", body, flags=re.S | re.I).strip()
            for index, offset in enumerate(range(0, len(body), 900)):
                yield {**items[index], "content": body[offset:offset+900]}
        for item in records:
            if item["modality"] == "text":
                continue
            if item["modality"] == "table":
                from lxml import html
                body = item["content"].strip()
                if body.startswith("<"):
                    rows = [[" ".join(cell.text_content().split()) for cell in tr.xpath("./th|./td")]
                            for tr in html.fromstring(body).xpath(".//tr")]
                else:
                    try:
                        rows = json.loads(body)
                    except ValueError:
                        rows = []
                if isinstance(rows, list) and rows and all(isinstance(row, list) for row in rows):
                    rows = [[str(c) for c in row] for row in rows]
                    item = {**item, "content": "\n".join(" | ".join(row) for row in rows),
                            "table_rows": [row[:20] for row in rows[:30]]}
            yield item


async def prepare(file, source, title, version, license_name, parser, directory=PUBLIC):
    from lightrag.parser.base import ParseContext
    from lightrag.parser.registry import get_parser, suffix_capabilities
    from backend.app.services.knowledge.light_index import open_engine
    if urlsplit(source).scheme != "https" or not urlsplit(source).hostname:
        raise ValueError("公开文献必须注明 HTTPS 来源")
    if file.suffix.lower().lstrip(".") not in suffix_capabilities(parser):
        raise ValueError(f"{parser} 不支持 {file.suffix}")
    if parser in {"mineru", "docling"}:
        key = "MINERU_LOCAL_ENDPOINT" if parser == "mineru" else "DOCLING_ENDPOINT"
        hospital_endpoint(os.getenv(key, ""))
        if parser == "mineru" and os.getenv("MINERU_API_MODE", "local") != "local":
            raise ValueError("MinerU 使用院内解析服务")
    os.environ["NATIVE_MD_IMAGE_DOWNLOAD_ENABLED"] = "false"
    vision = role_endpoint("vlm", public_ingest=True)
    if vision and vision[0] == DEEPSEEK_CHAT_ENDPOINT and not approved_pdf(file):
        vision = None
    stamp = json.dumps([source, title, version, license_name, parser, vision[1] if vision else ""],
                       ensure_ascii=False).encode()
    digest = hashlib.sha256(file.read_bytes() + stamp).hexdigest()
    dest = directory / digest
    if (dest / "records.json").is_file():
        return dest
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staging = Path(tmp)
        bundle = staging / "bundle"
        bundle.mkdir()
        temp_file = staging / ("publication" + file.suffix.lower())
        shutil.copyfile(file, temp_file)
        rag = await open_engine(staging / "parse-store", digest, public_ingest=True)
        try:
            result = await get_parser(parser).parse(ParseContext(rag, "doc-" + digest, str(temp_file), {
                "content": "", "parse_engine": parser}))
            blocks = Path(result.blocks_path)
            rows = [json.loads(line) for line in blocks.read_text().splitlines()]
            doc_id = "PUB:" + digest
            records = []
            def record(id, text, kind, section, block, **metadata):
                if not text.strip():
                    return
                records.append(dict(id=doc_id + "#" + id, document_id=doc_id, title=title, document_name=title,
                    organization=urlsplit(source).hostname, year=version, version=version, section=section,
                    page=block, content=text, source=source, chunk_index=len(records), file_key=doc_id,
                    canonical_source=source + "#" + id, source_kind="public_document", authoritative=False,
                    modality=kind, parent_block=block, parser=parser, license=license_name, **metadata))
            for row in rows[1:]:
                block = row["blockid"]
                # Keep the SDK block locator and split long sections for the local embedding window.
                body = row.get("content", "")
                for offset in range(0, len(body), 900):
                    record(f"{block}-{offset}", body[offset:offset+900], "text", row.get("heading") or title, block,
                           positions=row.get("positions", []))
            for group, kind in (("tables","table"), ("equations","equation"), ("drawings","image")):
                for sidecar in blocks.parent.glob("*." + group + ".json"):
                    items = json.loads(sidecar.read_text()).get(group, {})
                    for item in items.values():
                        metadata = {}
                        body = item.get("content") or item.get("caption") or ""
                        if kind == "image" and item.get("path"):
                            asset = (blocks.parent / item["path"]).resolve()
                            if not asset.is_relative_to(blocks.parent.resolve()):
                                raise ValueError("图版资源超出解析目录")
                            ext = asset.suffix.lower().lstrip(".")
                            if ext in MEDIA:
                                data = asset.read_bytes()
                                name = hashlib.sha256(data).hexdigest() + "." + ext
                                (bundle / name).write_bytes(data)
                                metadata["asset_url"] = f"/v1/knowledge/public-assets/{digest}/{name}"
                                if vision:
                                    metadata["visual_description"] = await describe_figure(rag, asset)
                        record(item["id"], body or item.get("heading") or title, kind,
                               item.get("heading") or title, item["blockid"], **metadata)
            if not records:
                raise ValueError("解析器未返回可索引的公开资料")
            (bundle / "records.json").write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        finally:
            await rag.finalize_storages()
        try:
            bundle.rename(dest)
        except OSError:
            if not (dest / "records.json").is_file():
                raise
    return dest
