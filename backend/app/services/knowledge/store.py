"""Versioned knowledge tables. Clinical records remain in the case repository."""

from __future__ import annotations

import hashlib
import os
import unicodedata
from collections.abc import Iterable
from functools import lru_cache

from sqlalchemy import (
    JSON, Column, ForeignKeyConstraint, Index, Integer, MetaData, String, Table, Text,
    and_, case, create_engine, delete, func, insert, literal, or_, select, text, union_all,
)
from sqlalchemy.engine import make_url

from backend.app.services.knowledge.linking import index_terms

schema = MetaData()
releases = Table("knowledge_release", schema, Column("version", String(160), primary_key=True),
                 Column("statistics", JSON, nullable=False))
active = Table("knowledge_active", schema, Column("slot", Integer, primary_key=True),
               Column("version", String(160), nullable=False))
nodes = Table(
    "knowledge_node", schema, Column("version", String(160), primary_key=True),
    Column("id", String(160), primary_key=True), Column("kind", String(30), nullable=False),
    Column("name", Text, nullable=False), Column("english", Text, nullable=False),
    Column("aliases", JSON, nullable=False), Column("scope", String(30), nullable=False),
    Column("summary", Text, nullable=False), Column("metadata", JSON, nullable=False),
    Column("search_text", Text, nullable=False),
)
sources = Table(
    "knowledge_evidence", schema, Column("release", String(160), primary_key=True),
    Column("id", String(190), primary_key=True), Column("title", Text, nullable=False),
    Column("url", Text, nullable=False), Column("version", Text, nullable=False),
    Column("locator", Text, nullable=False), Column("summary", Text, nullable=False),
    Column("quote", Text, nullable=False), Column("available", Text, nullable=False),
)
edges = Table(
    "knowledge_edge", schema, Column("version", String(160), primary_key=True),
    Column("id", String(40), primary_key=True), Column("subject", String(160), nullable=False),
    Column("relation", String(40), nullable=False), Column("object", String(160), nullable=False),
    Column("evidence_id", String(190), nullable=False), Column("priority", Integer, nullable=False),
    Column("metadata", JSON, nullable=False),
    ForeignKeyConstraint(["version", "subject"], ["knowledge_node.version", "knowledge_node.id"]),
    ForeignKeyConstraint(["version", "object"], ["knowledge_node.version", "knowledge_node.id"]),
    ForeignKeyConstraint(["version", "evidence_id"], ["knowledge_evidence.release", "knowledge_evidence.id"]),
)
aliases = Table(
    "knowledge_alias", schema, Column("version", String(160), primary_key=True),
    Column("term", String(160), primary_key=True), Column("node_id", String(160), primary_key=True),
    Column("weight", Integer, nullable=False),
    ForeignKeyConstraint(["version", "node_id"], ["knowledge_node.version", "knowledge_node.id"]),
)
Index("knowledge_edge_subject_idx", edges.c.version, edges.c.subject, edges.c.priority)
Index("knowledge_edge_object_idx", edges.c.version, edges.c.object, edges.c.priority)
Index("knowledge_node_scope_idx", nodes.c.version, nodes.c.scope, nodes.c.kind, nodes.c.id)
Index("knowledge_evidence_id_idx", sources.c.id)


def normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _batches(rows: Iterable[dict], size=3000):
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def _edge_id(record):
    key = "\0".join(str(record.get(key, "")) for key in ("subject", "relation", "object", "evidence_id"))
    return "E:" + hashlib.sha256(key.encode()).hexdigest()[:30]


def _node_record(row):
    return {k: v for k, v in row.items() if k not in {"version", "search_text"}}


