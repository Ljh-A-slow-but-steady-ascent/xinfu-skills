"""Offline ingestion of immutable public ontology releases."""

from __future__ import annotations

import csv
import hashlib
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from pathlib import Path
from zipfile import ZipFile

from backend.app.services.knowledge.seed import SEED_VERSION, edge, evidence, node, seed

HPO_VERSION = "2025-11-24"
ORDO_VERSION = "4.8"
ORPHA_VERSION = "2025-12"
RELEASE = f"{SEED_VERSION}-hpo-{HPO_VERSION}-ordo-{ORDO_VERSION}-orpha-{ORPHA_VERSION}"
HPO_DOWNLOAD = f"https://github.com/obophenotype/human-phenotype-ontology/releases/download/v{HPO_VERSION}/"
PRODUCT4 = ("https://media.githubusercontent.com/media/Orphanet/Orphadata_aggregated/"
            "27e0b4b4bd552a15dd63afe72fff3edc6676cf5a/Rare%20diseases%20with%20associated%20phenotypes/en_product4.xml")
ORDO_DOWNLOAD = "https://www.orphadata.com/data/ontologies/ordo/previous_versions/ordo_orphanet_4.8.owl.zip"
ASSETS = {
    "hp.obo": (HPO_DOWNLOAD + "hp.obo", "d1f3e411add1a1bbe68c00b628f7a2c8210433de1e478c6b79924a7c1e4dc737"),
    "hp.json": (HPO_DOWNLOAD + "hp.json", "c1c67b854acdfa890d35f28d3cd89723f48165f06b92506ad058abd06009f640"),
    "phenotype.hpoa": (HPO_DOWNLOAD + "phenotype.hpoa", "1f161ec53897d54abc87a817cf08e722dfddbf34d4eb9bba74f260b074451aad"),
    "ordo-4.8.zip": (ORDO_DOWNLOAD, "a862eff8e85a88b978272d76bdab2dee38cf9f48fbc36f6541af2b1bfaebc133"),
    "en_product4.xml": (PRODUCT4, "82079cfb9e6fdce0280001338618ecc8f4a5ae76d66f8e7c22e39fcdaebdebb7"),
}
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RDFS = "{http://www.w3.org/2000/01/rdf-schema#}"
OWL = "{http://www.w3.org/2002/07/owl#}"
CLINICAL_ROOT = "HP:0000118"
SKIN_ROOT = "HP:0000951"
RARE_SKIN_ROOT = "ORPHA:89826"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(directory: Path, assets=None):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (url, checksum) in (ASSETS if assets is None else assets).items():
        destination = directory / name
        if destination.is_file() and sha(destination) == checksum:
            continue
        temporary = destination.with_suffix(".part")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=60) as remote, temporary.open("wb") as output:
                    shutil.copyfileobj(remote, output)
                if sha(temporary) != checksum:
                    raise ValueError(f"{name} SHA-256 校验失败")
                temporary.replace(destination)
                break
            except (ValueError, OSError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)


def descendants(parents, root):
    children = defaultdict(set)
    for child, direct in parents.items():
        for parent in direct:
            children[parent].add(child)
    seen = {root}
    queue = deque(seen)
    while queue:
        for item in children[queue.popleft()] - seen:
            seen.add(item)
            queue.append(item)
    return seen


def _obo_terms(path):
    with path.open(encoding="utf-8") as handle:
        fields = defaultdict(list)
        section = ""
        for line in handle:
            if line.startswith("["):
                if section == "[Term]" and fields.get("id"):
                    yield fields
                section = line.strip()
                fields = defaultdict(list)
            elif section == "[Term]" and ": " in line:
                key, value = line.strip().split(": ", 1)
                fields[key].append(value)
        if section == "[Term]" and fields.get("id"):
            yield fields


def _quoted(values):
    for value in values:
        match = re.match(r'"((?:[^"\\]|\\.)*)"', value)
        if match:
            yield match[1].replace(r'\"', '"').replace(r"\\", "\\")


def _add_node(entities, item):
    current = entities.setdefault(item["id"], item)
    if current is item:
        return
    current["aliases"] = list(dict.fromkeys([*current["aliases"], *item["aliases"]]))
    current["summary"] = current["summary"] or item["summary"]
    current["scope"] = current["scope"] or item["scope"]
    current["metadata"] = {**item["metadata"], **current["metadata"]}


def _ontology_evidence(sources, id, title, url, version, locator, summary="", available="结构化记录"):
    sources[id] = evidence(id, title, url, version, locator, summary, available=available)
    return id


