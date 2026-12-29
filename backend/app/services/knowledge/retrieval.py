"""Persistent keyword and model-versioned LightRAG indexes."""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict

from sqlalchemy import text

from backend.app.services.knowledge.literature import chunks
from backend.app.services.knowledge.light_embeddings import BGE_M3, BY_VERSION
from backend.app.services.knowledge.store import knowledge_store
from backend.app.services.rag.retriever import DOCUMENT_DIR, LocalRagRetriever, _expand_query, _tokens

DDL = (
    """CREATE TABLE IF NOT EXISTS knowledge_corpus (
        version text PRIMARY KEY, statistics jsonb NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS knowledge_search_active (
        slot integer PRIMARY KEY, version text NOT NULL REFERENCES knowledge_corpus(version))""",
    """CREATE TABLE IF NOT EXISTS knowledge_chunk (
        version text NOT NULL REFERENCES knowledge_corpus(version), id text NOT NULL,
        document_id text NOT NULL, chunk_index integer NOT NULL, payload jsonb NOT NULL,
        keywords tsvector NOT NULL, embedding vector(384), PRIMARY KEY (version, id))""",
    """CREATE INDEX IF NOT EXISTS knowledge_chunk_keywords_idx ON knowledge_chunk USING gin (keywords)""",
    """CREATE INDEX IF NOT EXISTS knowledge_chunk_id_idx ON knowledge_chunk(id)""",
    """CREATE INDEX IF NOT EXISTS knowledge_chunk_document_idx ON knowledge_chunk(version, document_id, chunk_index)""",
)


def build_index(store, *, literature=None, dense=True, activate=True):
    retriever = LocalRagRetriever()
    embedding = BGE_M3 if dense else None
    from backend.app.services.knowledge.public_documents import PUBLIC, approved_pdf, published_chunks
    from backend.app.services.knowledge.light_roles import DEEPSEEK_CHAT_ENDPOINT, role_endpoint
    bulk_dir = PUBLIC.parent / "medlineplus"
    bulk_file = bulk_dir / "chunks.jsonl"
    medlineplus = None
    bulk_documents = []
    if bulk_file.is_file():
        with bulk_file.open(encoding="utf-8") as source:
            bulk_documents = [json.loads(line) for line in source if line.strip()]
        medlineplus = json.loads((bulk_dir / "manifest.json").read_text(encoding="utf-8"))
        if medlineplus["chunks"] != len(bulk_documents):
            raise ValueError("MedlinePlus chunks and manifest do not match")
    public = list(published_chunks(PUBLIC))
    documents = [*retriever.documents, *public, *(chunks(literature) if literature else []), *bulk_documents]
    # Include graph summaries in the same offline retrieval corpus.
    from backend.app.services.knowledge.seed import seed
    _, _, graph_sources = seed()
    for item in graph_sources.values():
        if not item["summary"] or not item["url"]:
            continue
        id = "KG:" + item["id"]
        documents.append({"id": id, "document_id": id, "title": item["title"], "document_name": item["title"],
            "organization": item["title"].split(" · ")[0], "year": item["version"], "section": item["locator"],
            "page": item["locator"], "version": item["version"], "content": item["summary"],
            "source": item["url"], "chunk_index": 0, "file_key": id,
            "canonical_source": item["url"].split("#")[0], "source_kind": "source_summary", "authoritative": True})
    extraction = role_endpoint("extract", public_ingest=True) if embedding else None
    extract_ids = []
    if extraction:
        if extraction[0] == DEEPSEEK_CHAT_ENDPOINT:
            allowed = {bundle.name for bundle in PUBLIC.glob("*/") if approved_pdf(bundle / "original.pdf")}
            public = [item for item in public if item["document_id"].removeprefix("PUB:") in allowed]
        extract_ids = sorted(item["id"] for item in public)
    fingerprint = hashlib.sha256(json.dumps(
        [embedding.version if embedding else "lexical", "lightrag-mix-v2", extraction[1] if extraction else "",
         seed()[1], documents, *([extract_ids] if extract_ids else [])], sort_keys=True, ensure_ascii=False,
    ).encode()).hexdigest()[:24]
    stats = {"version": fingerprint, "chunks": len(documents),
             "documents": len({item["document_id"] for item in documents}),
             "embedding": embedding.version if embedding else None}
    if embedding:
        stats["embedding_dimensions"] = embedding.dimensions
    if extract_ids:
        stats["public_extraction"] = {"model": extraction[1], "passages": len(extract_ids)}
    if medlineplus:
        stats["medlineplus"] = medlineplus
    with store.engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(79438202)"))
        for statement in DDL:
            conn.execute(text(statement))
        if conn.scalar(text("SELECT version FROM knowledge_corpus WHERE version=:v"), {"v": fingerprint}) is None:
            conn.execute(text("INSERT INTO knowledge_corpus VALUES (:v, CAST(:stats AS jsonb))"),
                         {"v": fingerprint, "stats": json.dumps(stats)})
            for start in range(0, len(documents), 12):
                batch = documents[start:start + 12]
                conn.execute(text("""INSERT INTO knowledge_chunk
                    (version,id,document_id,chunk_index,payload,keywords,embedding)
                    VALUES (:v,:id,:doc,:idx,CAST(:payload AS jsonb),setweight(to_tsvector('simple',:title),'A') ||
                            setweight(to_tsvector('simple',:terms),'B'),NULL)"""), [
                    {"v": fingerprint, "id": item["id"], "doc": item["document_id"], "idx": item["chunk_index"],
                     "payload": json.dumps(item, ensure_ascii=False), "terms": " ".join(_tokens(item["content"])),
                     "title": " ".join(_tokens(" ".join([item["title"], item["section"],
                         *item.get("conditions", []), *item.get("aliases", [])])))}
                    for item in batch])
    if embedding:
        from backend.app.services.knowledge.light_index import build
        build(store, fingerprint, embedding, extract_ids=extract_ids)
    if activate:
        with store.engine.begin() as conn:
            activate_index(conn, fingerprint)
    return stats


