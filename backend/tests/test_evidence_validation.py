from backend.app.services import knowledge_service
from backend.app.services.knowledge.light_embeddings import BGE_M3


def test_published_tool_passes_native_terms_and_reads_the_requested_version(monkeypatch):
    active, archived = "a" * 24, "b" * 24

    class Index:
        def active(self):
            return active, {"embedding": BGE_M3.version}

        def published(self, queries, limit, *, index_version, entity_terms):
            assert (queries, limit, index_version, entity_terms) == (["melanoma"], 2, active, ())
            return active, [{"id": "D1", "content": "x" * 900, "retrieval_backend": "LightRAG mix"}]

        def read(self, ids, include_neighbors, *, index_version):
            assert ids == ["D1"] and not include_neighbors and index_version == archived
            return [{"id": "D1", "content": "archived passage", "index_version": archived}]

    monkeypatch.setattr(knowledge_service, "persistent_retrieval", lambda _: Index())
    service = knowledge_service.KnowledgeService()
    result = service.search_evidence(["melanoma", " melanoma "], 2)
    assert result["index_version"] == active and result["retrieval"]["mode"] == "lightrag_mix"
    assert result["chunks"][0]["content_truncated"] and len(result["chunks"][0]["content"]) == 600
    result = service.read_evidence(["D1"], include_neighbors=False, index_version=archived)
    assert result["chunks"][0]["content"] == "archived passage"
