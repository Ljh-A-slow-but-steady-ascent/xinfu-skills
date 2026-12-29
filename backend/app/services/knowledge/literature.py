"""Incremental ingestion of Europe PMC records and reusable JATS full text."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

ROOT = "https://www.ebi.ac.uk/europepmc/webservices/rest"
REUSABLE = re.compile(r"\bcc[ -]?(by(?:[ -](?:nc|sa)){0,2}|0)\b|creativecommons\.org/(?:licenses/by(?:-nc|-sa|-nc-sa)?|publicdomain/zero)/", re.I)


def clean(value):
    return " ".join(unicodedata.normalize("NFC", value or "").replace("\u00ad", "").split())


def _save(path, content):
    staged = path.with_suffix(path.suffix + ".part")
    staged.write_bytes(content)
    staged.replace(path)


def _get(path, **parameters):
    url = ROOT + path + ("?" + urllib.parse.urlencode(parameters) if parameters else "")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=40) as stream:
                return stream.read(24 * 1024 * 1024)
        except (TimeoutError, OSError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in {403, 404, 410}:
                return b""
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    return b""


def fetch(directory: Path, query: str, pages: int, page_size: int):
    directory.mkdir(parents=True, exist_ok=True)
    checkpoint = directory / (hashlib.sha256(query.encode()).hexdigest()[:16] + ".checkpoint")
    state = json.loads(checkpoint.read_bytes()) if checkpoint.exists() else {"cursor": "*", "complete": False}
    saved = 0
    for _ in range(pages):
        if state["complete"]:
            break
        data = json.loads(_get("/search", query=query, format="json", resultType="core",
                               pageSize=page_size, cursorMark=state["cursor"]))
        records = data.get("resultList", {}).get("result", [])
        for record in records:
            pmcid, pmid = record.get("pmcid"), record.get("pmid")
            source_id = pmcid or (f"PMID-{pmid}" if pmid else str(record.get("source", "")) + "-" + str(record.get("id", "")))
            id = re.sub(r"[^a-zA-Z0-9-]", "", source_id)
            if not id:
                continue
            original = b""
            if pmcid and record.get("isOpenAccess") == "Y":
                path = directory / f"{id}.xml"
                original = path.read_bytes() if path.exists() else _get(f"/{pmcid}/fullTextXML")
                if original:
                    xml = ET.fromstring(original)
                    licenses = xml.findall(".//permissions/license")
                    license_text = " ".join(" ".join(value for element in item.iter() for value in element.attrib.values())
                                            + " " + "".join(item.itertext()) for item in licenses)
                    if REUSABLE.search(license_text) and not re.search(r"no derivatives|by(?:-nc)?-nd", license_text, re.I):
                        _save(path, original)
                        record["retained_license"] = clean(license_text)
                    else:
                        original = b""
            record["retained_full_text"] = bool(original)
            _save(directory / f"{id}.json", json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            saved += 1
        cursor = data.get("nextCursorMark")
        state = {"cursor": cursor or state["cursor"], "complete": not records or not cursor or cursor == state["cursor"]}
        _save(checkpoint, json.dumps(state).encode("utf-8"))
    return {"processed": saved, **state}


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, value):
        self.parts.append(value)


def _plain(value):
    parser = _PlainText()
    parser.feed(html.unescape(value or ""))
    return clean(" ".join(parser.parts))

def _sections(container, inherited="正文"):
    for item in container:
        if item.tag == "p":
            yield inherited, item.attrib.get("id", ""), clean("".join(item.itertext()))
        elif item.tag == "sec":
            head = clean("".join(item.find("title").itertext())) if item.find("title") is not None else inherited
            yield from _sections(item, head)


def chunks(directory):
    seen = set()
    for path in sorted(directory.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        doi, pmid, pmcid = (record.get(key, "") for key in ("doi", "pmid", "pmcid"))
        id = "EPMC:" + (pmcid or (f"PMID:{pmid}" if pmid else path.stem))
        canonical = (doi or pmid or pmcid or id).lower()
        if canonical in seen:
            continue
        seen.add(canonical)
        url = (f"https://europepmc.org/articles/{pmcid}" if pmcid else
               f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else
               f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/{record['source']}/{record['id']}")
        article = [("摘要", "", _plain(record.get("abstractText")))]
        xml_path = path.with_suffix(".xml")
        full_text = record.get("retained_full_text") and xml_path.is_file()
        if full_text:
            body = ET.parse(xml_path).getroot().find("body")
            if body is not None:
                article.extend(_sections(body))
        version = (hashlib.sha256(xml_path.read_bytes()).hexdigest()[:16] if full_text else
                   hashlib.sha256(path.read_bytes()).hexdigest()[:16])
        seen_content = set()
        for index, (section, anchor, content) in enumerate(article):
            if not content or content in seen_content:
                continue
            seen_content.add(content)
            item_url = url + ("#" + urllib.parse.quote(anchor) if anchor else "")
            stable = hashlib.sha256(f"{section}\0{content}".encode()).hexdigest()[:20]
            yield {
                "id": f"{id}@{version}#{stable}", "document_id": id, "title": record.get("title", id),
                "document_name": record.get("title", id), "organization": record.get("journalTitle", "Europe PMC"),
                "year": str(record.get("pubYear", "")), "section": section, "page": anchor or f"片段 {index + 1}",
                "version": version, "content": content, "source": item_url, "chunk_index": index,
                "file_key": id, "canonical_source": url, "source_kind": "literature_full_text" if full_text else "literature_abstract",
                "authoritative": False, "doi": doi, "pmid": pmid, "available": "许可全文" if full_text else "摘要与题录",
                "license": record.get("retained_license", ""),
            }
        if not seen_content:
            yield {
                "id": f"{id}@{version}#metadata", "document_id": id, "title": record.get("title", id),
                "document_name": record.get("title", id), "organization": record.get("journalTitle", "Europe PMC"),
                "year": str(record.get("pubYear", "")), "section": "题录", "page": pmid or doi or id,
                "version": version, "content": record.get("title", id), "source": url, "chunk_index": 0,
                "file_key": id, "canonical_source": url, "source_kind": "literature_metadata", "authoritative": False,
                "doi": doi, "pmid": pmid, "available": "题录",
            }
