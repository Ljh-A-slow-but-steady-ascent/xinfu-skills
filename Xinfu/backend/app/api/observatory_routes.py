"""Playback of the deployed PAD training record and published sample images."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from starlette.responses import Response

from backend.app.auth import require_user


router = APIRouter(prefix="/v1/observatory", dependencies=[Depends(require_user)])

ROOT = Path(__file__).resolve().parents[3]
PAD_REPLAY_DIR = ROOT / "artifacts" / "training" / "pad_replay"
PAD_IMAGES = ROOT / "data" / "pad_ufes20" / "images"
PAD_CLASSES = {
    "NEV": "色素痣",
    "BCC": "基底细胞癌",
    "ACK": "日光性角化",
    "SEK": "脂溢性角化",
    "SCC": "鳞状细胞癌",
    "MEL": "黑色素瘤",
}


@router.get("/pad/replay")
def pad_replay() -> dict[str, Any]:
    path = PAD_REPLAY_DIR / "image_text" / "validation_replay.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="训练记录不存在")
    recording = json.loads(path.read_text(encoding="utf-8"))
    return {**recording, "class_names": list(PAD_CLASSES), "class_names_cn": PAD_CLASSES}


@router.get("/pad/image/{img_id}")
def pad_image(img_id: str, thumbnail: bool = False) -> Response:
    """提供原始病灶图像及其缩略图。"""
    target = _pad_path(img_id)
    if not thumbnail:
        return FileResponse(target)
    with Image.open(target) as image:
        image.thumbnail((360, 360), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=79, optimize=True)
    return Response(buffer.getvalue(), media_type="image/jpeg")


def _pad_path(img_id: str) -> Path:
    safe = Path(img_id).name
    if safe != img_id or not safe.lower().endswith((".png", ".jpg", ".jpeg")):
        raise HTTPException(status_code=400, detail="非法的图片标识")
    target = (PAD_IMAGES / safe).resolve()
    if target.parent != PAD_IMAGES.resolve() or not target.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    return target
