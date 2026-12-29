"""Prepare the skin disease slice of whole MedlinePlus XML releases."""
import argparse
import json
from pathlib import Path

from backend.app.services.knowledge.importer import RELEASE, download, sha
from backend.app.services.knowledge.medlineplus import ASSETS, prepare
from backend.app.services.knowledge.skin_ontology import RELEASE_SUFFIX
from backend.app.services.knowledge.store import knowledge_store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/knowledge/medlineplus"))
    parser.add_argument("--graph-version", default=RELEASE + RELEASE_SUFFIX)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if not args.offline:
        download(args.directory, ASSETS)
    for asset, (_, digest) in ASSETS.items():
        if sha(args.directory / asset) != digest:
            parser.error(f"{asset} checksum mismatch")
    store = knowledge_store()
    if store.stats(args.graph_version)["scope"] == "uninitialized":
        parser.error("Stage the PostgreSQL dermatology graph release before linking the corpus")
    print(json.dumps(prepare(args.directory, store, args.graph_version), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