def import_hpo(path, entities, relations, sources):
    terms = {item["id"][0]: item for item in _obo_terms(path) if item["id"][0].startswith("HP:")}
    parents = {id: [value.split()[0] for value in item["is_a"]] for id, item in terms.items()}
    clinical = descendants(parents, CLINICAL_ROOT)
    skin = descendants(parents, SKIN_ROOT)
    aliases = {}
    for id, item in terms.items():
        name = item.get("name", [id])[0]
        alt = item["alt_id"]
        deprecated = item["is_obsolete"] == ["true"]
        for old in alt:
            aliases[old] = id
        _add_node(entities, node(id, "phenotype", name, name,
            aliases=[*alt, *_quoted(item["synonym"])], scope="skin" if id in skin else "",
            summary=next(_quoted(item["def"]), ""), metadata={
                "alt_ids": alt, "deprecated": deprecated, "replaced_by": item["replaced_by"],
                "consider": item["consider"], "clinical_feature": id in clinical and not deprecated,
            }))
        if deprecated and len(item["replaced_by"]) == 1:
            aliases[id] = item["replaced_by"][0]
        if parents[id] or item["replaced_by"]:
            source_id = _ontology_evidence(sources, "HPO:" + id, "Human Phenotype Ontology",
                f"https://hpo.jax.org/browse/term/{id}", HPO_VERSION, id)
            for target in parents[id]:
                if target in terms:
                    relations.append(edge(id, "subclass_of", target, source_id, priority=-10))
            for target in item["replaced_by"]:
                if target in terms:
                    relations.append(edge(id, "replaced_by", target, source_id))
    return len(terms), aliases, skin


def _ordo_id(uri):
    value = uri.rsplit("/", 1)[-1].removeprefix("Orphanet_")
    return "ORPHA:" + value if value.isdigit() else ""


def import_ordo(path, entities, relations, sources):
    children = {}
    ordo_diseases = set()
    explicit_scope = set()
    with ZipFile(path) as archive, archive.open("ordo_orphanet_4.8.owl") as stream:
        for _, item in ET.iterparse(stream, events=("end",)):
            if item.tag != OWL + "Class" or not item.get(RDF + "about"):
                continue
            id = _ordo_id(item.get(RDF + "about", ""))
            values = defaultdict(list)
            for field in item:
                values[field.tag.split("}")[-1]].append(field.text or "")
            if not id or id not in values["notation"] or not values["label"]:
                item.clear()
                continue
            name = values["label"][0]
            deprecated = "true" in values["deprecated"]
            summary = values["definition"][0] if values["definition"] else ""
            kind = "category" if "Category" in values["notation"] or "Head of classification" in values["notation"] else "disease"
            if kind == "disease":
                ordo_diseases.add(id)
            children[id] = [_ordo_id(value.get(RDF + "resource", "")) for value in item.findall(RDFS + "subClassOf")]
            _add_node(entities, node(id, kind, name, name, aliases=values["alternative_term"],
                summary=summary, metadata={"deprecated": deprecated, "orpha_types": values["notation"][:-1],
                "external_ids": values["hasDbXref"], "inactivation": values["reason_for_inactivation"]}))
            url = "https://www.orpha.net/en/disease/detail/" + id.split(":")[1]
            source_id = _ontology_evidence(sources, "ORDO:" + id, "Orphanet Rare Disease Ontology",
                url, ORDO_VERSION, id, summary, "摘要与原文链接" if summary else "结构化记录")
            if summary:
                entities[id]["metadata"].setdefault("evidence_ids", []).append(source_id)
            if "skin" in name.lower() or "cutaneous" in name.lower():
                explicit_scope.add(id)
            item.clear()
    for id, parents in children.items():
        for parent in parents:
            if parent in entities:
                relations.append(edge(id, "subclass_of", parent, "ORDO:" + id, priority=-10))
    # ORDO sometimes expresses classification members via restrictions rather than direct edges.
    for id in descendants(children, RARE_SKIN_ROOT) | explicit_scope:
        if id in ordo_diseases and not entities[id]["scope"]:
            entities[id]["scope"] = "rare_skin"
    return len(children), len(ordo_diseases)


def _annotation(entities, id, name, hp, skin, excluded):
    if id not in entities:
        entities[id] = node(id, "disease", name, name)
    if hp not in entities:
        entities[hp] = node(hp, "phenotype", hp, hp, metadata={"unresolved": True})
    if hp in skin and not excluded and not entities[id]["scope"]:
        entities[id]["scope"] = "skin_related"


