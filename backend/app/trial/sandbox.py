"""A private filesystem and PID namespace for the regular Xinfu HTTP application."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

from sqlalchemy.engine import URL

from .provision import PORT


def start_command(project, service, root, space, port, user, password, native_password):
    if not shutil.which("bwrap"):
        raise RuntimeError("bubblewrap is required for trial workers")
    gpu_slot = root / "vision.lock"
    gpu_slot.touch(mode=0o600, exist_ok=True)
    seed = root / "seed"
    data = space / "data"
    knowledge = data / "knowledge"
    shutil.copytree(seed / "lightrag", knowledge / "lightrag")
    shutil.copytree(seed / "public_documents", knowledge / "public_documents")
    for profile in ("xinfu-clinical", "xinfu-general"):
        # Only native profile configuration and its package. Never copy a user's sessions or locks.
        source = service / "data/dsh/profiles" / profile
        dest = data / "dsh/profiles" / profile
        dest.mkdir(parents=True)
        for name in ("cordis.yml", "cordis.patch.yml", "package.json"):
            shutil.copyfile(source / name, dest / name)
        shutil.copytree(service / "deploy/dsh/xinfu-clinical", dest / "node_modules/xinfu-clinical-bundle")
    (space / "home").mkdir()
    web = Path(sys.prefix)
    binary = web / "bin/python"
    dsn = URL.create("postgresql+psycopg", username=user, password=password, database=user,
                     query={"host": "/run/xinfu-postgres", "port": str(PORT)}).render_as_string(hide_password=False)
    # Inherit only the model and library configuration used by these features.
    keys = {"DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "XINFU_DSH_MODEL_URL", "XINFU_DSH_ALLOW_OFFICIAL",
            "XINFU_DSH_MODEL", "XINFU_DSH_DEEP_MODEL", "XINFU_AGENT_RUNTIME", "XINFU_AGENTIC_RAG",
            "XINFU_LIGHTRAG_RETRIEVAL", "XINFU_LIGHTRAG_RERANK_URL", "XINFU_LIGHTRAG_RERANK_MODEL",
            "XINFU_LIGHTRAG_RERANK_TOKEN", "XINFU_LIGHTRAG_RERANK_MIN_SCORE", "XINFU_LIGHTRAG_EMBED_URL",
            "XINFU_LIGHTRAG_ALLOW_OFFICIAL", "XINFU_LIGHTRAG_ALLOW_PUBLIC_INGEST",
            "XINFU_PUBLIC_INGEST_SHA256", "XINFU_NETWORK_MODE", "DERMAGUARD_CHAT_PROVIDER", "DERMAGUARD_RAG_ADVANCED"}
    for role in ("QUERY", "KEYWORDS", "EXTRACT", "VLM"):
        keys.update(f"XINFU_{role}_LLM_{suffix}" for suffix in ("URL", "MODEL", "TOKEN"))
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update({
        "HOME": "/home/visitor", "LANG": "C.UTF-8", "PATH": f"{web}/bin:/usr/bin:/bin",
        "PYTHONPATH": "/work", "PYTHONDONTWRITEBYTECODE": "1",
        "XINFU_VISION_REQUEST_LOCK": "/run/xinfu-vision.lock", "XINFU_TRIAL_WORKER": "1", "XINFU_TRIAL_ENABLED": "0", "DERMAGUARD_AUTH_DISABLED": "0",
        "DERMAGUARD_DATABASE_URL": dsn, "XINFU_KNOWLEDGE_DSN": dsn,
        "XINFU_ADMIN_USERNAME": "visitor", "XINFU_ADMIN_PASSWORD": native_password, "XINFU_ADMIN_NAME": "体验医生",
        "XINFU_DSH_HOME": "/work/data/dsh", "XINFU_VISION_PRELOAD": "0", "XINFU_ENCOUNTER_SIM": "0",
        "XINFU_LIGHTRAG_PUBLISH_ROOT": "/work/data/knowledge/lightrag",
        "XINFU_LIGHTRAG_ROOT": "/work/data/knowledge/lightrag",
        "XINFU_PUBLIC_DOCUMENTS_ROOT": "/work/data/knowledge/public_documents",
        "XINFU_DOCLING_PYTHON": "/opt/docling/bin/python", "DERMAGUARD_VISION_PYTHON": "/opt/vision/bin/python",
        "DERMAGUARD_RAG_PYTHON": "/opt/embeddings/bin/python", "XINFU_JAVA": "/opt/java/bin/java",
        "XINFU_ENV_BIN": str(web / "bin"), "XINFU_LIRICAL_DATA": "/opt/lirical-data",
        "XINFU_LIRICAL_JAR": "/opt/lirical/lirical-cli-2.4.2.jar",
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "1",
    })
    cmd = ["bwrap", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--hostname", "xinfu-trial",
           "--cap-drop", "ALL", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
           "--ro-bind", "/usr", "/usr", "--ro-bind", "/sys", "/sys"]
    for directory in ("bin", "lib", "lib64", "sbin"):
        path = Path("/") / directory
        if path.is_symlink():
            cmd.extend(["--symlink", os.readlink(path), str(path)])
        elif path.exists():
            cmd.extend(["--ro-bind", str(path), str(path)])
    for name in ("hosts", "resolv.conf", "nsswitch.conf", "ld.so.cache", "ssl", "fonts", "localtime", "passwd", "group"):
        path = Path("/etc") / name
        if path.exists():
            cmd.extend(["--ro-bind", str(path.resolve()), str(path)])
    for device in Path("/dev").glob("nvidia*"):
        cmd.extend(["--dev-bind", str(device), str(device)])
    cmd.extend(["--bind", str(data), "/work/data", "--bind", str(space / "home"), "/home/visitor",
                "--ro-bind", str(root / "socket"), "/run/xinfu-postgres",
                "--ro-bind", str(gpu_slot), "/run/xinfu-vision.lock"])
    readonly = {
        web: str(web), Path(sys.base_prefix): str(Path(sys.base_prefix)),
        project / ".local/docling": "/opt/docling", project / ".local/dermfm-zero": "/opt/vision",
        project / ".local/embedding": "/opt/embeddings",
        # The CLI manifest loads its dependencies from the adjacent lib directory.
        project / ".local/lirical/lirical-cli-2.4.2": "/opt/lirical",
        project / ".local/sys/usr/lib/jvm/java-21-openjdk-amd64": "/opt/java",
        project / "data/knowledge/lirical-2025-11-24": "/opt/lirical-data",
        # The pinned data directory links these files via ../releases.
        project / "data/knowledge/releases/hp.json": "/opt/releases/hp.json",
        project / "data/knowledge/releases/phenotype.hpoa": "/opt/releases/phenotype.hpoa",
        project / ".local/encounter-tools/root/usr": "/work/.local/encounter-tools/root/usr",
        project / "artifacts/training/pad_replay": "/work/artifacts/training/pad_replay",
        service / "artifacts/training/pad_multimodal": "/work/artifacts/training/pad_multimodal",
        project / "data/pad_ufes20/images": "/work/data/pad_ufes20/images",
    }
    # A managed Python venv can link to a stable alias for its base interpreter.
    home_line = next(line for line in (web / "pyvenv.cfg").read_text().splitlines() if line.startswith("home = "))
    interpreter = Path(home_line.split(" = ", 1)[1]).parent
    readonly[interpreter] = str(interpreter)
    readonly[project / "scripts/runtime_env.sh"] = "/work/scripts/runtime_env.sh"
    for name in ("backend/app", "backend/__init__.py", "backend/config.yaml", "models/manifest.json",
                 "pad_multimodal", "scripts/docling_pdf.py", "scripts/run_mcp_server.sh", "deploy/dsh",
                 "third_party/DermFM-Zero/multimodal_finetune", "third_party/DermFM-Zero/src", "weights"):
        readonly[service / name] = "/work/" + name
    java_config = project / ".local/sys/etc/java-21-openjdk"
    # Extracted Debian JVM files use both package-absolute and system symlinks.
    cmd.extend(["--ro-bind", str(java_config), "/etc/java-21-openjdk",
                "--ro-bind", str(java_config), str(java_config)])
    for name in ("literature", "medlineplus"):
        readonly[project / "data/knowledge" / name] = "/work/data/knowledge/" + name
    for src, dest in readonly.items():
        if not src.exists():
            raise FileNotFoundError(src)
        cmd.extend(["--ro-bind", str(src.resolve()), dest])
    cmd += ["--chdir", "/work", "--", str(binary), "-m", "uvicorn", "backend.app.main:app", "--host",
            "127.0.0.1", "--port", str(port), "--no-access-log"]
    return cmd, env