def reembed_published_index(store, *, activate=True):
    """Re-encode the published corpus without changing document or citation IDs."""
    from backend.app.services.knowledge.light_index import build

    retriever = LocalRagRetriever()
    active = PersistentRetrieval(retriever, store=store).active()
    if not active:
        raise RuntimeError("没有可重建的已发布索引")
    source, statistics = active
    embedding = BGE_M3
    if statistics.get("embedding") == embedding.version:
        return statistics
    fingerprint = hashlib.sha256(f"{source}\0{embedding.version}".encode()).hexdigest()[:24]
    stats = {**statistics, "version": fingerprint, "embedding": embedding.version,
             "embedding_dimensions": embedding.dimensions, "source_index_version": source}
    with store.engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(79438202)"))
        created = conn.execute(text("""INSERT INTO knowledge_corpus VALUES (:v,CAST(:stats AS jsonb))
            ON CONFLICT (version) DO NOTHING"""), {"v": fingerprint, "stats": json.dumps(stats)})
        if created.rowcount:
            copied = conn.execute(text("""INSERT INTO knowledge_chunk
                (version,id,document_id,chunk_index,payload,keywords)
                SELECT :v,id,document_id,chunk_index,payload,keywords FROM knowledge_chunk WHERE version=:source"""),
                {"v": fingerprint, "source": source})
            if copied.rowcount != stats["chunks"]:
                raise RuntimeError("索引片段数与已发布目录不一致")
    build(store, fingerprint, embedding)
    if activate:
        with store.engine.begin() as conn:
            if not conn.execute(text("""UPDATE knowledge_search_active SET version=:v
                WHERE slot=1 AND version IN (:source,:v)"""), {"v": fingerprint, "source": source}).rowcount:
                raise RuntimeError("当前发布版本已变化，请重建最新版本")
    return stats


def activate_index(conn, version):
    conn.execute(text("""INSERT INTO knowledge_search_active VALUES (1,:v)
                      ON CONFLICT (slot) DO UPDATE SET version=excluded.version"""), {"v": version})


