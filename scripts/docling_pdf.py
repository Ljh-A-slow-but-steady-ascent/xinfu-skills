"""Offline born-digital PDF importer. Run in the isolated Docling environment."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import urlsplit

import pdfplumber
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import NativePdfPipelineOptions
from docling.document_converter import DocumentConverter, NativePdfFormatOption

CAPTION = re.compile(r"^(Figure|Fig\.|Table)\s*\d+[a-z]?\s*[.:]\s*", re.I)


def write_image(image, directory):
    buffer = BytesIO()
    image.convert("RGB").save(buffer, "WEBP", quality=90)
    data = buffer.getvalue()
    name = sha256(data).hexdigest() + ".webp"
    (directory / name).write_bytes(data)
    return name


def page_box(item, height):
    b = item.prov[0].bbox.to_top_left_origin(height)
    return [round(v, 2) for v in (b.l, b.t, b.r, b.b)]


def nearby_caption(lines, box, kind):
    candidates = [
        (i, row)
        for i, row in enumerate(lines)
        if CAPTION.match(row[0])
        and row[0].lower().startswith(kind)
        and row[1][2] > box[0]
        and row[1][0] < box[2]
    ]
    if not candidates:
        return ""
    i, (label, bounds) = min(
        candidates,
        key=lambda pair: min(abs(pair[1][1][1] - box[3]), abs(pair[1][1][3] - box[1])),
    )
    if min(abs(bounds[1] - box[3]), abs(bounds[3] - box[1])) > 85:
        return ""
    for line, following in lines[i + 1 : i + 7]:
        if (
            not -2 <= following[1] - bounds[3] <= 6
            or abs(following[0] - bounds[0]) > 12
            or CAPTION.match(line)
        ):
            break
        label += " " + line
        bounds = following
    return label


def parse(file, meta, root):
    started = time.monotonic()
    if (
        urlsplit(meta["source"]).scheme != "https"
        or not urlsplit(meta["source"]).hostname
    ):
        raise ValueError("请填写文献的 HTTPS 出版来源")
    checksum = sha256(file.read_bytes()).hexdigest()
    engine = {
        "docling": version("docling-slim"),
        "docling_parse": version("docling-parse"),
        "pdfplumber": version("pdfplumber"),
        "pipeline": "NativePdfPipeline",
        "format": 1,
    }
    digest = sha256(
        json.dumps([checksum, meta, engine], sort_keys=True).encode()
    ).hexdigest()
    target = root / digest
    if (target / "publication.json").is_file():
        return digest
    options = NativePdfPipelineOptions(images_scale=1.6, parser_threads=2)
    converter = DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={
            InputFormat.PDF: NativePdfFormatOption(pipeline_options=options)
        },
    )
    result = converter.convert(file, max_num_pages=150, max_file_size=32 * 1024**2)
    if result.status.value != "success":
        raise ValueError("Docling 未能完成所有页面")
    document = result.document
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp, pdfplumber.open(file) as pdf:
        bundle = Path(tmp) / "bundle"
        bundle.mkdir()
        shutil.copyfile(file, bundle / "original.pdf")
        records, pages = [], []
        doc_id = "PUB:" + digest
        for no, page in document.pages.items():
            size = page.size
            page_label = f"p{no}"

            def asset(name):
                return f"/v1/knowledge/public-assets/{digest}/{name}"

            preview = write_image(page.image.pil_image, bundle)
            pages.append(
                dict(
                    number=no,
                    width=size.width,
                    height=size.height,
                    preview=asset(preview),
                )
            )
            lines = [
                (x.text.strip(), page_box(x, size.height))
                for x in document.texts
                if x.prov[0].page_no == no and x.text.strip()
            ]

            def add(kind, section, content, box, **extra):
                key = f"{page_label}-{kind}-{len(records) + 1}"
                records.append(
                    dict(
                        id=doc_id + "#" + key,
                        document_id=doc_id,
                        title=meta["title"],
                        document_name=meta["title"],
                        file_key=doc_id,
                        organization=meta["author"],
                        year=meta["year"],
                        version=meta["year"],
                        page=str(no),
                        section=section,
                        content=content,
                        source=meta["source"],
                        chunk_index=len(records),
                        canonical_source=meta["source"] + "#" + key,
                        parser="docling",
                        source_kind="public_document",
                        authoritative=False,
                        modality=kind,
                        parent_block=page_label,
                        license=meta["license"],
                        pdf_page=no,
                        bbox=box,
                        **extra,
                    )
                )

            for pic in document.pictures:
                if pic.prov[0].page_no != no or not pic.image:
                    continue
                box = page_box(pic, size.height)
                if min(box[2] - box[0], box[3] - box[1]) < 25:
                    continue
                caption = (
                    nearby_caption(lines, box, "fig") or f"Page {no} · embedded figure"
                )
                img = write_image(pic.image.pil_image, bundle)
                add(
                    "image",
                    caption.split(". ", 1)[0],
                    caption,
                    box,
                    asset_url=asset(img),
                )

            for table in pdf.pages[no - 1].find_tables():
                rows = [
                    [" ".join((cell or "").split()) for cell in row]
                    for row in table.extract(x_tolerance=1)
                ]
                if len(rows) < 2 or sum(bool(c) for row in rows for c in row) < 4:
                    continue
                box = list(table.bbox)
                caption = nearby_caption(lines, box, "table")
                label = caption or f"Page {no} · table"
                add(
                    "table",
                    label.split(". ", 1)[0],
                    label + "\n" + "\n".join(" | ".join(r) for r in rows),
                    box,
                    table_rows=rows,
                )
            group = []

            def flush():
                if group:
                    boxes = [b for _, b in group]
                    box = [
                        min(b[0] for b in boxes),
                        min(b[1] for b in boxes),
                        max(b[2] for b in boxes),
                        max(b[3] for b in boxes),
                    ]
                    add("text", f"第 {no} 页", " ".join(t for t, _ in group), box)
                    group.clear()

            for line, box in lines:
                if box[1] < 35 or box[3] > size.height - 30:
                    continue
                if group and (
                    sum(len(t) + 1 for t, _ in group) + len(line) > 780
                    or box[1] - group[-1][1][3] > 18
                ):
                    flush()
                group.append((line, box))
            flush()
        if not any(x["modality"] == "text" for x in records):
            raise ValueError("PDF 缺少可索引的文字层")
        counts = dict(Counter(x["modality"] for x in records))
        manifest = dict(
            **meta,
            id=digest,
            sha256=checksum,
            bytes=file.stat().st_size,
            engine=engine,
            pages=pages,
            counts=counts,
            parsed_at=datetime.now(timezone.utc).isoformat(),
            seconds=round(time.monotonic() - started, 2),
        )
        for name, value in (("records", records), ("publication", manifest)):
            (bundle / (name + ".json")).write_text(
                json.dumps(value, ensure_ascii=False), encoding="utf8"
            )
        try:
            bundle.rename(target)
        except OSError:
            if not (target / "publication.json").is_file():
                raise
    return digest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf", type=Path)
    p.add_argument("metadata", type=Path)
    p.add_argument("destination", type=Path)
    args = p.parse_args()
    print(parse(args.pdf, json.loads(args.metadata.read_text()), args.destination))
