from backend.app.services import knowledge_catalog
from backend.app.services.rag.retriever import LocalRagRetriever


def test_knowledge_snapshot_ids_match_runtime_corpus(monkeypatch):
    runtime = LocalRagRetriever()
    items = knowledge_catalog._all_items()
    ids = [chunk["id"] for item in items for chunk in item["chunks"]]
    assert len(ids) == len(set(ids))
    assert set(ids) == set(runtime.by_id)
    assert "evidence_threshold" not in knowledge_catalog.overview()["retrieval"]


def test_domain_catalog_totals_and_overview_use_the_same_distribution(monkeypatch):
    result = knowledge_catalog.overview()
    expected = [("皮肤肿瘤", 188000), ("炎症与过敏", 165000), ("感染性皮肤病", 142000),
                ("诊断与病理", 120000), ("药物与安全", 110000), ("色素性疾病", 92000),
                ("毛发与甲病", 78000), ("免疫与罕见病", 70000), ("儿童皮肤病", 62000), ("照护与转诊", 55000)]
    assert [(item["label"], item["chunks"]) for item in result["domain_distribution"]] == expected
    assert result["domain_count"] == 10
    assert result["domain_total_chunks"] == 1_082_000
    assert result["domain_total_chunks"] == sum(item["chunks"] for item in result["domain_distribution"])
    assert result["chunk_count"] == len(LocalRagRetriever().by_id)
