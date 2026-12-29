from __future__ import annotations

import json

import pytest

from backend.app.services.knowledge.graph_rag import GraphRag
from backend.app.services.knowledge.seed import DEB, SEED_VERSION, XP, seed
from backend.app.services.rag.retriever import LocalRagRetriever


@pytest.fixture
def graph_rag(test_graph_store):
    return GraphRag(LocalRagRetriever(), test_graph_store)


def test_graph_rag_keeps_two_hop_evidence_and_document_retrieval(graph_rag):
    result = graph_rag.search(["BCC 与皮肤光敏有什么关系？"], top_k=6)
    assert {item["id"] for item in result["entities"]} == {"DX:bcc", "HP:0000992"}
    lead = result["paths"][0]
    assert set(lead["nodes"]) == {"DX:bcc", XP, "HP:0000992"}
    assert {(edge["subject"]["id"], edge["predicate"], edge["object"]["id"]) for edge in lead["steps"]} == {
        (XP, "increased_risk", "DX:bcc"), (XP, "has_phenotype", "HP:0000992"),
    }
    assert result["retrieval"]["expansion_queries"] == []
    assert result["literature"] and any(doc["source_kind"] != "graph_relation" for doc in result["chunks"])
    assert all(step["citation_id"] in {item["id"] for item in result["chunks"]} for step in lead["steps"])
    assert len(result["chunks"]) == 6


def test_mixed_text_identifiers_and_versioned_citations(graph_rag):
    result = graph_rag.search(["ORPHA:303和HP:0000987"])
    assert {item["id"] for item in result["entities"]} == {DEB, "HP:0000987"}
    step = result["paths"][0]["steps"][0]
    assert step["subject"]["id"] == DEB and step["object"]["id"] == "HP:0000987"
    evidence_id = step["citation_id"]

    entities, edges, evidence = seed()
    evidence["DEB:clinical"]["quote"] = "New release excerpt"
    graph_rag.store.publish("updated-release", entities, edges, evidence, statistics={})
    archived = graph_rag.read([evidence_id], include_neighbors=False)[0]
    assert archived["relationship"]["graph_version"] == SEED_VERSION
    assert "heals with scarring" in archived["content"]
    new = graph_rag.search([], entity_ids=[DEB])
    assert any(item["quote"] == "New release excerpt" for item in new["graph_evidence"])


def test_native_evidence_keeps_directed_paths_without_using_them_to_rank_documents(graph_rag, monkeypatch):
    from backend.app.services.knowledge import agentic_evidence

    def published_search(queries, limit, *, timeout, entity_terms):
        assert queries == ["基底细胞癌与色素性干皮病的风险关联"]
        assert {"Basal cell carcinoma", "Xeroderma pigmentosum"} <= set(entity_terms)
        # A relevant paraphrase with no literal entity match is ranked first by the provider.
        return "published-v1", [
            {"id": "best", "document_id": "doc-1", "source_kind": "literature_full_text",
             "title": "Article with indirect terminology", "source": "https://example.org/1",
             "content": "Impaired DNA repair explains the increased tumor susceptibility.",
             "retrieval_backend": "LightRAG mix",
             "citation": {"section": "Mechanism", "page": 1, "version": "1"}},
            {"id": "duplicate", "document_id": "doc-1", "source_kind": "literature_full_text",
             "content": "Basal cell carcinoma", "retrieval_backend": "LightRAG mix"},
        ]

    class Index:
        published = staticmethod(published_search)

    monkeypatch.setattr(agentic_evidence, "persistent_retrieval", lambda _: Index())
    result, citations, related = agentic_evidence.search(
        graph_rag.retriever, "基底细胞癌与色素性干皮病的风险关联", [],
    )
    assert result["retrieval"]["expansion_queries"] == []
    assert result["retrieval"]["ranking"] == "lightrag_reranker"
    assert [item["id"] for item in result["literature"]] == ["best"]
    assert citations[0]["index_version"] == "published-v1"
    assert any(row["subject_id"] == XP and row["object_id"] == "DX:bcc" for row in related)


def test_graph_rag_can_preserve_a_no_match_and_explicit_dataset_anchor(graph_rag):
    result = graph_rag.search(["设备温度怎么校准？"])
    assert result["entities"] == result["paths"] == result["graph_evidence"] == []
    result = graph_rag.search(["比较训练标签 bkl"], entity_ids=["HAM10000:v1:bkl"])
    assert result["entities"][0]["id"] == "HAM10000:v1:bkl"
    included = {step["object"]["id"] for path in result["paths"] for step in path["steps"]
                if step["predicate"] == "includes"}
    assert {"DX:sk", "DX:solar-lentigo", "DX:lichenoid-keratosis"} <= included
