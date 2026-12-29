"""Local-only original page rendering and line extraction for clinical scans."""
from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / ".local/encounter-tools/root/usr"


def ocr_command():
    return os.getenv("XINFU_TESSERACT") or shutil.which("tesseract") or str(TOOLS / "bin/tesseract")


def _environment():
    env = os.environ.copy()
    lib = TOOLS / "lib/x86_64-linux-gnu"
    data = TOOLS / "share/tesseract-ocr/5/tessdata"
    if lib.is_dir() and ocr_command() == str(TOOLS / "bin/tesseract"):
        env["LD_LIBRARY_PATH"] = str(lib)
    if data.is_dir():
        env.setdefault("TESSDATA_PREFIX", str(data))
    return env


def page_count(content, media_type):
    if media_type != "application/pdf":
        return 1
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "source.pdf"
        path.write_bytes(content)
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, check=True, timeout=8).stdout
    match = re.search(r"^Pages:\s*(\d+)", info, re.M)
    if not match:
        raise ValueError("无法读取扫描件页数")
    return int(match[1])


def render_page(content, media_type, page):
    if media_type == "application/pdf":
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.pdf"
            path.write_bytes(content)
            output = Path(tmp) / "page"
            subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                            "-scale-to", "1800", "-png", str(path), str(output)],
                           capture_output=True, check=True, timeout=15)
            return output.with_suffix(".png").read_bytes()
    if page != 1:
        raise KeyError("原页不存在")
    with Image.open(io.BytesIO(content)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((1800, 1800))
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


def extract(content, media_type):
    command = ocr_command()
    env = _environment()
    count = page_count(content, media_type)
    if not 1 <= count <= 12:
        raise ValueError("请选择 1–12 页的扫描件")
    version = subprocess.run([command, "--version"], capture_output=True, text=True,
                             check=True, timeout=5, env=env).stdout.splitlines()[0]
    lang = os.getenv("XINFU_OCR_LANG", "eng+chi_sim" if (TOOLS / "share/tesseract-ocr/5/tessdata/chi_sim.traineddata").exists() else "eng")
    lines = []
    for page in range(1, count + 1):
        raw = render_page(content, media_type, page)
        with Image.open(io.BytesIO(raw)) as image:
            width, height = image.size
        result = subprocess.run([command, "stdin", "stdout", "-l", lang, "--psm", "6", "tsv"],
                                input=raw, capture_output=True, check=True, timeout=22, env=env)
        groups = {}
        for row in csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t"):
            word = (row.get("text") or "").strip()
            if not word or row.get("level") != "5":
                continue
            key = (row["block_num"], row["par_num"], row["line_num"])
            left, top, w, h = [int(row[key]) for key in ("left", "top", "width", "height")]
            groups.setdefault(key, []).append((word, left, top, left+w, top+h))
        for words in groups.values():
            box = [min(word[1] for word in words) / width, min(word[2] for word in words) / height,
                   max(word[3] for word in words) / width, max(word[4] for word in words) / height]
            lines.append({"id": f"p{page}-l{len(lines)+1}", "page": page,
                          "text": " ".join(word[0] for word in words), "bbox": [round(v, 5) for v in box]})
    return {"version": version, "language": lang, "pages": count, "lines": lines[:200]}


def simulated_scan():
    image = Image.new("RGB", (1300, 720), "#fcfbf6")
    pen = ImageDraw.Draw(image)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 31)
    pen.text((84, 75), "SIMULATED REFERRAL NOTE", fill="#202b2a", font=font)
    pen.line((84, 140, 1190, 140), fill="#728582", width=2)
    for y, value in enumerate((
        "A small lesion was noticed on the left cheek three months ago.",
        "The patient reports redness after short sun exposure.",
        "No prior lesion treatment was recorded in this referral.",
    ), start=2):
        pen.text((84, y*88), value, fill="#202b2a", font=font)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
