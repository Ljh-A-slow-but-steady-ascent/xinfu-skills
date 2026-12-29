#!/usr/bin/env python3
"""Fetch a bounded batch of literature from Europe PMC."""

import argparse
import json
from pathlib import Path

from backend.app.services.knowledge.literature import fetch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/knowledge/literature"))
    parser.add_argument("--query", default='(TITLE_ABS:"xeroderma pigmentosum" OR TITLE_ABS:"dystrophic epidermolysis bullosa") AND OPEN_ACCESS:Y AND HAS_FT:Y')
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--page-size", type=int, choices=range(1, 101), metavar="1..100", default=8)
    args = parser.parse_args()
    print(json.dumps(fetch(args.directory, args.query, max(1, args.pages), args.page_size), ensure_ascii=False))


if __name__ == "__main__":
    main()
