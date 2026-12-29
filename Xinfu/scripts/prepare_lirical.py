#!/usr/bin/env python3
"""Install the pinned LIRICAL CLI and prepare its phenotype-only data directory."""

import argparse
import json
import shutil
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

from backend.app.services.knowledge.importer import ASSETS, HPO_VERSION, download, sha
from backend.app.services.knowledge.phenotypes import LIRICAL_VERSION

DISTRIBUTION = f"lirical-cli-{LIRICAL_VERSION}-distribution.zip"
CLI_URL = f"https://github.com/TheJacksonLaboratory/LIRICAL/releases/download/v{LIRICAL_VERSION}/{DISTRIBUTION}"
CLI_SHA256 = "0e85d64dddaac4605bcabbc714e9d7ec46e847091813faa04a6ff0f27b609633"
JANNOVAR = "https://zenodo.org/records/5410367/files/"
SUPPORT = {
    "en_product6.xml": "https://www.orphadata.com/data/xml/en_product6.xml",
    "hgnc_complete_set.txt": "https://storage.googleapis.com/public-download-files/hgnc/tsv/tsv/hgnc_complete_set.txt",
    "mim2gene_medgen": "https://ftp.ncbi.nlm.nih.gov/gene/DATA/mim2gene_medgen",
    "hg19_ensembl.ser": JANNOVAR + "ensembl_87_hg19.ser?download=1",
    "hg19_refseq.ser": JANNOVAR + "refseq_105_hg19.ser?download=1",
    "hg19_refseq_curated.ser": JANNOVAR + "refseq_curated_105_hg19.ser?download=1",
    "hg38_ensembl.ser": JANNOVAR + "ensembl_91_hg38.ser?download=1",
    "hg38_refseq.ser": JANNOVAR + "refseq_109_hg38.ser?download=1",
    "hg38_refseq_curated.ser": JANNOVAR + "refseq_curated_109_hg38.ser?download=1",
}


def fetch(path, url, checksum=None, *, offline=False):
    if path.is_file() and path.stat().st_size and (not checksum or sha(path) == checksum):
        return
    if offline:
        raise ValueError(f"缺少文件或校验失败：{path}")
    staged = path.with_suffix(path.suffix + ".part")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as source, staged.open("wb") as target:
                shutil.copyfileobj(source, target)
            if not staged.stat().st_size or checksum and sha(staged) != checksum:
                raise ValueError(f"文件校验失败：{path.name}")
            staged.replace(path)
            return
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--releases", type=Path, default=Path("data/knowledge/releases"))
    parser.add_argument("--install-dir", type=Path, default=Path(".local/lirical"))
    parser.add_argument("--data-dir", type=Path, default=Path(f"data/knowledge/lirical-{HPO_VERSION}"))
    parser.add_argument("--offline", action="store_true", help="Validate and use cached files without downloads")
    args = parser.parse_args()
    args.install_dir.mkdir(parents=True, exist_ok=True)
    args.data_dir.mkdir(parents=True, exist_ok=True)
    if not args.offline:
        download(args.releases)
    archive = args.install_dir / DISTRIBUTION
    previously_downloaded = args.install_dir / "distribution.zip"
    if not archive.exists() and previously_downloaded.exists() and sha(previously_downloaded) == CLI_SHA256:
        archive = previously_downloaded
    fetch(archive, CLI_URL, CLI_SHA256, offline=args.offline)
    with ZipFile(archive) as package:
        package.extractall(args.install_dir)
    for name in ("hp.json", "phenotype.hpoa"):
        source = args.releases / name
        if not source.is_file() or sha(source) != ASSETS[name][1]:
            raise ValueError(f"HPO 版本校验失败：{source}")
        target = args.data_dir / name
        if target.exists() and sha(target) == ASSETS[name][1]:
            continue
        target.unlink(missing_ok=True)
        shutil.copyfile(source, target)
    with ThreadPoolExecutor(max_workers=4) as pool:
        downloads = [pool.submit(fetch, args.data_dir / name, url, offline=args.offline)
                     for name, url in SUPPORT.items()]
        for operation in downloads:
            operation.result()
    manifest = {name: {"url": url[0] if isinstance(url, tuple) else url, "sha256": sha(args.data_dir / name)}
                for name, url in {**SUPPORT, **{key: ASSETS[key] for key in ("hp.json", "phenotype.hpoa")}}.items()}
    (args.data_dir / "resources.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    cli = args.install_dir / f"lirical-cli-{LIRICAL_VERSION}/lirical-cli-{LIRICAL_VERSION}.jar"
    print(f"XINFU_LIRICAL_JAR={cli.resolve()}")
    print(f"XINFU_LIRICAL_DATA={args.data_dir.resolve()}")


if __name__ == "__main__":
    main()