class KnowledgeStore:
    def __init__(self, dsn: str):
        if not dsn or make_url(dsn).get_backend_name() != "postgresql":
            raise ValueError("请设置 XINFU_KNOWLEDGE_DSN 以连接 PostgreSQL 公共知识库")
        self.engine = create_engine(dsn, pool_pre_ping=True)

    def prepare(self):
        with self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(79438201)"))
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            schema.create_all(conn)
            conn.execute(text("CREATE INDEX IF NOT EXISTS knowledge_node_search_idx "
                              "ON knowledge_node USING gin (search_text gin_trgm_ops)"))

    def publish(self, version, entities, relations, evidence, *, statistics, activate=True):
        self.prepare()
        with self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(79438201)"))
            existing = conn.scalar(select(releases.c.version).where(releases.c.version == version))
            if existing is None:
                for batch in _batches({
                    **item, "version": version, "search_text": normalize(" ".join([
                        item["id"], item["name"], item["english"], *item["aliases"],
                        *item["metadata"].get("external_ids", []),
                    ])),
                } for item in entities.values()):
                    conn.execute(insert(nodes), batch)
                for batch in _batches({**item, "release": version} for item in evidence.values()):
                    conn.execute(insert(sources), batch)
                seen = set()

                def unique_edges():
                    for item in relations:
                        if item["subject"] not in entities or item["object"] not in entities:
                            raise ValueError(f"未解析的图谱关系：{item}")
                        if item["evidence_id"] not in evidence:
                            raise ValueError(f"缺少图谱证据：{item['evidence_id']}")
                        id = _edge_id(item)
                        if id not in seen:
                            seen.add(id)
                            yield {**item, "id": id, "version": version}

                for batch in _batches(unique_edges()):
                    conn.execute(insert(edges), batch)
                count = lambda kind: sum(item["kind"] == kind for item in entities.values())
                readable = {ref for item in relations if item["relation"] != "subclass_of"
                            and evidence[item["evidence_id"]]["available"] == "摘要与原文链接"
                            for ref in (item["subject"], item["object"]) if entities[ref]["kind"] == "disease"}
                readable.update(item["id"] for item in entities.values()
                                if item["kind"] == "disease" and item["metadata"].get("evidence_ids"))
                stats = {
                    **statistics, "diseases": count("disease"), "phenotypes": count("phenotype"),
                    "labels": count("label"), "relationships": len(seen), "evidence": len(evidence),
                    "readable_diseases": len(readable), "skin_diseases": sum(
                        item["kind"] == "disease" and item["scope"] == "rare_skin"
                        and not item["metadata"].get("deprecated") for item in entities.values()),
                }
                conn.execute(insert(releases).values(version=version, statistics=stats))
            has_aliases = conn.scalar(select(aliases.c.term).where(aliases.c.version == version).limit(1))
            if has_aliases is None:
                self._index_aliases(conn, version)
            if activate:
                conn.execute(delete(active).where(active.c.slot == 1))
                conn.execute(insert(active).values(slot=1, version=version))
        return self.stats(version)

    @staticmethod
    def _index_aliases(conn, version):
        entity_rows = conn.execute(select(nodes).where(nodes.c.version == version)).mappings().all()
        active_ids = {row["id"] for row in entity_rows if not row["metadata"].get("deprecated")}
        records = {}
        for term, id, weight in index_terms(entity_rows):
            if id in active_ids:
                records[term, id] = max(weight, records.get((term, id), 0))
        for batch in _batches(
            {"version": version, "term": term, "node_id": id, "weight": weight}
            for (term, id), weight in records.items()
        ):
            conn.execute(insert(aliases), batch)

    def lookup_terms(self, terms, version):
        grouped = {}
        if not terms or not version:
            return grouped
        selection = aliases.join(nodes, and_(aliases.c.version == nodes.c.version, aliases.c.node_id == nodes.c.id))
        # One indexed lookup per batch. The primary key matches the release and term.
        with self.engine.connect() as conn:
            for batch in _batches((term for term in sorted(terms) if 1 < len(term) <= 160), size=1800):
                rows = conn.execute(select(
                    aliases.c.term, aliases.c.weight, nodes.c.id, nodes.c.name,
                    nodes.c.kind, nodes.c.english, nodes.c.scope,
                ).select_from(selection).where(aliases.c.version == version, aliases.c.term.in_(batch))).mappings()
                for row in rows:
                    item = dict(row)
                    grouped.setdefault(item.pop("term"), []).append(item)
        for matches in grouped.values():
            matches.sort(key=lambda item: (-item["weight"], item["kind"] == "label",
                item["scope"] not in {"rare_skin", "skin"}, item["id"]))
        return grouped

    def related_edges(self, entity_ids, *, relations, version, prioritize=(), per_entity=16):
        """Read a bounded incident edge list for each anchor via indexed lookups."""
        selections = []
        for id in entity_ids:
            other = case((edges.c.subject == id, edges.c.object), else_=edges.c.subject)
            statement = select(edges).where(
                edges.c.version == version, or_(edges.c.subject == id, edges.c.object == id),
                edges.c.relation.in_(relations),
            )
            if prioritize:
                statement = statement.order_by(other.in_(prioritize).desc())
            top = statement.order_by(edges.c.priority.desc(), edges.c.id).limit(per_entity).subquery()
            selections.append(select(literal(id).label("anchor"), top))
        if not selections:
            return {}
        statement = selections[0] if len(selections) == 1 else union_all(*selections)
        grouped = {}
        with self.engine.connect() as conn:
            for row in conn.execute(statement).mappings():
                item = dict(row)
                grouped.setdefault(item.pop("anchor"), []).append(item)
        return grouped

    def phenotype_annotations(self, disease_ids, version):
        """Read outgoing phenotype evidence for a bounded list of disease candidates."""
        query = select(edges.c.subject, edges.c.object, edges.c.relation, edges.c.metadata, edges.c.evidence_id).where(
            edges.c.version == version, edges.c.subject.in_(disease_ids),
            edges.c.relation.in_(("has_phenotype", "specified_absence")),
        )
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(query).mappings()]

    def evidence_many(self, ids, version):
        if not ids:
            return {}
        with self.engine.connect() as conn:
            result = conn.execute(select(sources).where(sources.c.release == version, sources.c.id.in_(ids))).mappings()
            return {item["id"]: dict(item) for item in result}

    def edge(self, id, version):
        with self.engine.connect() as conn:
            row = conn.execute(select(edges).where(edges.c.version == version, edges.c.id == id)).mappings().first()
        return dict(row) if row else None

    def stats(self, version=None):
        with self.engine.connect() as conn:
            version = version or conn.scalar(select(active.c.version).where(active.c.slot == 1))
            info = conn.scalar(select(releases.c.statistics).where(releases.c.version == version))
        return {"version": version, **(info or {"scope": "uninitialized"})}

    def search(self, query="", kind="", scope="", offset=0, limit=30):
        version = self.stats()["version"]
        term = normalize(query)
        filters = [nodes.c.version == version]
        if kind:
            filters.append(nodes.c.kind == kind)
        if scope == "rare_skin":
            filters.extend([nodes.c.kind == "disease", nodes.c.scope == "rare_skin"])
        if scope == "skin_related":
            filters.extend([nodes.c.kind == "disease", nodes.c.scope.in_(["rare_skin", "skin_related"])])
        if term:
            filters.extend(nodes.c.search_text.contains(token, autoescape=True) for token in term.split())
        score = case((func.lower(nodes.c.id) == term, 0),
                     (func.lower(nodes.c.name) == term, 1),
                     (func.lower(nodes.c.english) == term, 1),
                     (nodes.c.scope == "rare_skin", 2),
                     (nodes.c.kind == "label", 3), else_=4)
        with self.engine.connect() as conn:
            result = conn.execute(select(nodes).where(*filters).order_by(score, nodes.c.name, nodes.c.id)
                                  .offset(offset).limit(limit + 1)).mappings().all()
        return {"version": version, "items": [_node_record(item) for item in result[:limit]],
                "next_offset": offset + limit if len(result) > limit else None}

    def node(self, id, version=None):
        version = version or self.stats()["version"]
        with self.engine.connect() as conn:
            result = conn.execute(select(nodes).where(nodes.c.version == version, nodes.c.id == id)).mappings().first()
            if result is None:
                # Deprecated alternative HPO IDs are retained in aliases.
                candidates = conn.execute(select(nodes).where(nodes.c.version == version,
                    nodes.c.search_text.contains(normalize(id), autoescape=True))).mappings()
                result = next((item for item in candidates if id in item["metadata"].get("alt_ids", [])), None)
        return _node_record(result) if result else None

    def find_ids(self, ids, version, *, include_metadata=False):
        results = {}
        ids = list(dict.fromkeys(ids))
        fields = [nodes.c.id, nodes.c.name, nodes.c.scope, nodes.c.kind, nodes.c.english]
        if include_metadata:
            fields.append(nodes.c.metadata)
        with self.engine.connect() as conn:
            for start in range(0, len(ids), 2000):
                records = conn.execute(select(*fields).where(
                    nodes.c.version == version, nodes.c.id.in_(ids[start:start + 2000]))).mappings()
                results.update((item["id"], dict(item)) for item in records)
        return results

    def graph(self, id, *, kind="", relation="", offset=0, limit=20, version=None):
        version = version or self.stats()["version"]
        center = self.node(id, version)
        if not center:
            return None
        id = center["id"]
        other_id = case((edges.c.subject == id, edges.c.object), else_=edges.c.subject)
        other = nodes.alias("neighbor")
        joined = edges.join(other, and_(edges.c.version == other.c.version, other_id == other.c.id))
        filters = [edges.c.version == version, or_(edges.c.subject == id, edges.c.object == id)]
        if kind:
            filters.append(other.c.kind == kind)
        if relation:
            filters.append(edges.c.relation == relation)
        with self.engine.connect() as conn:
            total = conn.scalar(select(func.count()).select_from(joined).where(*filters))
            records = conn.execute(select(edges, other).select_from(joined).where(*filters)
                                   .order_by(edges.c.priority.desc(), edges.c.id).offset(offset).limit(limit)).all()
        edge_names = list(edges.c.keys())
        result_nodes = {id: center}
        result_edges = []
        for record in records:
            row = dict(zip(edge_names, record[:len(edge_names)]))
            neighbor = _node_record(dict(zip(other.c.keys(), record[len(edge_names):])))
            result_nodes[neighbor["id"]] = neighbor
            result_edges.append({k: v for k, v in row.items() if k != "version"})
        return {"version": version, "center": center, "nodes": list(result_nodes.values()), "edges": result_edges,
                "total": total, "next_offset": offset + limit if offset + limit < total else None}

    def evidence(self, id, version=None):
        selected = version or self.stats()["version"]
        with self.engine.connect() as conn:
            statement = select(sources).where(sources.c.id == id)
            statement = (statement.where(sources.c.release == selected) if version else
                         statement.order_by((sources.c.release == selected).desc(), sources.c.release.desc()))
            item = conn.execute(statement.limit(1)).mappings().first()
        return dict(item) if item else None


@lru_cache(maxsize=4)
def _store(dsn):
    return KnowledgeStore(dsn)


def knowledge_store():
    return _store(os.getenv("XINFU_KNOWLEDGE_DSN", ""))
