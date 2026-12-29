"""Retrieve source-backed graph paths and use them to expand document retrieval."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from backend.app.services.knowledge.linking import link_entities
from backend.app.services.knowledge.store import knowledge_store
from backend.app.services.rag.retriever import _canonical_source

logger = logging.getLogger(__name__)

RELATIONS = {
    "increased_risk": ("发生风险升高", "风险依据", 35),
    "differential": ("需鉴别", "鉴别依据", 21),
    "has_phenotype": ("可见表型", "表型依据", 30),
    "specified_absence": ("注释为缺如", "冲突证据", 18),
    "subclass_of": ("属于", "分类关系", 19),
    "maps_to": ("对应病种", "数据集标注", 14),
    "includes": ("训练类别包含", "数据集标注", 14),
}
CLINICAL = ("increased_risk", "differential", "has_phenotype", "specified_absence")
CITATION = re.compile(r"GR1:([a-zA-Z0-9._-]{1,160}):([0-9a-f]{30})")
INTENTS = {
    "increased_risk": ("风险", "癌变", "risk", "predispos"),
    "differential": ("鉴别", "区别", "differential"),
    "has_phenotype": ("表型", "症状", "表现", "留疤", "瘢痕", "phenotype", "symptom", "manifestation", "scarring"),
    "specified_absence": ("缺如", "缺失", "absence", "excluded"),
    "subclass_of": ("亚型", "分型", "分类", "subtype", "taxonomy"),
    "includes": ("标签", "训练", "bowen", "dataset", "label"),
}


class GraphRagQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(default="", max_length=500)
    entity_ids: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(default_factory=list, max_length=6)
    top_k: int = Field(default=8, ge=2, le=12)

    @model_validator(mode="after")
    def needs_query_or_entity(self):
        if not self.query and not self.entity_ids:
            raise ValueError("输入检索问题或选择一个图谱条目")
        return self


@dataclass(frozen=True)
class Path:
    nodes: tuple[str, ...]
    edges: tuple[dict, ...]
    score: float

    @property
    def key(self):
        # The same path can be discovered from either end. Keep each edge's direction.
        return tuple(sorted((edge["subject"], edge["relation"], edge["object"]) for edge in self.edges))


def _opposite(edge, id):
    return edge["object"] if edge["subject"] == id else edge["subject"]


def _summary(row):
    return {"id": row["id"], "display_name": row["name"], "english": row["english"], "kind": row["kind"]}


def _date(version):
    found = re.search(r"(?:19|20)\d{2}", version)
    return found[0] if found else ""


def _source_chunk(edge, source, entities, version):
    subject, target = _summary(entities[edge["subject"]]), _summary(entities[edge["object"]])
    relation, category, _ = RELATIONS[edge["relation"]]
    evidence_id = f"GR1:{version}:{edge['id'].removeprefix('E:')}"
    record = edge["metadata"]
    # Excerpts remain verbatim. Field notes expose provenance without inventing a quote.
    quote = source["quote"]
    content = quote or source["summary"] or source["locator"]
    return {
        "id": evidence_id, "document_id": "graph:" + source["id"], "title": source["title"],
        "source": source["url"], "canonical_source": _canonical_source(source["url"], source["id"]),
        "content": content, "summary": source["summary"], "quote": quote,
        "authoritative": bool(source["url"] and content),
        "source_kind": "graph_relation", "available": source["available"],
        "content_kind": "source_excerpt" if quote else "source_summary" if source["summary"] else "structured_record",
        "source_scope": "知识图谱", "stored_in_database": True,
        "evidence_type": category, "evidence_types": [category],
        "retrieval_backend": "GraphRAG 图谱路径",
        "citation": {"document": source["title"], "organization": source["title"].split(" · ")[0],
                     "section": source["locator"], "page": source["locator"], "version": source["version"],
                     "year": _date(source["version"])},
        "relationship": {"id": edge["id"], "subject": subject, "predicate": edge["relation"],
                         "label": relation, "object": target,
                         "frequency": record.get("frequency", ""), "evidence_code": record.get("evidence", ""),
                         "source_record": source["id"], "graph_version": version,
                         "provenance": record.get("provenance", "")},
        "workbench_url": "/#knowledge?" + urlencode({"evidence": source["id"], "version": version}),
    }


def _combine(graph_chunks, literature, limit):
    # Keep the core of a two-edge explanation together when the response budget allows it.
    graph_limit = max(1, (limit + 1) // 2)
    combined = [*graph_chunks[:graph_limit], *literature[:max(0, limit - graph_limit)]]
    seen = {chunk["id"] for chunk in combined}
    combined.extend(chunk for chunk in [*literature, *graph_chunks] if chunk["id"] not in seen)
    return combined[:limit]


class GraphRag:
    def __init__(self, retriever, store=None):
        self.retriever = retriever
        self.store = store if store is not None else knowledge_store()

    def _paths(self, linked, version, question):
        anchors = [item["id"] for item in linked]
        anchor_set = set(anchors)
        categories = {name for name, terms in INTENTS.items() if any(term in question for term in terms)}
        relations = list(CLINICAL)
        label_search = bool("includes" in categories or any(item["kind"] == "label" for item in linked))
        if label_search:
            relations.extend(("maps_to", "includes"))
        if "subclass_of" in categories:
            relations.append("subclass_of")

        first = self.store.related_edges(anchors, relations=relations, version=version, prioritize=anchors)
        direct = []
        for index, anchor in enumerate(anchors):
            for edge in first.get(anchor, []):
                other = _opposite(edge, anchor)
                if other == anchor:
                    continue
                score = RELATIONS[edge["relation"]][2] + edge["priority"] * .25
                score += 15 if edge["relation"] in categories else 0
                score += 90 if other in anchor_set else 0
                score -= index * .8
                direct.append(Path((anchor, other), (edge,), score))

        direct.sort(key=lambda path: (-path.score, path.edges[0]["id"]))
        # Expand the strongest clinically relevant bridge nodes. A shared
        # phenotype may connect two named diseases, but doesn't add a new candidate.
        middle = list(dict.fromkeys(path.nodes[-1] for path in direct if path.nodes[-1] not in anchor_set))[:12]
        second = self.store.related_edges(middle, relations=relations, version=version,
                                          prioritize=anchors, per_entity=12)
        direct_pairs = {frozenset(path.nodes) for path in direct if path.nodes[-1] in anchor_set}
        indirect = []
        for path in direct:
            start, mid = path.nodes
            for edge in second.get(mid, []):
                target = _opposite(edge, mid)
                if target in path.nodes or frozenset((start, target)) in direct_pairs:
                    continue
                first_type = path.edges[0]["relation"]
                second_type = edge["relation"]
                if target not in anchor_set:
                    # A known risk association may lead to that disease's features.
                    # Taxonomy and shared findings don't imply another clinical association.
                    risk_to_feature = (first_type == "increased_risk" and second_type in {"has_phenotype", "specified_absence"}
                                       and path.edges[0]["subject"] == mid == edge["subject"])
                    label_to_relation = first_type in {"maps_to", "includes"} and second_type in CLINICAL
                    if not risk_to_feature and not label_to_relation:
                        continue
                score = (path.score + RELATIONS[second_type][2] + edge["priority"] * .25) / 2 - 8
                score += 100 if target in anchor_set else 0
                score += 10 if second_type in categories else 0
                indirect.append(Path((*path.nodes, target), (*path.edges, edge), score))

        best = {}
        for path in sorted([*direct, *indirect], key=lambda item: (-item.score, item.key)):
            best.setdefault(path.key, path)
        ranked = list(best.values())
        # Prefer independent paths over repeatedly expanding one relation once
        # there is enough support to show the lead and its first extension.
        counts = {}
        selected = []
        for path in ranked:
            signature = (path.nodes[0], path.edges[0]["subject"], path.edges[0]["relation"], path.edges[0]["object"])
            if counts.get(signature, 0) >= 3:
                continue
            selected.append(path)
            counts[signature] = counts.get(signature, 0) + 1
            if len(selected) >= 7:
                break
        return selected

    def search(self, queries, *, entity_ids=(), top_k=8, timeout=None, published=None):
        start = time.monotonic()
        queries = list(dict.fromkeys(query.strip()[:500] for query in queries if query.strip()))[:3]
        entity_ids = list(dict.fromkeys(entity_ids))[:6]
        version, linked, paths, entities, graph_chunks, path_rows = None, [], [], {}, {}, []
        try:
            version = self.store.stats()["version"]
            if version:
                linked = link_entities(self.store, queries, entity_ids, version)
                paths = self._paths(linked, version, " ".join(queries).casefold())
                entities = self.store.find_ids([id for path in paths for id in path.nodes], version)
                sources = self.store.evidence_many(
                    list({edge["evidence_id"] for path in paths for edge in path.edges}), version,
                )
                for path in paths:
                    if any(edge["evidence_id"] not in sources for edge in path.edges):
                        continue
                    steps = []
                    for edge in path.edges:
                        if edge["id"] not in graph_chunks:
                            item = _source_chunk(edge, sources[edge["evidence_id"]], entities, version)
                            graph_chunks[edge["id"]] = item
                        chunk = graph_chunks[edge["id"]]
                        steps.append({"citation_id": chunk["id"], **chunk["relationship"]})
                    path_rows.append({"nodes": list(path.nodes), "steps": steps})
        except SQLAlchemyError:
            # Document retrieval stays available during a knowledge DB outage.
            logger.warning("GraphRAG graph retrieval unavailable")
            version, linked, paths, entities, graph_chunks, path_rows = None, [], [], {}, {}, []

        remaining = None if timeout is None else max(0., timeout - (time.monotonic() - start))
        index_version = None
        if published:
            entity_terms = list(dict.fromkeys(item["english"] or item["name"] for item in linked))
            # Explicitly selected entities supply context for questions such as "如何确诊？".
            provided = [item["english"] or item["name"] for item in linked if item["origin"] == "provided"]
            lookup = list(dict.fromkeys([*queries, *provided])) or entity_terms or entity_ids
            index_version, literature = published(
                lookup, max(16, top_k * 2), timeout=remaining, entity_terms=entity_terms,
            )
        else:
            lookup = queries or [item["english"] or item["name"] for item in linked]
            literature = self.retriever.search_many(lookup, top_k=top_k, timeout=remaining) if lookup else []
        chunks = list(graph_chunks.values())
        if chunks and not published:
            # The existing offline corpus includes curated graph sources. Pin a
            # readable passage for the lead path when its document is indexed.
            lead = path_rows[0]["steps"]
            ids = ["KG:" + step["source_record"] for step in lead]
            linked_passages = self.retriever.read(ids, include_neighbors=False)
            ranked = {}
            for item in [*linked_passages, *literature]:
                ranked.setdefault(item["canonical_source"], item)
            literature = list(ranked.values())[:top_k]
        return {
            "graph_version": version, "index_version": index_version,
            "entities": [{**_summary(item), "match": item["match"], "origin": item["origin"]} for item in linked],
            "paths": path_rows, "graph_evidence": chunks,
            "literature": literature, "chunks": _combine(chunks, literature, top_k),
            "retrieval": {"mode": "lightrag_mix" if published else "graph_rag", "expansion_queries": [],
                          "backend": " + ".join(dict.fromkeys(item["retrieval_backend"] for item in [*chunks, *literature]))},
        }

    def read(self, evidence_ids, include_neighbors=True):
        by_id = {}
        document_ids = []
        for id in dict.fromkeys(evidence_ids):
            match = CITATION.fullmatch(id)
            if match is None:
                document_ids.append(id)
                continue
            version, edge_id = match.groups()
            try:
                edge = self.store.edge("E:" + edge_id, version)
                if not edge or edge["relation"] not in RELATIONS:
                    continue
                source = self.store.evidence(edge["evidence_id"], version)
                entities = self.store.find_ids([edge["subject"], edge["object"]], version)
            except SQLAlchemyError:
                logger.warning("GraphRAG evidence unavailable")
                continue
            if source and len(entities) == len({edge["subject"], edge["object"]}):
                by_id[id] = _source_chunk(edge, source, entities, version) | {"is_neighbor": False, "requested_evidence_id": id}
        if document_ids:
            by_id.update((item["id"], item) for item in self.retriever.read(document_ids, include_neighbors=include_neighbors))
        ordered = [by_id[id] for id in dict.fromkeys(evidence_ids) if id in by_id]
        return [*ordered, *(item for id, item in by_id.items() if id not in evidence_ids)]
