"""Dermatology disease identifiers and exact cross-references from a pinned Mondo release."""
from __future__ import annotations

import csv
import re

from backend.app.services.knowledge.dermatology import TOPICS
from backend.app.services.knowledge.importer import _obo_terms, _quoted
from backend.app.services.knowledge.seed import evidence, node

VERSION = "v2026-11-03"
RELEASE_SUFFIX = "-skin-mondo-2026-11-03-r1"
SOURCE = f"https://github.com/monarch-initiative/mondo/tree/{VERSION}"
RAW = f"https://raw.githubusercontent.com/monarch-initiative/mondo/{VERSION}/src/ontology/"
ASSETS = {
    "mondo-edit.obo": (RAW + "mondo-edit.obo", "c912aba5d2d5392f8b4bc9cf23a922f5928c7df922ba6dcbddedfbb238975b17"),
    "mondo.sssom.tsv": (RAW + "mappings/mondo.sssom.tsv", "0a9e732f7f8c8f9c6a67c2493370b794fedf073b2056c000dd1ec1ce44cf25f0"),
}
# Existing stable nodes that denote the same disease remain the local targets.
ANCHORS = {
    "atopic-dermatitis": ("MONDO:0004980", ""),
    "psoriasis": ("MONDO:0005083", ""),
    "acne": ("MONDO:0011438", ""),
    "rosacea": ("MONDO:0006604", ""),
    "hidradenitis": ("MONDO:0006559", ""),
    "lichen-sclerosus": ("MONDO:0007899", "DX:lichen-sclerosus"),
    "alopecia-areata": ("MONDO:0005340", ""),
    "vitiligo": ("MONDO:0008661", ""),
    "bcc": ("MONDO:0020804", "DX:bcc"),
    "cscc": ("MONDO:0002529", "DX:scc"),
    "melanoma": ("MONDO:0005012", ""),
    "actinic-keratosis": ("MONDO:0005173", "DX:ak"),
    "deb": ("MONDO:0006543", "ORPHA:303"),
    "xp": ("MONDO:0019600", "ORPHA:910"),
    "bullous-pemphigoid": ("MONDO:0019082", "DX:bullous-pemphigoid"),
    "pemphigus-vulgaris": ("MONDO:0008219", "DX:pemphigus-vulgaris"),
}
PREFIXES = {"DOID": "DOID", "mesh": "MESH", "Orphanet": "ORPHA", "NCIT": "NCIT"}


def _matches(path, ids):
    with path.open(encoding="utf-8", newline="") as handle:
        rows = csv.DictReader((line for line in handle if not line.startswith("#")), delimiter="\t")
        matches = {id: [] for id in ids}
        for row in rows:
            if row["subject_id"] not in ids or row["predicate_id"] != "skos:exactMatch":
                continue
            namespace, sep, record = row["object_id"].partition(":")
            if sep and namespace in PREFIXES and re.fullmatch(r"[A-Za-z0-9-]+", record):
                matches[row["subject_id"]].append(f"{PREFIXES[namespace]}:{record}")
        return matches


def enrich(directory, entities, sources):
    ids = {id for id, _ in ANCHORS.values()}
    terms = {fields["id"][0]: fields for fields in _obo_terms(directory / "mondo-edit.obo")
             if fields["id"][0] in ids and not fields.get("is_obsolete")}
    if terms.keys() != ids:
        raise ValueError("Mondo pinned release missing one or more dermatology concepts")
    matches = _matches(directory / "mondo.sssom.tsv", ids)
    added = total = 0
    for topic, (id, existing) in ANCHORS.items():
        title, phrases = TOPICS[topic]
        fields = terms[id]
        english = fields["name"][0]
        aliases = list(_quoted(value for value in fields.get("synonym", []) if '" EXACT' in value))
        source_id = "MONDO-TERM:" + id
        info = {"source": "Mondo", "version": VERSION, "uri": f"https://purl.obolibrary.org/obo/{id.replace(':', '_')}",
                "license": "CC-BY-4.0"}
        refs = sorted(set(matches[id]))
        if existing and existing not in entities:
            raise ValueError(f"Expected dermatology node missing: {existing}")
        value = entities.get(existing)
        if value is None:
            value = node(id, "disease", title, english, scope="skin_related",
                         summary=f"{title} · {english} · {id}")
            entities[id] = value
            added += 1
        metadata = value["metadata"]
        metadata.update({"skin_topic": topic, "mondo_id": id, "normalization_source": info,
                         "exact_xrefs": sorted(set([id, *refs])),
                         "evidence_ids": list(dict.fromkeys([*metadata.get("evidence_ids", []), source_id]))})
        value["aliases"] = list(dict.fromkeys([*value["aliases"], title, english, *phrases, *aliases, id, *refs]))
        sources[source_id] = evidence(source_id, "Mondo 疾病本体 · " + english, info["uri"], VERSION, id,
                                      f"{title} · {english} · {id}", available="本体原始条目")
        total += len(refs)
    return {"version": VERSION, "license": "CC-BY-4.0", "url": SOURCE, "topics": len(ANCHORS),
            "new_diseases": added, "exact_mappings": total}
