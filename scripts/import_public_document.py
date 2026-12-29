"""Prepare one public publication for the next offline knowledge release."""
import argparse
import asyncio
from pathlib import Path
from backend.app.services.knowledge.public_documents import prepare

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--source", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--license", required=True)
    p.add_argument("--parser", choices=["native", "docling", "mineru"], default="native")
    args = p.parse_args()
    print(asyncio.run(prepare(args.file, args.source, args.title, args.version, args.license, args.parser)))
