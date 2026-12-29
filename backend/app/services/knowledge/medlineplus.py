"""Normalize the two public bulk datasets distributed by MedlinePlus/NLM."""
from __future__ import annotations

import hashlib
import json
import re
import textwrap
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from zipfile import ZipFile

from backend.app.services.knowledge.linking import term_key
from backend.app.services.knowledge.literature import _plain, _save, clean

BASE = "https://medlineplus.gov"
ATTRIBUTION = "Source: MedlinePlus, National Library of Medicine."
TOPIC_ASSET = "mplus_topics_compressed_2026-11-21.zip"
GENETICS_ASSET = "ghr-summaries.xml"
ASSETS = {
    TOPIC_ASSET: (f"{BASE}/xml/{TOPIC_ASSET}", "6ba8b8be2ca14b1d23c1db295ed17ce82f79d468674f70106f2423a202b89b0d"),
    GENETICS_ASSET: (f"{BASE}/download/{GENETICS_ASSET}", "c540f0c305562aac4e600a634a69c0025f14e1ecfe7b44680813cdd789b696f8"),
}
CORPUS = "medlineplus-dermatology-v1"
SKIN_GROUP = "18"
GENERAL_EXCLUSIONS = {"Anatomy", "Botox", "Cosmetics", "Germs and Hygiene", "Piercing and Tattoos",
                      "Sweat", "Tanning", "Wounds and Injuries"}
TEXT_ROLES = {"description": "Description", "frequency": "Frequency", "causes": "Causes",
              "inheritance": "Inheritance"}
SKIN_GENETICS = re.compile(
    r"\b(?:epidermolysis bullosa|ichthyosis|ichthyosiform|keratoderma|ectodermal dysplasia|"
    r"ectodermal defects|cutaneous|hypotrichosis|peeling skin|poikiloderma|albinism)\b", re.I
)
SKIN_GENETIC_NAMES = {
    "birt hogg dubé syndrome", "cutis laxa", "darier disease", "dermatofibrosarcoma protuberans",
    "epidermolytic hyperkeratosis", "erythrokeratodermia variabilis et progressiva", "gorlin syndrome",
    "hailey hailey disease", "incontinentia pigmenti", "microphthalmia with linear skin defects syndrome",
    "naegeli franceschetti jadassohn syndrome/dermatopathia pigmentosa reticularis", "netherton syndrome",
    "pachyonychia congenita", "piebaldism", "scalp ear nipple syndrome", "white sponge nevus",
    "xeroderma pigmentosum",
}


def skin_genetics(title):
    return bool(SKIN_GENETICS.search(title) or term_key(title) in SKIN_GENETIC_NAMES)


def _value(element, name):
    return clean(element.findtext(name))


def _official_url(url, *, genetics=False):
    target = urlsplit(url)
    return (target.scheme == "https" and target.netloc == "medlineplus.gov"
            and (target.path.startswith("/genetics/condition/") if genetics else target.path.endswith(".html")))


def _topics(path):
    with ZipFile(path) as archive, archive.open("mplus_topics_2026-11-21.xml") as source:
        root = ET.parse(source).getroot()
    generated = root.attrib["date-generated"].split(" ")[0]
    for item in root.findall("health-topic"):
        title = clean(item.get("title"))
        url = item.get("url", "")
        if (item.get("language") != "English" or title in GENERAL_EXCLUSIONS
            or not any(group.get("id") == SKIN_GROUP for group in item.findall("group"))
            or not _official_url(url)):
            continue
        info = item.find("full-summary")
        content = _plain("".join(info.itertext())) if info is not None else ""
        if not content:
            continue
        mesh = sorted({f"MESH:{entry.get('id')}" for entry in item.findall("./mesh-heading/descriptor")
                       if re.fullmatch(r"[DC]\d+", entry.get("id", ""))})
        yield {
            "id": f"NLM:MedlinePlus-{item.get('id')}", "title": title, "url": url, "updated": generated,
            "aliases": [clean(el.text) for el in item.findall("also-called") if clean(el.text)],
            "mesh_ids": mesh, "sections": [("Health topic summary", content)],
            "collection": "health_topics",
        }