class PersistentRetrieval:
    def __init__(self, retriever, *, store=None):
        self.retriever = retriever
        self.store = store if store is not None else knowledge_store()

    def active(self):
        with self.store.engine.connect() as conn:
            if conn.scalar(text("SELECT to_regclass('knowledge_search_active')")) is None:
                return None
            return conn.execute(text("""SELECT c.version,c.statistics FROM knowledge_corpus c
                JOIN knowledge_search_active a ON a.version=c.version WHERE a.slot=1""")).first()

    def overview(self):
        release = self.active()
        if not release:
            return None
        version, stats = release
        with self.store.engine.connect() as conn:
            rows = conn.execute(text("""SELECT COALESCE(payload->>'source_kind','other'), COUNT(*)
                FROM knowledge_chunk WHERE version=:version GROUP BY 1 ORDER BY 2 DESC, 1"""),
                {"version": version}).all()
        return {**stats, "distribution": [{"kind": kind, "chunks": count} for kind, count in rows]}

    def library(self, query="", source="", risk="", category=""):
        release = self.active()
        if not release:
            return None
        version, _ = release
        with self.store.engine.connect() as conn:
            rows = conn.execute(text("""
                WITH documents AS (
                    SELECT DISTINCT ON (document_id) document_id, id AS chunk_id,
                      coalesce(payload->>'document_name', payload->>'title') AS title,
                      payload->>'organization' AS source, payload->>'year' AS year,
                      payload->>'source_kind' AS source_kind, payload->>'collection' AS collection,
                      payload->>'risk' AS risk, payload->'entity_ids' AS entity_ids,
                      count(*) OVER (PARTITION BY document_id) AS chunk_count
                    FROM knowledge_chunk WHERE version=:v ORDER BY document_id, chunk_index, id
                ), matches AS (
                    SELECT DISTINCT document_id FROM knowledge_chunk
                    WHERE version=:v AND (:query='' OR strpos(lower(concat_ws(' ', payload->>'title',
                      payload->>'section', payload->>'content', payload->>'conditions',
                      payload->>'aliases', payload->>'entity_ids')), :query)>0)
                )
                SELECT documents.*, matches.document_id IS NOT NULL AS matched
                FROM documents LEFT JOIN matches USING (document_id)
                ORDER BY lower(title), document_id
            """), {"v": version, "query": query.strip().lower()}).mappings().all()
        return {
            "index_version": version,
            "sources": sorted({row["source"] for row in rows if row["source"]}, key=str.casefold),
            "items": [
                {key: value for key, value in row.items() if key != "matched"}
                for row in rows if row["matched"] and
                (not source or row["source"] == source) and (not risk or row["risk"] == risk) and
                (not category or (row["collection"] or row["source_kind"]) == category or
                 (category == "medlineplus" and row["collection"] in {"health_topics", "genetics"}))
            ],
        }

    def library_document(self, document_id, index_version=None):
        if not index_version:
            release = self.active()
            if not release:
                return None
            index_version = release[0]
        with self.store.engine.connect() as conn:
            chunks = conn.scalars(text("""
                SELECT payload FROM knowledge_chunk WHERE version=:v AND document_id=:doc
                ORDER BY chunk_index,id
            """), {"v": index_version, "doc": document_id}).all()
        if not chunks:
            return None
        first = chunks[0]
        return {
            "document_id": document_id, "index_version": index_version,
            "title": first.get("document_name") or first["title"], "source": first["organization"],
            "year": first["year"], "source_url": first["source"], "chunk_count": len(chunks),
            "front_matter": {"version": first["version"]},
            "chunks": [{key: item.get(key) for key in ("id", "section", "page", "modality")} for item in chunks],
        }

    def entity_passages(self, version, entity_id, terms, source_ids):
        """Resolve indexed sources before doing any query-time retrieval."""
        with self.store.engine.connect() as conn:
            rows = conn.execute(text("""WITH candidates AS (
                SELECT document_id, id, chunk_index, payload,
                    CASE
                      WHEN payload->>'source_kind' = 'guideline_summary' AND EXISTS (
                          SELECT 1 FROM jsonb_array_elements_text(payload->'conditions') AS term(value)
                          WHERE lower(term.value) = ANY(CAST(:terms AS text[]))
                      ) THEN 0
                      WHEN jsonb_exists(payload->'entity_ids', :entity) THEN 1
                      WHEN id = ANY(CAST(:sources AS text[])) THEN 2
                    END AS rank
                FROM knowledge_chunk WHERE version=:version
            ), documents AS (
                SELECT DISTINCT ON (document_id) * FROM candidates WHERE rank IS NOT NULL
                ORDER BY document_id, rank, chunk_index, id
            )
            SELECT payload, rank FROM documents ORDER BY rank,
              CASE WHEN rank=0 THEN jsonb_array_length(payload->'conditions') ELSE 0 END,
              payload->>'title', id LIMIT 10"""), {
                "version": version, "entity": entity_id, "terms": [value.casefold() for value in terms],
                "sources": ["KG:" + id for id in source_ids],
            }).all()
        return [{**self.retriever._result(payload, "知识图谱 · 条目资料"), "index_version": version,
                 "match": ("指南主题", "已关联病种", "实体来源")[rank]} for payload, rank in rows]

    def published(self, queries, limit, timeout=25, *, index_version=None, entity_terms=(), **native):
        """Resolve passages from the active immutable LightRAG release."""
        if index_version:
            with self.store.engine.connect() as conn:
                release = conn.execute(text("SELECT version,statistics FROM knowledge_corpus WHERE version=:v"),
                                       {"v": index_version}).first()
        else:
            release = self.active()
        if not release:
            return None, []
        version, stats = release
        embedding = BY_VERSION.get(stats.get("embedding"))
        if not embedding:
            return version, []
        from backend.app.services.knowledge.light_index import reader
        ids = reader.search(version, embedding, queries, timeout,
                            entity_terms=entity_terms, **native) if queries else []
        return version, self.read(ids[:limit], False, index_version=version, backend=embedding.backend)

    def search(self, queries, limit, timeout=None):
        release = self.active()
        if not release:
            return None
        version, stats = release
        if stats.get("embedding") in BY_VERSION:
            return self.published(queries, limit, timeout=timeout or 25, index_version=version)[1]
        expanded = [_expand_query(query) for query in queries]
        backend = "PostgreSQL 倒排 / RRF"
        by_id, rrf, lexical = {}, defaultdict(float), defaultdict(float)

        def collect(rows, scores):
            for rank, (id, payload, score) in enumerate(rows, start=1):
                by_id[id] = payload
                rrf[id] += 1 / (60 + rank)
                scores[id] = max(scores[id], float(score))

        with self.store.engine.connect() as conn:
            for query in expanded:
                tokens = list(dict.fromkeys(_tokens(query)))[:140]
                if tokens:
                    collect(conn.execute(text("""SELECT id,payload,ts_rank_cd(keywords,q,32) AS score
                        FROM knowledge_chunk, to_tsquery('simple',:q) q
                        WHERE version=:v AND keywords @@ q
                        ORDER BY score DESC,id LIMIT 24"""), {"v": version, "q": " | ".join(tokens)}), lexical)
        found = set()
        result = []
        for id in sorted(rrf, key=lambda id: (-rrf[id], id)):
            item = self.retriever._result(by_id[id], backend)
            if item["canonical_source"] in found:
                continue
            found.add(item["canonical_source"])
            score = lexical[id]
            item.update(score=min(1., score), query="；".join(expanded), queries=queries,
                        retrieval_scores={"keyword": lexical[id], "dense": None, "rrf": rrf[id]})
            result.append(item)
            if len(result) == limit:
                break
        return result

    def read(self, ids, include_neighbors, *, index_version=None, backend="local_read"):
        pinned = bool(index_version)
        if not index_version:
            release = self.active()
            if not release:
                return []
            index_version = release[0]
        output = {}
        with self.store.engine.connect() as conn:
            for id in ids:
                if pinned:
                    sql = "SELECT version,payload FROM knowledge_chunk WHERE id=:id AND version=:v"
                else:
                    sql = """SELECT version,payload FROM knowledge_chunk WHERE id=:id
                        ORDER BY (version=:v) DESC,version DESC LIMIT 1"""
                match = conn.execute(text(sql), {"v": index_version, "id": id}).first()
                if not match:
                    continue
                chunk_version, item = match
                output[id] = {**self.retriever._result(item, backend), "index_version": chunk_version,
                              "available": item.get("available", ""), "is_neighbor": False, "requested_evidence_id": id,
                              "chunk_index": item["chunk_index"]}
                if include_neighbors:
                    result = conn.execute(text("""SELECT id,payload FROM knowledge_chunk
                        WHERE version=:v AND document_id=:doc AND abs(chunk_index-:idx)=1
                        ORDER BY chunk_index,id"""),
                        {"v": chunk_version, "doc": item["document_id"], "idx": item["chunk_index"]})
                    for neighbor, payload in result:
                        output.setdefault(neighbor, {**self.retriever._result(payload), "is_neighbor": neighbor not in ids,
                                                       "requested_evidence_id": id, "index_version": chunk_version,
                                                       "chunk_index": payload["chunk_index"]})
        return list(output.values())


def persistent_retrieval(retriever):
    if os.getenv("XINFU_KNOWLEDGE_DSN") and retriever.document_dir == DOCUMENT_DIR:
        return PersistentRetrieval(retriever)
    return None
