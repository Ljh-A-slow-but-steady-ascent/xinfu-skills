"""Exact multilingual entity linking for GraphRAG queries."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from backend.app.services.knowledge.candidates import PAD_LABELS

ID = re.compile(r"(?<![a-z0-9_:-])(?:[a-z][a-z0-9-]*:){1,2}[a-z0-9-]+(?![a-z0-9_:-])", re.IGNORECASE)
HAN = re.compile(r"[\u3400-\u9fff]+")
WORDS = re.compile(r"[a-z0-9]+", re.IGNORECASE)
WORD_RUN = re.compile(r"[a-z0-9]+(?:[ \t‐‑–-]+[a-z0-9]+)*", re.IGNORECASE)
LESION_ALIASES = {f"DX:{item[2]}": (label, *item[:2]) for label, item in PAD_LABELS.items()}
# Condensed English abbreviations are matched case-sensitively inside prose
# unless they are established lesion codes.
LOWERCASE_CODES = {label.casefold() for label in PAD_LABELS} | {"xp", "deb"}


def term_key(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).strip().casefold()
    if ID.fullmatch(value):
        return value
    return " ".join(re.sub(r"[‐‑–-]", " ", value).split())


def index_terms(entities: Iterable[dict]):
    for entity in entities:
        id = entity["id"]
        metadata = entity["metadata"]
        if metadata.get("deprecated"):
            replacements = metadata.get("replaced_by", [])
            if len(replacements) == 1:
                yield term_key(id), replacements[0], 80
            continue
        entries = {
            term_key(id): 100,
            term_key(entity["name"]): 65,
            term_key(entity["english"]): 65,
        }
        exact_ids = set(metadata.get("exact_xrefs", []))
        for alias in entity["aliases"]:
            key = term_key(alias)
            if alias in exact_ids:
                weight = 95
            elif alias in metadata.get("alt_ids", []):
                weight = 75
            else:
                weight = 72 if metadata.get("skin_topic") else 45
            entries[key] = max(entries.get(key, 0), weight)
        for alias in metadata.get("external_ids", []):
            entries.setdefault(term_key(alias), 25)
        if entity["kind"] == "label":
            entries.setdefault(term_key(metadata.get("raw_label", "")), 40)
        for alias in LESION_ALIASES.get(id, []):
            entries[term_key(alias)] = 85
        for key, weight in entries.items():
            if 1 < len(key) <= 160:
                yield key, id, weight


def _query_spans(query, exact_keys):
    normalized = unicodedata.normalize("NFKC", query)
    for id_match in ID.finditer(normalized):
        yield id_match.start(), id_match.end(), id_match[0], term_key(id_match[0])
    for run in HAN.finditer(normalized):
        value = run[0]
        for start in range(len(value)):
            for end in range(start + 2, min(len(value), start + 24) + 1):
                word = value[start:end]
                yield run.start() + start, run.start() + end, word, word
    for run in WORD_RUN.finditer(normalized):
        words = list(WORDS.finditer(run[0]))
        for start, first in enumerate(words):
            for last in words[start:start + 10]:
                word = run[0][first.start():last.end()]
                key = term_key(word)
                if len(key) <= 3 and not (word.isupper() or key in LOWERCASE_CODES or key in exact_keys):
                    continue
                yield run.start() + first.start(), run.start() + last.end(), word, key
    # Includes labels with punctuation and names with mixed Chinese/Latin script.
    if key := term_key(normalized):
        yield 0, len(normalized), normalized, key


def link_entities(store, queries, explicit_ids, version, *, limit=6, kind=""):
    explicit = {term_key(id) for id in explicit_ids}
    explicit_order = {term_key(id): index for index, id in enumerate(explicit_ids)}
    exact = {term_key(query) for query in queries} | explicit
    spans = [(q, *span) for q, query in enumerate(queries)
             for span in _query_spans(query, exact)]
    dictionary = store.lookup_terms({item[4] for item in spans} | explicit, version)
    if kind:
        dictionary = {term: matches for term, items in dictionary.items()
                      if (matches := [item for item in items if item["kind"] == kind])}
    linked = []
    seen = set()

    def add(term, match, origin, *, explicit_only=False, query_index=None):
        candidates = dictionary.get(term, [])
        if explicit_only:
            candidates = [item for item in candidates if item["weight"] >= 75 and ID.fullmatch(term)]
        if not candidates or (kind == "phenotype" and len(candidates) > 1
                              and candidates[0]["weight"] == candidates[1]["weight"]):
            return False
        chosen = candidates[0]
        if chosen["id"] not in seen:
            seen.add(chosen["id"])
            linked.append({**chosen, "match": match, "origin": origin, "query_index": query_index})
        return True

    for id in sorted(explicit, key=explicit_order.get):
        add(id, id, "provided", explicit_only=True)
    occupied = {q: set() for q in range(len(queries))}
    matches = [item for item in spans if item[4] in dictionary]
    matches.sort(key=lambda item: (
        -(item[2] - item[1]), -dictionary[item[4]][0]["weight"], item[0], item[1],
    ))
    for q, start, end, original, term in matches:
        if len(linked) >= limit:
            break
        span = set(range(start, end))
        if not (occupied[q] & span) and add(term, original, "query", query_index=q):
            occupied[q].update(span)
    return linked[:limit]
