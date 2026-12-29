"""Bounded relationship view over source records from a single published release."""
import json
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from sqlalchemy import text


DOI = re.compile(r"^https?://(?:dx\.)?doi.org/([^#?]+)", re.I)
LABELS = {
    "shared_relation": "同一图谱关系的来源",
    "shared_entity": "关联同一图谱实体",
    "same_publication": "同一出版物",
    "same_page": "同页材料",
    "same_section": "同一章节",
}


@lru_cache(maxsize=4)
def _light_sources(directory: Path):
    chunk_path = directory / "kv_store_text_chunks.json"
    if not chunk_path.is_file():
        return {}, {}
    chunks = json.loads(chunk_path.read_text(encoding="utf-8"))
    members, reverse = defaultdict(set), defaultdict(set)
    for store, kind in (("entity_chunks", "shared_entity"), ("relation_chunks", "shared_relation")):
        path = directory / f"kv_store_{store}.json"
        if not path.is_file():
            continue
        for association, group in json.loads(path.read_text(encoding="utf-8")).items():
            if kind == "shared_relation":
                association = association.replace("<SEP>", " ↔ ")
            else:
                # Structural SDK nodes use document and block keys rather than medical entity IDs.
                if association.startswith(("PUB:", "EPMC:", "NLM:", "KG:")):
                    continue
            key = (kind, association)
            for chunk_id in group.get("chunk_ids", []):
                source_id = chunks.get(chunk_id, {}).get("file_path")
                if source_id:
                    members[key].add(source_id)
                    reverse[source_id].add(key)
    return members, reverse


def _groups(item, reverse):
    keys = set(reverse.get(item["id"], ()))
    keys.update(("shared_entity", code) for code in item.get("entity_ids") or ())
    document = item["document_id"]
    if item.get("pdf_page"):
        keys.add(("same_page", f"{document}#{item['pdf_page']}"))
    elif section := item.get("parent_block") or item.get("section"):
        keys.add(("same_section", f"{document}#{section}"))
    doi = item.get("doi") or (DOI.match(item.get("source", "")) or ("", ""))[1]
    if doi:
        keys.add(("same_publication", doi.lower()))
    return keys


def chunk_graph(index, version, chunk_id, limit=9):
    from backend.app.services.knowledge.light_index import snapshot_directory

    directory = snapshot_directory(version) / version if re.fullmatch(r"[a-zA-Z0-9._-]+", version) else None
    members, reverse = _light_sources(directory) if directory and directory.is_dir() else ({}, {})
    with index.store.engine.connect() as conn:
        center = conn.scalar(text("SELECT payload FROM knowledge_chunk WHERE version=:v AND id=:id"),
                             {"v": version, "id": chunk_id})
        if center is None:
            return {"nodes": [], "edges": []}
        groups = _groups(center, reverse)
        source_ids = {id for key in groups for id in members.get(key, ())}
        entities = [value for kind, value in groups if kind == "shared_entity"]
        dois = [value for kind, value in groups if kind == "same_publication"]
        candidates = conn.scalars(text("""
            SELECT payload FROM knowledge_chunk WHERE version=:v AND id<>:id AND
              (document_id=:doc OR id=ANY(:ids) OR
                jsonb_exists_any(payload->'entity_ids', CAST(:entities AS text[])) OR
                lower(payload->>'doi')=ANY(:dois) OR
                lower(substring(payload->>'source' FROM :doi_pattern))=ANY(:dois))
            ORDER BY document_id,chunk_index,id
        """), {"v": version, "id": chunk_id, "doc": center["document_id"], "ids": list(source_ids),
               "entities": entities, "dois": dois, "doi_pattern": DOI.pattern}).all()

    def shared(a, b):
        return {(kind, value) for kind, value in a[1] & b[1]
                if kind != "same_publication" or a[0]["document_id"] != b[0]["document_id"]}

    root = (center, groups)
    peers = [(item, _groups(item, reverse)) for item in candidates]
    peers = [pair for pair in peers if shared(root, pair)]
    peers.sort(key=lambda pair: (
        pair[0]["document_id"] == center["document_id"],
        not any(kind in {"same_page", "same_section"} for kind, _ in shared(root, pair)),
        pair[0].get("modality", "text") == "text",
        abs(pair[0]["chunk_index"] - center["chunk_index"]),
    ))
    visible = [root]
    counts = Counter()
    for pair in peers:
        item = pair[0]
        document = item["document_id"]
        if counts[document] < (4 if document == center["document_id"] else 2):
            visible.append(pair)
            counts[document] += 1
        if len(visible) > limit:
            break
    nodes = [{key: item.get(key) for key in
              ("id", "document_id", "title", "section", "page", "chunk_index", "modality", "organization")}
             for item, _ in visible]
    edges = []
    for i, left in enumerate(visible):
        for right in visible[i + 1:]:
            matched = shared(left, right)
            if matched:
                edges.append({"source": left[0]["id"], "target": right[0]["id"],
                              "relations": [{"kind": kind, "label": LABELS[kind],
                                             "via": value.split("#", 1)[-1] if kind.startswith("same_") else value}
                                            for kind, value in sorted(matched)]})
    return {"nodes": nodes, "edges": edges}
