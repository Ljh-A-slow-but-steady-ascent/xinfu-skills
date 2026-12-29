"""Read the versioned sources and passages linked to a graph entity."""
from __future__ import annotations

from backend.app.services.knowledge.agentic_evidence import ORIGINALS
from backend.app.services.knowledge.graph_rag import RELATIONS
from backend.app.services.knowledge.retrieval import persistent_retrieval


def _terms(entity):
    return list(dict.fromkeys(
        value.strip() for value in (entity["name"], entity["english"])
        if len(value.strip()) >= 2
    ))


def _related_passages(index, terms, ids, index_version):
    if not terms:
        return []
    _, matches = index.published(terms, 24, timeout=15, index_version=index_version,
                                 entity_terms=terms)
    result = {}
    for item in matches:
        if item["document_id"] in ids or item["source_kind"] not in ORIGINALS | {"guideline_summary"}:
            continue
        result.setdefault(item["document_id"], item)
        if len(result) == 6:
            break
    return list(result.values())


def read_entity_knowledge(store, retriever, entity_id, version=None, *, related=False):
    version = version or store.stats()["version"]
    entity = store.node(entity_id, version) if version else None
    if entity is None:
        return None
    id = entity["id"]
    direct_ids = list(entity["metadata"].get("evidence_ids", []))
    prefix = {"HP": "HPO", "ORPHA": "ORDO"}.get(id.split(":", 1)[0])
    if prefix:
        direct_ids.append(f"{prefix}:{id}")
    direct_ids = list(dict.fromkeys(direct_ids))
    edges = store.related_edges([id], relations=tuple(RELATIONS), version=version, per_entity=16).get(id, [])
    selected_edges = {}
    # A single provenance item often backs several of the same node's edges.
    for edge in edges:
        selected_edges.setdefault(edge["evidence_id"], edge)
    selected_edges = list(selected_edges.values())[:6]
    records = store.evidence_many([*direct_ids, *(edge["evidence_id"] for edge in selected_edges)], version)
    labels = store.find_ids([endpoint for edge in selected_edges for endpoint in (edge["subject"], edge["object"])], version)
    links = [{
        "edge_id": edge["id"], "relation": RELATIONS[edge["relation"]][0],
        "subject": labels[edge["subject"]]["name"], "object": labels[edge["object"]]["name"],
        "source": records[edge["evidence_id"]],
    } for edge in selected_edges if edge["evidence_id"] in records and
        edge["subject"] in labels and edge["object"] in labels]

    index = persistent_retrieval(retriever)
    release = index.active() if index else None
    index_version = release[0] if release else None
    terms = _terms(entity)
    if release:
        chunks = index.read(["KG:" + link["source"]["id"] for link in links], False, index_version=index_version)
        indexed = {chunk["id"].removeprefix("KG:"): chunk["id"] for chunk in chunks}
        for link in links:
            link["chunk_id"] = indexed.get(link["source"]["id"])
    passages = index.entity_passages(index_version, id, terms, direct_ids) if release else []
    related_passages = _related_passages(index, terms, {p["document_id"] for p in passages}, index_version) if related and release else []
    return {
        "entity": entity, "graph_version": version, "index_version": index_version,
        "sources": [records[source_id] for source_id in direct_ids if source_id in records],
        "relations": links, "passages": passages, "related_passages": related_passages,
    }