def _genetics(path):
    root = ET.parse(path).getroot()
    ns = {"g": root.tag.split("}")[0].lstrip("{")}
    for item in root.findall("g:health-condition-summary", ns):
        title = clean(item.findtext("g:name", namespaces=ns))
        url = clean(item.findtext("g:ghr-page", namespaces=ns))
        if not title or not _official_url(url, genetics=True):
            continue
        sections = []
        for entry in item.findall("./g:text-list/g:text", ns):
            label = TEXT_ROLES.get(entry.findtext("g:text-role", namespaces=ns))
            html = entry.find("g:html", ns)
            if label and html is not None:
                parts = [clean("".join(block.itertext())) for block in html]
                content = " ".join(filter(None, parts))
                if content:
                    sections.append((label, content))
        if not sections:
            continue
        yield {
            "id": f"NLM:MedlinePlusGenetics-{item.get('id')}", "title": title, "url": url,
            "updated": clean(item.findtext("g:reviewed", namespaces=ns)),
            "aliases": sorted({clean(el.text) for el in item.findall("g:synonym-list/g:synonym", ns) if clean(el.text)}),
            "mesh_ids": [], "sections": sections, "collection": "genetics",
        }


def _link(doc, lookup):
    title = term_key(doc["title"])
    keys = [title]
    if doc["collection"] == "health_topics" and len(doc["mesh_ids"]) == 1:
        keys.append(term_key(doc["mesh_ids"][0]))
    for key in keys:
        candidates = [row for row in lookup.get(key, []) if row["kind"] == "disease" and
                      row["scope"] in {"skin", "skin_related", "rare_skin"} and row["weight"] >= 65]
        if doc["collection"] == "genetics":
            # A secondary label can denote a subtype or a separate syndrome.
            candidates = [row for row in candidates if title in {term_key(row["name"]), term_key(row["english"])}]
        if candidates:
            strongest = [row for row in candidates if row["weight"] == candidates[0]["weight"]]
            if len(strongest) == 1:
                return strongest[0]
    return None


def prepare(directory, store, graph_version):
    common = list(_topics(directory / TOPIC_ASSET))
    genetics = list(_genetics(directory / GENETICS_ASSET))
    terms = {term_key(value) for doc in [*common, *genetics] for value in
             [doc["title"], *doc["aliases"], *doc["mesh_ids"]]}
    lookup = store.lookup_terms(terms, graph_version)
    rows, coverage = [], {"health_topics": 0, "genetics": 0, "linked_documents": 0}
    seen = set()
    for doc in [*common, *genetics]:
        if doc["collection"] == "genetics" and not skin_genetics(doc["title"]):
            continue
        linked = _link(doc, lookup)
        if doc["id"] in seen:
            raise ValueError(f"Duplicate MedlinePlus identifier: {doc['id']}")
        seen.add(doc["id"])
        coverage[doc["collection"]] += 1
        if linked:
            coverage["linked_documents"] += 1
        conditions = [doc["title"], *doc["aliases"]]
        if linked:
            conditions.extend([linked["name"], linked["english"]])
        membership = [linked["id"]] if linked else []
        versioned = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()
        version = hashlib.sha256(versioned).hexdigest()[:16]
        position = 0
        # LightRAG's current character budget counts the title and chunk ID as well.
        width = 512 - len(doc["id"]) - len(version) - len(doc["title"]) - 20
        for section, content in doc["sections"]:
            for passage in textwrap.wrap(content, width=width, break_long_words=False, break_on_hyphens=False):
                suffix = hashlib.sha256(f"{section}\0{position}\0{passage}".encode()).hexdigest()[:16]
                rows.append({
                    "id": f"{doc['id']}@{version}#{suffix}", "document_id": doc["id"], "title": doc["title"],
                    "document_name": doc["title"], "organization": "MedlinePlus, National Library of Medicine",
                    "year": doc["updated"], "section": section, "page": "", "version": version,
                    "content": passage, "source": doc["url"], "chunk_index": position, "file_key": doc["id"],
                    "canonical_source": doc["url"], "source_kind": "health_topic_summary", "authoritative": False,
                    "available": "MedlinePlus 健康主题原文", "license": "US public domain",
                    "attribution": ATTRIBUTION, "collection": doc["collection"], "corpus": CORPUS, "language": "en",
                    "conditions": list(dict.fromkeys(filter(None, conditions))), "mesh_ids": doc["mesh_ids"],
                    "entity_ids": membership, "graph_version": graph_version,
                })
                position += 1
    if not coverage["health_topics"] or not coverage["genetics"]:
        raise ValueError("Both MedlinePlus dermatology collections must contain usable content")
    audit = {**coverage, "chunks": len(rows), "corpus": CORPUS, "graph_version": graph_version,
             "source_genetics_conditions": len(genetics),
             "assets": {key: {"source": url, "sha256": digest} for key, (url, digest) in ASSETS.items()}}
    _save(directory / "chunks.jsonl", "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode())
    _save(directory / "manifest.json", json.dumps(audit, ensure_ascii=False, indent=2).encode() + b"\n")
    return audit
