from backend.app.services.knowledge.entity_knowledge import read_entity_knowledge
from backend.app.services.knowledge.seed import DEB, SEED_VERSION, XP
from backend.app.services.rag.retriever import LocalRagRetriever


def test_node_details_keep_the_entity_and_directed_relation_sources_separate(test_graph_store):
    store = test_graph_store
    retriever = LocalRagRetriever()
    detail = read_entity_knowledge(store, retriever, "DX:bcc", SEED_VERSION)
    assert detail["entity"]["id"] == "DX:bcc"
    assert {item["id"] for item in detail["sources"]} == {"DX:bcc"}
    risks = [item for item in detail["relations"] if item["source"]["id"] == "XP:risk"]
    assert len(risks) == 1
    assert risks[0]["subject"] == store.node(XP, SEED_VERSION)["name"]
    assert risks[0]["object"] == detail["entity"]["name"]


def test_phenotype_keeps_its_description_and_relationship_source(test_graph_store):
    store = test_graph_store
    retriever = LocalRagRetriever()
    detail = read_entity_knowledge(store, retriever, "HP:0000987", SEED_VERSION)
    assert detail["entity"]["id"] == "HP:0000987"
    assert any(edge["source"]["id"] == "DEB:clinical" and
               edge["subject"] == store.node(DEB, SEED_VERSION)["name"] for edge in detail["relations"])
    assert read_entity_knowledge(store, retriever, "ORPHA:0", SEED_VERSION) is None
