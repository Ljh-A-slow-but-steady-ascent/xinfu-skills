#!/usr/bin/env python3
"""Prepare or update the graph and retrieval releases outside the web process."""

import argparse
import json
from pathlib import Path

from backend.app.services.knowledge.importer import RELEASE, download, load_release
from backend.app.services.knowledge.seed import SEED_VERSION, seed
from backend.app.services.knowledge.store import knowledge_store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/knowledge/releases"))
    parser.add_argument("--example", action="store_true", help="Import the bundled example graph")
    parser.add_argument("--offline", action="store_true", help="Read previously downloaded releases")
    parser.add_argument("--graph-only", action="store_true", help="Skip rebuilding the retrieval index")
    parser.add_argument("--lexical-only", action="store_true", help="Build the keyword index without creating embeddings")
    parser.add_argument("--literature", type=Path, help="Directory with Europe PMC articles from import_literature")
    parser.add_argument("--download-only", action="store_true", help="Fetch public release files without opening any database")
    parser.add_argument("--dermatology-graph", action="store_true", help="Add versioned Mondo terminology for skin diseases")
    parser.add_argument("--prepare-only", action="store_true", help="Build releases and indexes without activating them")
    parser.add_argument("--reembed-published", action="store_true", help="Rebuild dense embeddings from the currently published corpus")
    args = parser.parse_args()
    if args.reembed_published:
        from backend.app.services.knowledge.retrieval import reembed_published_index

        store = knowledge_store()
        print(json.dumps(reembed_published_index(store, activate=not args.prepare_only), ensure_ascii=False))
        return
    if args.dermatology_graph:
        if args.example:
            parser.error("--dermatology-graph uses the full baseline graph")
        from backend.app.services.knowledge import skin_ontology
        if not args.offline:
            download(args.directory, skin_ontology.ASSETS)
    if args.download_only:
        download(args.directory)
        return
    store = knowledge_store()
    store.prepare()
    if args.example:
        version = SEED_VERSION
        entities, relations, sources = seed()
        statistics = {"scope": "example", "sources": {}}
    else:
        version = RELEASE + (skin_ontology.RELEASE_SUFFIX if args.dermatology_graph else "")
        if not args.offline:
            download(args.directory)
        existing = store.stats(version)
        if existing["scope"] != "uninitialized":
            entities = relations = sources = None
        else:
            entities, relations, sources, statistics = load_release(args.directory)
            if args.dermatology_graph:
                from backend.app.services.knowledge.importer import sha
                for asset, (_, checksum) in skin_ontology.ASSETS.items():
                    path = args.directory / asset
                    if sha(path) != checksum:
                        raise ValueError(f"{asset} SHA-256 校验失败")
                    statistics["assets"][asset] = {"bytes": path.stat().st_size, "sha256": checksum}
                statistics["sources"]["Mondo"] = skin_ontology.enrich(args.directory, entities, sources)
    if entities is not None:
        store.publish(version, entities, relations, sources, statistics=statistics, activate=False)
    if not args.graph_only:
        from backend.app.services.knowledge.retrieval import activate_index, build_index
        index = build_index(store, literature=args.literature, dense=not args.lexical_only, activate=False)
        print(json.dumps(index, ensure_ascii=False))
        if not args.prepare_only:
            from sqlalchemy import text
            with store.engine.begin() as conn:
                conn.execute(text("""INSERT INTO knowledge_active VALUES (1,:v)
                    ON CONFLICT (slot) DO UPDATE SET version=excluded.version"""), {"v": version})
                activate_index(conn, index["version"])
    elif not args.prepare_only:
        store.publish(version, {}, [], {}, statistics={})
    stats = store.stats(version)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
