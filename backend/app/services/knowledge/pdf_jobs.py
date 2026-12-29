"""Persistent progress for operator-initiated public PDF releases."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from backend.app.services.knowledge.public_documents import PUBLIC

ROOT = Path(__file__).resolve().parents[4]
JOBS = PUBLIC.parent / "pdf_jobs"


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")
    temp.replace(path)


def run(folder):
    from backend.app.services.knowledge.retrieval import build_index
    from backend.app.services.knowledge.store import knowledge_store

    status = folder / "status.json"

    def update(stage, **extra):
        save(status, {"id": folder.name, "stage": stage, **extra})

    try:
        with (JOBS / "publish.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            update("parsing")
            python = os.environ.get(
                "XINFU_DOCLING_PYTHON", str(ROOT / ".local/docling/bin/python")
            )
            result = subprocess.run(
                [
                    python,
                    str(ROOT / "scripts/docling_pdf.py"),
                    str(folder / "input.pdf"),
                    str(folder / "metadata.json"),
                    str(PUBLIC),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=600,
                env={**os.environ, "HF_HUB_OFFLINE": "1"},
            )
            digest = result.stdout.strip().splitlines()[-1]
            if not (PUBLIC / digest / "publication.json").is_file():
                raise ValueError("解析结果未生成")
            update("indexing", publication=digest)
            release = build_index(
                knowledge_store(), literature=PUBLIC.parent / "literature"
            )
            update("published", publication=digest, version=release["version"])
    except Exception as exc:
        update(
            "failed",
            error="解析器未能处理此 PDF，请检查文字层和页数。"
            if isinstance(exc, subprocess.CalledProcessError)
            else "发布未完成，请检查本机解析环境和检索服务。",
        )
        raise
    finally:
        (folder / "input.pdf").unlink(missing_ok=True)


def submit(data, metadata):
    folder = JOBS / uuid4().hex
    folder.mkdir(parents=True, mode=0o700)
    (folder / "input.pdf").write_bytes(data)
    save(folder / "metadata.json", metadata)
    save(folder / "status.json", {"id": folder.name, "stage": "queued"})
    try:
        with (folder / "worker.log").open("w") as log:
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "backend.app.services.knowledge.pdf_jobs",
                    folder.name,
                ],
                cwd=ROOT,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
    except OSError:
        (folder / "input.pdf").unlink(missing_ok=True)
        save(
            folder / "status.json",
            {"id": folder.name, "stage": "failed", "error": "本地任务无法启动"},
        )
        raise
    return {"id": folder.name, "stage": "queued"}


if __name__ == "__main__":
    run(JOBS / sys.argv[1])
