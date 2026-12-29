from __future__ import annotations

import tempfile
from pathlib import Path

from backend.app.services.knowledge.candidates import candidate_metadata
from backend.app.services.vision_worker import worker


def _run_worker(image: bytes | None, filename: str, text: str, mode: str, top_k: int, timeout: float) -> dict:
    temp_path: Path | None = None
    try:
        if image is not None:
            suffix = Path(filename or "lesion.png").suffix.lower() or ".png"
            with tempfile.NamedTemporaryFile(prefix="rare-lesion-", suffix=suffix, delete=False) as handle:
                handle.write(image)
                temp_path = Path(handle.name)
        return worker.predict(temp_path, {"chief_complaint": text}, mode=mode, top_k=top_k, timeout=timeout)
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


def infer_visual(*, image: bytes | None, filename: str, text: str, mode: str, top_k: int = 5, timeout: float = 300) -> dict:
    if mode in {"image_only", "image_text", "zero_shot"} and image is None:
        raise ValueError("该模式需要上传图片")
    if mode == "text_only" and not text.strip():
        raise ValueError("仅文本模式需要输入病例描述")
    raw = _run_worker(image, filename, text, mode, top_k, timeout)
    return {
        **candidate_metadata(raw, mode),
        "model": raw.get("model_name") or ("DermFM-Zero-Open" if mode == "zero_shot" else "local_multimodal_classifier"),
        "checkpoint": raw.get("checkpoint"),
        "input_modality": raw.get("input_modality"),
    }


def replay_public_bcc() -> dict:
    """Return explicitly labelled recorded scores for the public PAD example."""
    import csv
    import json

    from backend.app.services.knowledge.candidates import PAD_LABELS, PAD_SET

    root = Path(__file__).resolve().parents[3]
    with (root / "artifacts/training/pad_multimodal/image_text/predictions.csv").open(encoding="utf-8") as handle:
        row = next(item for item in csv.DictReader(handle) if item["image_path"].endswith("PAT_645_1223_124.png"))
    manifest = json.loads((root / "models/manifest.json").read_text(encoding="utf-8"))
    version = next(model["revision"] for model in manifest["models"] if model["id"] == "adapters")
    predictions = sorted(
        [{"raw_label": label, "label": data[0], "score": float(row["prob_" + label])}
         for label, data in PAD_LABELS.items()], key=lambda item: -item["score"])[:5]
    return {
        "package_id": "DEMO-PAD-B", "created_at": "2026-11-01T00:00:00Z", "fixture": True,
        "text": row["prompt"], "image_preview": "/review/cases/case-b.png",
        "input_modality": "clinical_image+structured_text",
        **candidate_metadata({"candidate_set": PAD_SET, "prediction_mode": "supervised_multimodal_pad",
                              "top_predictions": predictions, "model_version": version + ":image_text"}, "image_text"),
    }
