"""Install selected xf-* skills from this folder using only the Python standard library."""
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "skills"


def fingerprint(directory):
    result = {}
    for entry in sorted(directory.rglob("*")):
        path = entry.relative_to(directory)
        if "__pycache__" in path.parts or entry.name in {".DS_Store", "Thumbs.db"}:
            continue
        if entry.is_symlink():
            raise ValueError(f"技能目录中有链接，无法按原样迁移 {entry}")
        if entry.is_file():
            result[path.as_posix()] = hashlib.sha256(entry.read_bytes()).hexdigest()
    return result


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    parser.add_argument("--dest", type=Path, default=home / "skills", help="目标 skills 目录")
    parser.add_argument("--only", nargs="+", help="只处理指定技能，如 xf-studio xf-backend")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="仅列出可用技能")
    mode.add_argument("--check", action="store_true", help="只比较安装目录和分发包")
    args = parser.parse_args()
    dest = args.dest.expanduser().resolve()
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    available = manifest["skills"]
    if not available:
        raise ValueError("分发包缺少技能")
    names = sorted(set(args.only or available))
    pending = []
    conflicts = []
    for name in names:
        if name not in available or not name.startswith("xf-") or Path(name).name != name:
            raise ValueError(f"未知技能 {name}")
        src, target = SOURCE / name, dest / name
        expected = available[name]
        if src.is_symlink() or "SKILL.md" not in expected or fingerprint(src) != expected:
            raise ValueError(f"分发包文件缺失或变动，请核对 {name}")
        if args.list:
            print(name)
        elif target.is_symlink() or (target.exists() and not target.is_dir()):
            conflicts.append(name)
        elif not target.exists():
            pending.append(name)
        elif fingerprint(target) != expected:
            conflicts.append(name)
    if args.list:
        return 0
    print(f"目标 {dest}")
    if conflicts:
        print("同名目录有差异，已保留原文件。可用 --dest 选择另一目录。", *conflicts, file=sys.stderr)
        return 1
    if args.check:
        if pending:
            print("尚未安装", *pending, file=sys.stderr)
            return 1
        print(f"{len(names)} 个技能与分发包一致。")
        return 0
    if pending:
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest, prefix=".xf-stage-") as work:
            for name in pending:
                staged = Path(work) / name
                shutil.copytree(SOURCE / name, staged,
                                ignore=shutil.ignore_patterns("__pycache__", ".DS_Store", "Thumbs.db"))
                if fingerprint(staged) != available[name]:
                    raise ValueError(f"{name} 复制校验失败")
            for name in pending:
                target = dest / name
                if target.exists() or target.is_symlink():
                    raise ValueError(f"{name} 已被其他任务写入，请重新执行")
                (Path(work) / name).rename(target)
    print(f"新安装 {len(pending)} 个，已一致 {len(names) - len(pending)} 个。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
