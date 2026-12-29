"""Version-pinned public evidence for the clinical DSH tool."""
from __future__ import annotations

import os
import re
from urllib.parse import urlencode

from backend.app.services.knowledge.graph_rag import GraphRag
from backend.app.services.knowledge.retrieval import persistent_retrieval

ORIGINALS = {"literature_full_text", "literature_abstract", "public_document", "health_topic_summary"}


def graph_origin(item):
    title = item["title"].casefold()
    source_id = item["relationship"]["source_record"]
    if source_id.startswith(("HPO:", "HPOA:")) or title.startswith("hpo"):
        return "HPO 权威注释"
    if source_id.startswith(("ORDO:", "ORPHA:")) or title.startswith(("orphanet", "orpha")):
        return "Orphanet 权威记录"
    if item["relationship"].get("provenance") == "literature_extraction":
        return "文献抽取关系"
    return "文献整理关系"


def _passage(item, terms):
    # The excerpt always comes from one contiguous range of the archived passage.
    content = item["content"]
    folded = content.casefold()
    if any(word in item["citation"]["section"].casefold() for word in terms):
        offset = 0
    else:
        matches = [folded.find(word) for word in terms if word in folded]
        offset = max(0, matches[0] - 90) if matches else 0
    end = min(len(content), offset + 780)
    boundary = max(content.rfind(". ", offset + 200, end), content.rfind("。", offset + 200, end))
    if end < len(content) and boundary > offset:
        end = boundary + 1
    return content[offset:end]


def search(retriever, query, entity_ids, top_k=6, *, use_keywords=False, generate=False, on_delta=None):
    index = persistent_retrieval(retriever)
    if index is None:
        raise RuntimeError("公共医学索引未配置")
    answer = {} if generate else None

    def published(queries, limit, **options):
        return index.published(queries, limit, **options, use_keywords=use_keywords,
                               answer=answer, on_delta=on_delta)

    result = GraphRag(retriever).search(
        [query], entity_ids=entity_ids, top_k=top_k, timeout=63 if generate else 27,
        published=published if (use_keywords or generate) else index.published,
    )
    release = result["index_version"]
    if not release:
        raise RuntimeError("公共医学索引尚未发布")
    terms = list(dict.fromkeys(
        name.casefold() for entity in result["entities"]
        for name in (entity["english"], entity["display_name"]) if len(name.strip()) > 3
    ))
    if not terms:
        terms = [term.casefold() for term in re.findall(r"\w+", query) if len(term) > 3][:8]
    originals = [item for item in result["literature"] if item["source_kind"] in ORIGINALS]
    seen = {}
    for item in originals:
        seen.setdefault(item["document_id"], item)
        if len(seen) == top_k:
            break
    result["literature"] = list(seen.values())[:top_k]
    citations = {}
    for item in result["literature"]:
        ref = item["citation"]
        url = "/#knowledge?" + urlencode({"chunk": item["id"], "index": release})
        citations[item["id"]] = {
            "id": item["id"], "document_id": item["document_id"], "version": ref["version"],
            "index_version": release, "title": item["title"], "locator": ref["section"] or ref["page"],
            "page": ref["page"], "quote": _passage(item, terms), "summary": "", "source": item["source"],
            "origin": "MedlinePlus 健康主题" if item["source_kind"] == "health_topic_summary" else "公开文献原文",
            "workbench_url": url,
            **{key: item[key] for key in ("attribution", "license", "collection") if key in item},
        }
        item["quote"], item["workbench_url"], item["index_version"] = citations[item["id"]]["quote"], url, release
    related = []
    for item in result["graph_evidence"]:
        edge, ref = item["relationship"], item["citation"]
        origin = graph_origin(item)
        item["origin"] = origin
        target = edge["object"]
        quote = item["quote"]
        named = any(value and value.casefold() in quote.casefold()
                    for value in (target["english"], target["display_name"]))
        supported = named or origin in {"HPO 权威注释", "Orphanet 权威记录"}
        # A single source record can cover several graph edges. Do not display its
        # stored excerpt as the proof of a different object.
        if not supported:
            item["quote"] = ""
        if len(related) < 6:
            citations[item["id"]] = {
                "id": item["id"], "document_id": (
                    "HPO:phenotype.hpoa" if origin.startswith("HPO") else
                    "Orphanet:ORDO" if origin.startswith("Orphanet") else item["canonical_source"]
                ), "version": ref["version"],
                "graph_version": result["graph_version"], "title": item["title"], "locator": ref["section"],
                "page": ref["page"], "quote": item["quote"], "summary": item["summary"],
                "source": item["source"], "origin": origin, "workbench_url": item["workbench_url"],
            }
            related.append({
                "subject": edge["subject"]["display_name"], "subject_id": edge["subject"]["id"],
                "relation": edge["label"], "object": edge["object"]["display_name"],
                "object_id": edge["object"]["id"], "evidence_id": item["id"], "origin": origin,
                "claim_supported": supported,
            })
    result.pop("chunks", None)
    backend = next((item["retrieval_backend"] for item in result["literature"]), result["retrieval"]["backend"])
    result["retrieval"].update(
        backend=backend,
        ranking="lightrag_reranker",
        index_version=release,
    )
    result["retrieval"]["ranking_model"] = os.getenv("XINFU_LIGHTRAG_RERANK_MODEL")
    if answer is not None:
        result["retrieval"].update(keyword_model=answer.get("keyword_model", ""),
                                   keywords=answer.get("keywords", {}))
        if answer.get("text"):
            cited = set(re.findall(r"\[(\d+)\]", answer["text"]))
            refs = {ref["file_path"]: str(ref["reference_id"]) for ref in answer["references"]
                    if ref.get("file_path") and str(ref.get("reference_id")) in cited}
            passages = index.read(list(refs), False, index_version=release)
            result["answer"] = {"text": answer["text"], "model": answer["model"], "references": [
                {"number": refs[passage["id"]], "title": passage["title"], "chunk_id": passage["id"],
                 "index_version": release, "section": passage["citation"]["section"]}
                for passage in passages if passage["id"] in refs
            ]}
        elif answer.get("unavailable"):
            result["answer_unavailable"] = True
    return result, list(citations.values()), related
