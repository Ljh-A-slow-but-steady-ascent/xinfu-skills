"""Local LightRAG mix retrieval over released public evidence. No patient indexing."""
import asyncio
import fcntl
import logging
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import text

from backend.app.services.knowledge.light_embeddings import BGE_M3
from backend.app.services.knowledge.seed import seed
from backend.app.services.knowledge.light_roles import IntranetReranker, role_configs, role_endpoint

ROOT = Path(os.getenv("XINFU_LIGHTRAG_ROOT") or Path(__file__).resolve().parents[4] / "data/knowledge/lightrag")
PUBLISH_ROOT = Path(os.getenv("XINFU_LIGHTRAG_PUBLISH_ROOT") or ROOT)
FORMAT = "v1"
logger = logging.getLogger(__name__)


class CharacterBudget:
    """Offline length accounting for context-only retrieval (no generative tokenizer)."""
    def encode(self, value):
        return list(map(ord, value))

    def decode(self, values):
        return "".join(map(chr, values))


async def open_engine(directory, version, reranker=None, *, embedding=BGE_M3, public_ingest=False):
    from lightrag import LightRAG
    logging.getLogger("lightrag").setLevel(logging.WARNING)
    from lightrag.utils import EmbeddingFunc, Tokenizer

    async def embed(texts):
        return await embedding.encode(texts)

    async def no_generation(*args, **kwargs):
        raise RuntimeError("LightRAG uses supplied terms and retrieves evidence locally")

    roles = role_configs(public_ingest=public_ingest)
    engine = LightRAG(working_dir=str(directory), workspace=version,
                      tokenizer=Tokenizer("unicode", CharacterBudget()),
                      embedding_func=EmbeddingFunc(embedding_dim=embedding.dimensions, max_token_size=embedding.max_tokens,
                                                   model_name=embedding.storage_model, func=embed),
                      embedding_batch_num=12, embedding_func_max_async=1,
                      llm_model_func=no_generation, role_llm_configs=roles,
                      rerank_model_func=reranker, min_rerank_score=reranker.min_score if reranker else 0.0,
                      vlm_process_enable="vlm" in roles, enable_llm_cache=False,
                      enable_llm_cache_for_entity_extract=False)
    await engine.initialize_storages()
    return engine


def public_graph(documents):
    from backend.app.services.knowledge.graph_rag import RELATIONS
    nodes, edges, _ = seed()
    chunks = [{"content": f"{doc['id']}\n{doc['title']}\n{doc['content']}", "source_id": doc["id"],
               "file_path": doc["id"]} for doc in documents]
    ids = {chunk["source_id"] for chunk in chunks}
    entities, relationships = {}, []
    for edge in edges:
        source = "KG:" + edge["evidence_id"]
        if source not in ids:
            continue
        for key in ("subject", "object"):
            node = nodes[edge[key]]
            entities[node["id"]] = dict(entity_name=node["id"], entity_type=node["kind"],
                description=" ".join([node["name"], node["english"], *node["aliases"], node["summary"]]),
                source_id=source, file_path=source)
        subject, target = nodes[edge["subject"]], nodes[edge["object"]]
        label = RELATIONS[edge["relation"]][0]
        relationships.append(dict(src_id=subject["id"], tgt_id=target["id"], keywords=label,
            description=f"{subject['name']} {label} {target['name']}", source_id=source, file_path=source))
    indexed_topics = set()
    for doc in documents:
        if doc.get("corpus") and doc.get("entity_ids") and doc["document_id"] not in indexed_topics:
            indexed_topics.add(doc["document_id"])
            ref = {"source_id": doc["id"], "file_path": doc["id"]}
            article = doc["document_id"]
            entities[article] = dict(entity_name=article, entity_type="health_topic", description=doc["title"], **ref)
            for id in doc["entity_ids"]:
                entities.setdefault(id, dict(entity_name=id, entity_type="disease",
                                    description=" ".join(doc["conditions"]), **ref))
                relationships.append(dict(src_id=article, tgt_id=id, keywords="health topic disease reference",
                    description=f"{doc['title']} is a MedlinePlus topic indexed for {id}", **ref))
        if doc.get("source_kind") != "public_document":
            continue
        ref = {"source_id": doc["id"], "file_path": doc["id"]}
        section = doc["document_id"] + ":" + doc["parent_block"]
        entities[section] = dict(entity_name=section, entity_type="section", description=doc["section"], **ref)
        entities[doc["id"]] = dict(entity_name=doc["id"], entity_type=doc["modality"],
                                   description=doc.get("visual_description") or doc["content"][:900], **ref)
        relationships.append(dict(src_id=section, tgt_id=doc["id"], keywords="文献组成",
                                  description=f"{doc['section']} 包含 {doc['modality']}", **ref))
    return dict(chunks=chunks, entities=list(entities.values()), relationships=relationships)


