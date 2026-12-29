"""Map versioned model labels to the corresponding knowledge entries."""

from __future__ import annotations

PAD_SET = "pad_clinical_multimodal_v1"
ZERO_SET = "rare_dermatology_zero_shot_v1"
PAD_LABELS = {
    "NEV": ("nevus", "色素痣", "nevus"),
    "BCC": ("basal cell carcinoma", "基底细胞癌", "bcc"),
    "ACK": ("actinic keratosis", "日光性角化病", "ak"),
    "SEK": ("seborrheic keratosis", "脂溢性角化病", "sk"),
    "SCC": ("squamous cell carcinoma", "皮肤鳞状细胞癌", "scc"),
    "MEL": ("melanoma", "黑色素瘤", "melanoma"),
}
HAM_LABELS = {
    "nv": ("黑素细胞痣", ["nevus"]),
    "bcc": ("基底细胞癌", ["bcc"]),
    "akiec": ("日光性角化病与上皮内癌", ["ak", "bowen"]),
    "bkl": ("良性角化性病变", ["sk", "solar-lentigo", "lichenoid-keratosis"]),
    "df": ("皮肤纤维瘤", ["dermatofibroma"]),
    "mel": ("黑色素瘤", ["melanoma"]),
    "vasc": ("血管性病变", ["vascular"]),
}
ZERO_LABELS = {
    "cutaneous mastocytosis": "皮肤肥大细胞增生症",
    "dermatomyositis": "皮肌炎",
    "porphyria cutanea tarda": "迟发性皮肤卟啉症",
    "pityriasis rubra pilaris": "毛发红糠疹",
    "epidermolysis bullosa": "大疱性表皮松解症",
    "pemphigus vulgaris": "寻常型天疱疮",
    "bullous pemphigoid": "大疱性类天疱疮",
    "calciphylaxis": "钙化防御",
    "cutaneous sarcoidosis": "皮肤结节病",
    "lichen sclerosus": "硬化性苔藓",
}


def zero_id(label: str) -> str:
    return "DX:" + label.replace(" ", "-")


def candidate_metadata(raw: dict, mode: str) -> dict:
    identity = (mode, raw.get("candidate_set"), raw.get("prediction_mode"))
    if identity == ("zero_shot", ZERO_SET, "zero_shot_clip_cosine"):
        task = "description_matching"
    elif mode in {"image_only", "text_only", "image_text"} and identity[1:] == (PAD_SET, "supervised_multimodal_pad"):
        task = "lesion_classification"
    else:
        task = None
    predictions = []
    for prediction in raw.get("top_predictions", []):
        item = dict(prediction)
        if task == "lesion_classification" and item.get("raw_label") in PAD_LABELS:
            item["entity_id"] = "DX:" + PAD_LABELS[item["raw_label"]][2]
            item["label_entity_id"] = "PAD-UFES-20:v1:" + item["raw_label"]
        elif task == "description_matching" and item.get("label_en") in ZERO_LABELS:
            item["entity_id"] = zero_id(item["label_en"])
            item["raw_label"] = item["label_en"]
        predictions.append(item)
    return {
        "mode": mode, "candidate_set": raw.get("candidate_set"), "prediction_mode": raw.get("prediction_mode"),
        "task": task, "model_version": raw.get("model_version"), "top_predictions": predictions,
    }