def _publication_reference(value, fallback):
    match = re.fullmatch(r"PMID:(\d+)", value)
    return f"https://pubmed.ncbi.nlm.nih.gov/{match[1]}/" if match else fallback


def import_hpoa(path, entities, relations, sources, alias, skin):
    total, diseases = 0, set()
    with path.open(encoding="utf-8") as handle:
        rows = csv.DictReader((line for line in handle if not line.startswith("#")), delimiter="\t")
        for index, row in enumerate(rows, start=1):
            disease, hp = row["database_id"], row["hpo_id"]
            if not disease or not hp:
                continue
            canonical = alias.get(hp, hp)
            excluded = row["qualifier"] == "NOT"
            _annotation(entities, disease, row["disease_name"], canonical, skin, excluded)
            diseases.add(disease)
            source = _ontology_evidence(sources, f"HPOA:{HPO_VERSION}:{index}", "HPO Disease Annotations",
                _publication_reference(row["reference"], HPO_DOWNLOAD + "phenotype.hpoa"), HPO_VERSION,
                f"记录 {index} · {disease} / {hp} · {row['reference']}")
            relation = "specified_absence" if excluded else ("has_phenotype" if row["aspect"] == "P" else "has_annotation")
            relations.append(edge(disease, relation, canonical, source, metadata={
                **row, "original_hpo_id": hp,
            }))
            total += 1
    return total, len(diseases)


def import_orpha(path, entities, relations, sources, alias, skin):
    total, diseases = 0, set()
    for _, disorder in ET.iterparse(path, events=("end",)):
        if disorder.tag != "Disorder":
            continue
        code = disorder.findtext("OrphaCode")
        if not code:
            continue
        id = f"ORPHA:{code}"
        diseases.add(id)
        for item in disorder.findall("HPODisorderAssociationList/HPODisorderAssociation"):
            hp = item.findtext("HPO/HPOId")
            if not hp:
                continue
            canonical = alias.get(hp, hp)
            frequency = item.findtext("HPOFrequency/Name", "")
            excluded = frequency.lower().startswith("excluded")
            _annotation(entities, id, disorder.findtext("Name", id), canonical, skin, excluded)
            source = _ontology_evidence(sources, f"ORPHA-HPO:{ORPHA_VERSION}:{item.get('id')}",
                "Orphadata · Phenotypes associated with rare disorders",
                f"https://www.orpha.net/en/disease/detail/{code}", ORPHA_VERSION,
                f"en_product4.xml · OrphaCode={code} · HPODisorderAssociation id={item.get('id')}")
            relations.append(edge(id, "specified_absence" if excluded else "has_phenotype", canonical, source,
                metadata={"original_hpo_id": hp, "frequency": frequency,
                          "diagnostic_criteria": "".join(item.find("DiagnosticCriteria").itertext()).strip()
                          if item.find("DiagnosticCriteria") is not None else ""}))
            total += 1
        disorder.clear()
    return total, len(diseases)


def load_release(directory: Path):
    for name, (_, checksum) in ASSETS.items():
        if sha(directory / name) != checksum:
            raise ValueError(f"{name} SHA-256 校验失败")
    entities, relations, evidence = seed()
    hpo_count, aliases, skin = import_hpo(directory / "hp.obo", entities, relations, evidence)
    ordo_count, ordo_diseases = import_ordo(directory / "ordo-4.8.zip", entities, relations, evidence)
    hpoa_rows, hpoa_diseases = import_hpoa(directory / "phenotype.hpoa", entities, relations, evidence, aliases, skin)
    orpha_rows, orpha_diseases = import_orpha(directory / "en_product4.xml", entities, relations, evidence, aliases, skin)
    return entities, relations, evidence, {
        "scope": "full", "sources": {
            "HPO": {"version": HPO_VERSION, "terms_in_release": hpo_count, "imported_terms": hpo_count},
            "HPOA": {"version": HPO_VERSION, "annotation_rows": hpoa_rows, "diseases": hpoa_diseases},
            "ORDO": {"version": ORDO_VERSION, "terms_in_release": ordo_count, "disease_terms": ordo_diseases},
            "Orphadata": {"version": ORPHA_VERSION, "annotation_rows": orpha_rows, "diseases": orpha_diseases},
        }, "assets": {name: {"bytes": (directory / name).stat().st_size, "sha256": checksum}
                      for name, (_, checksum) in ASSETS.items()},
    }