def build(store, version, embedding, *, extract_ids=()):
    """Publish the entire immutable directory before the PG corpus pointer switches."""
    PUBLISH_ROOT.mkdir(parents=True, exist_ok=True)
    target = PUBLISH_ROOT / (FORMAT + "-" + version)
    with (PUBLISH_ROOT / ".build.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.is_dir():
            return
        with store.engine.connect() as conn:
            docs = conn.scalars(text("SELECT payload FROM knowledge_chunk WHERE version=:v ORDER BY id"),
                                {"v": version}).all()
        if not docs:
            raise ValueError("Cannot publish an empty LightRAG index")
        extract_ids = set(extract_ids)
        with tempfile.TemporaryDirectory(dir=PUBLISH_ROOT) as staging:
            path = Path(staging) / "index"
            async def publish():
                engine = await open_engine(path, version, embedding=embedding, public_ingest=True)
                try:
                    await engine.ainsert_custom_kg(public_graph(docs))
                    public = [d for d in docs if d["id"] in extract_ids]
                    if public:
                        from lightrag.utils import sanitize_text_for_encoding
                        from lightrag.utils_pipeline import compute_text_content_hash

                        # Upload form fields can be edited independently of the approved file.
                        unique = {}
                        for doc in public:
                            passage = sanitize_text_for_encoding(
                                f"{doc['content']}\n{doc.get('visual_description', '')}".strip()
                            )
                            unique.setdefault(compute_text_content_hash(passage), (doc["id"], passage))
                        ids = [id for id, _ in unique.values()]
                        await engine.ainsert([passage for _, passage in unique.values()], ids=ids, file_paths=ids)
                        for id in ids:
                            status = await engine.doc_status.get_by_id(id)
                            if not status or status["status"] != "processed":
                                raise RuntimeError("公开文献实体抽取未完成，本次索引未发布")
                finally:
                    await engine.finalize_storages()
            asyncio.run(publish())
            os.rename(path, target)


def snapshot_directory(version):
    target = ROOT / (FORMAT + "-" + version)
    source = PUBLISH_ROOT / target.name
    if target.is_dir() or not source.is_dir():
        return target

    # LightRAG's file-backed storage grants an exclusive lock per workspace.
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / ".snapshot.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not target.is_dir():
            with tempfile.TemporaryDirectory(dir=ROOT) as staging:
                copy = Path(staging) / "index"
                shutil.copytree(source, copy, ignore=shutil.ignore_patterns(".lightrag*.lock"))
                copy.rename(target)
    return target


class LightReader:
    """All SDK storage handles and asyncio primitives belong to one event loop."""
    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lightrag")
        self.runner = None
        self.engine = None
        self.version = None
        self.reranker = None

    async def _query(self, version, embedding, queries, *, entity_terms=(),
                     use_keywords=False, answer=None, on_delta=None):
        from lightrag import QueryParam
        if self.version != version:
            reranker = IntranetReranker.configured()
            if self.engine is not None:
                await self.engine.finalize_storages()
                self.engine = self.version = self.reranker = None
            self.engine = await open_engine(snapshot_directory(version), version, reranker, embedding=embedding)
            self.version = version
            self.reranker = reranker
        low_keywords = list(entity_terms) or queries[:1]
        high_keywords = queries
        params = QueryParam(
            mode="mix", hl_keywords=high_keywords, ll_keywords=low_keywords,
            top_k=self.engine.top_k,
            chunk_top_k=self.engine.chunk_top_k,
            enable_rerank=True,
        )
        keywords = role_endpoint("keywords") if use_keywords else None
        generator = role_endpoint("query") if answer is not None else None
        query = " ".join(queries)
        before = self.reranker.completed
        try:
            if keywords:
                params.ll_keywords = []
                params.hl_keywords = []
            if generator:
                params.stream = True
                params.response_type = "简短中文证据综述"
                params.user_prompt = ("用简体中文根据索引中的公开来源回答，正文标注对应的 [n]。"
                                      "清楚区分现有证据和需要进一步核对的线索。正文控制在约 250 个中文字符。")
                result = await self.engine.aquery_llm(query, param=params)
            else:
                result = await self.engine.aquery_data(query, param=params)
        except Exception:
            if not (keywords or generator):
                raise
            logger.warning("LightRAG LLM 角色调用失败，继续读取原文")
            if answer is not None:
                answer["unavailable"] = True
            params.hl_keywords, params.ll_keywords = high_keywords, low_keywords
            result = await self.engine.aquery_data(query, param=params)
            generator = keywords = None
        chunks = (result.get("data") or {}).get("chunks", [])
        if chunks and self.reranker.completed == before:
            # The SDK falls back to unranked candidates if its reranker failed.
            raise RuntimeError("LightRAG 院内重排未完成")
        if result.get("metadata", {}).get("failure_reason") == "no_results":
            return []
        if result.get("status") == "failure" and not result.get("data"):
            raise RuntimeError("LightRAG evidence query failed")
        if answer is not None:
            answer["keyword_model"] = keywords[1] if keywords else ""
            answer["keywords"] = (result.get("metadata") or {}).get("keywords") or {}
            response = result.get("llm_response") or {}
            if generator and response.get("llm_generated"):
                try:
                    if response.get("is_streaming"):
                        parts = []
                        async for delta in response["response_iterator"]:
                            parts.append(delta)
                            if on_delta:
                                on_delta(delta)
                        content = "".join(parts)
                    else:
                        content = response.get("content") or ""
                    answer.update(text=content, model=generator[1],
                                  references=(result.get("data") or {}).get("references", []))
                except Exception:
                    logger.warning("LightRAG 答案流中断，已保留检索结果")
                    answer["unavailable"] = True
        return list(dict.fromkeys(item["file_path"] for item in chunks))

    def close(self):
        def finish():
            if self.runner:
                if self.engine:
                    self.runner.run(self.engine.finalize_storages())
                self.runner.close()
            self.engine = self.runner = self.version = self.reranker = None
        if self.runner:
            self.worker.submit(finish).result()

    def search(self, version, embedding, queries, timeout, *, entity_terms=(),
               use_keywords=False, answer=None, on_delta=None):
        if not snapshot_directory(version).is_dir():
            raise RuntimeError("已发布 LightRAG 索引文件不存在")
        def run():
            if self.runner is None:
                self.runner = asyncio.Runner()
            async def run_query():
                async with asyncio.timeout(timeout):
                    return await self._query(version, embedding, queries, entity_terms=entity_terms,
                                             use_keywords=use_keywords, answer=answer, on_delta=on_delta)
            return self.runner.run(run_query())
        job = self.worker.submit(run)
        try:
            return job.result(timeout=timeout)
        except TimeoutError:
            job.cancel()
            raise


reader = LightReader()
