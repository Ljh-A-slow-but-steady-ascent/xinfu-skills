from __future__ import annotations

from typing import Any

from backend.app.services.knowledge.graph_rag import GraphRag
from backend.app.services.knowledge.light_embeddings import BY_VERSION
from backend.app.services.knowledge.retrieval import persistent_retrieval
from backend.app.services.knowledge.store import knowledge_store
from backend.app.services.privacy import EgressGuard
from backend.app.services.privacy.egress import sanitize_text
from backend.app.services.rag import LocalRagRetriever
from backend.app.services.rag.evidence import SearchEvidenceInput


class KnowledgeService:
    def __init__(self, retriever: LocalRagRetriever | None = None, *,
                 guard: EgressGuard | None = None) -> None:
        self.retriever = retriever or LocalRagRetriever()
        self.guard = guard or EgressGuard()

    def graph_stats(self) -> dict:
        return knowledge_store().stats()

    def graph_search(self, **filters) -> dict:
        return knowledge_store().search(**filters)

    def graph_entity(self, entity_id: str, **filters) -> dict | None:
        return knowledge_store().graph(entity_id, **filters)

    def graph_evidence(self, evidence_id: str, version: str | None = None) -> dict | None:
        return knowledge_store().evidence(evidence_id, version)

    def _safe_query(self, query: str, case_id: str | None = None) -> str:
        repository = self.guard.repository
        if repository is not None and case_id:
            record = repository.get_case_patient(case_id) or {}
            for key in ("name", "patient_name", "phone", "outpatient_no"):
                value = str(record.get(key) or "").strip()
                if value:
                    query = query.replace(value, "[身份已隐藏]")
        return sanitize_text(query)[0]

    def _published_index(self):
        index = persistent_retrieval(self.retriever)
        release = index.active() if index else None
        return (index, release[0]) if release and release[1].get("embedding") in BY_VERSION else (None, None)

    def search_graph_rag(
        self, *, query: str = "", entity_ids: list[str] | None = None, top_k: int = 8,
        case_id: str | None = None, compact: bool = False,
    ) -> dict[str, Any]:
        index, version = self._published_index()

        def published(queries, limit, **options):
            return index.published(queries, limit, index_version=version, **options)

        result = GraphRag(self.retriever).search(
            [self._safe_query(query, case_id)], entity_ids=entity_ids or (), top_k=top_k,
            published=published if index else None, timeout=27,
        )
        if compact:
            ids = {item["id"] for item in result["chunks"]}
            return {"graph_version": result["graph_version"], "index_version": result["index_version"],
                    "entities": result["entities"],
                    "paths": [path for path in result["paths"]
                              if all(step["citation_id"] in ids for step in path["steps"])],
                    "chunks": [dict(item, content=item["content"][:600]) for item in result["chunks"]],
                    "retrieval": result["retrieval"]}
        return result

    def search_evidence(self, queries: list[str], top_k: int = 8, *, case_id: str | None = None) -> dict[str, Any]:
        """Raw tool for an existing agent; never nests another model/agent."""
        request = SearchEvidenceInput(queries=queries, top_k=top_k)
        safe_queries = (self._safe_query(item, case_id).strip() for item in request.queries)
        safe_queries = list(dict.fromkeys(filter(None, safe_queries)))
        if not safe_queries or any(len(item) > 1500 for item in safe_queries):
            raise ValueError("检索查询须非空且每条不超过1500字")
        index, version = self._published_index()
        if index:
            _, chunks = index.published(safe_queries, top_k, index_version=version, entity_terms=())
        else:
            chunks = self.retriever.search_many(safe_queries, top_k=top_k, timeout=25)
        chunks = [dict(item, content=item["content"][:600], content_truncated=len(item["content"]) > 600)
                  for item in chunks[:top_k]]
        return {"chunks": chunks, "index_version": version,
                "assessment": "候选证据，须结合本次问题判断适用性；相关性分数不代表证据充分",
                "evidence_assembly": self._pending_assessment(),
                "retrieval": {"backend": "；".join(dict.fromkeys(str(item["retrieval_backend"])
                              for item in chunks)) or "未返回候选证据",
                              "mode": "lightrag_mix" if index else "agent_tool"}}

    def read_evidence(self, evidence_ids: list[str], include_neighbors: bool = True,
                      index_version: str | None = None) -> dict[str, Any]:
        # MCP callers carry their own observation state. Only public corpus IDs
        # are accepted; this API never resolves arbitrary filesystem paths.
        graph_ids = [item for item in evidence_ids if item.startswith("GR1:")]
        document_ids = [item for item in evidence_ids if item not in graph_ids]
        chunks = GraphRag(self.retriever).read(graph_ids, include_neighbors) if graph_ids else []
        if document_ids:
            if index_version:
                index = persistent_retrieval(self.retriever)
                if index:
                    chunks.extend(index.read(document_ids, include_neighbors, index_version=index_version))
            else:
                chunks.extend(self.retriever.read(document_ids, include_neighbors))
        chunks = [dict(item, content=str(item["content"])[:2400],
                       content_truncated=len(str(item["content"])) > 2400) for item in chunks][:15]
        return {"chunks": chunks, "evidence_assembly": self._pending_assessment()}

    @staticmethod
    def _pending_assessment() -> dict[str, Any]:
        # Do not duplicate each snippet under several categories in model context.
        return {"evidence_sufficient": False, "assessment": "待Agent评估",
                "answer_policy": "仅依据实际看到的证据作有限解释；分数不表示充分性"}
