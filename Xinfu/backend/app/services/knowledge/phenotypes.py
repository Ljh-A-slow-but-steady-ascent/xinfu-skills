"""Clinician observations, Phenopacket snapshots and the LIRICAL CPU queue."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from math import isfinite, log2
from pathlib import Path
from statistics import median
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend.app.database.models import CasePhenotypeRecord, EncounterActivityRecord, PhenotypeRankingRecord
from backend.app.services.knowledge.linking import link_entities
from backend.app.services.knowledge.seed import QUESTIONS
from backend.app.services.knowledge.store import knowledge_store

logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lirical")
ALGORITHM = "LIRICAL"
LIRICAL_VERSION = "2.4.2"
TASK_TYPE = "phenotype_lirical"
HISTORY_FIELDS = {
    "chief_complaint": "主诉", "present_illness": "现病史", "examination": "查体",
    "morphology": "皮损形态", "distribution": "分布", "medical_history": "既往史",
}
SKIN_TERMS = {
    "HP:0000989": ("皮肤瘙痒", ("痒",)),
    "HP:0010783": ("红斑", ("红斑", "皮肤发红", "面部发红")),
    "HP:0000958": ("皮肤干燥", ("皮肤干燥",)),
    "HP:0200042": ("皮肤溃疡", ("皮肤溃疡", "皮损溃疡")),
    "HP:0200034": ("丘疹", ("丘疹",)),
}
HISTORY_PATTERNS = {
    "HP:0000992": re.compile(r"(?:日晒|日照|晒太阳|阳光).{0,24}(?:红斑|晒伤|灼痛|水疱)"),
    "HP:0003593": re.compile(r"出生后(?:[1-9]|1[01]|[一二三四五六七八九]|十[一]?)个?月"),
}
FREQUENCY_BANDS = {
    "obligate": ("hp:0040280", 1.0),
    "very frequent": ("hp:0040281", .895),
    "frequent": ("hp:0040282", .545),
    "occasional": ("hp:0040283", .17),
    "very rare": ("hp:0040284", .025),
    "excluded": ("hp:0040285", 0.0),
}
FREQUENCIES = {key: rate for name, (code, rate) in FREQUENCY_BANDS.items() for key in (name, code)}


def _frequency(value):
    name = value.partition("(")[0].strip().casefold()
    if name in FREQUENCIES:
        return FREQUENCIES[name]
    counts = re.fullmatch(r"(\d+)\s*/\s*(\d+)", name)
    if counts:
        affected, total = map(int, counts.groups())
        return affected / total if total and affected <= total else None
    percentage = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", name)
    if percentage and float(percentage[1]) <= 100:
        return float(percentage[1]) / 100
    return None


def _entropy(probability):
    if not 0 < probability < 1:
        return 0.0
    return -probability * log2(probability) - (1 - probability) * log2(1 - probability)


def _question_text(hpo, label):
    return QUESTIONS[hpo][3] if hpo in QUESTIONS else f"病史或查体中是否出现过「{label}」？"


class StaleRankingError(ValueError):
    pass


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _observation(row):
    return {key: getattr(row, key) for key in ("hpo_id", "status", "label", "source_type", "source_text",
                                                "evidence_id", "knowledge_version")}


def _job(row):
    if row is None:
        return None
    return {key: getattr(row, key) for key in ("job_id", "status", "snapshot", "task_type",
                                                "knowledge_version", "ranking_version", "error")} | {
        "result": json.loads(row.result_json) if row.status == "COMPLETED" else None,
    }


def _packet(case_id, observations, hpo_version):
    return {
        "id": case_id, "subject": {"id": case_id},
        "phenotypicFeatures": [
            {"type": {"id": feature["hpo_id"], "label": feature["label"]},
             "excluded": feature["status"] == "absent"}
            for feature in observations if feature["status"] != "pending"
        ],
        "metaData": {
            "created": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "createdBy": "Xinfu", "phenopacketSchemaVersion": "2.0.0",
            "resources": [{"id": "hp", "name": "Human Phenotype Ontology", "namespacePrefix": "HP",
                           "url": "https://hpo.jax.org/", "iriPrefix": "http://purl.obolibrary.org/obo/HP_",
                           "version": hpo_version}],
        },
    }


def _clinical(node):
    return node["kind"] == "phenotype" and not node["metadata"].get("deprecated") and (
        node["metadata"].get("clinical_feature") or node["metadata"].get("onset"))


def _run_lirical(packet, hpo_version):
    jar = os.getenv("XINFU_LIRICAL_JAR", "")
    data = os.getenv("XINFU_LIRICAL_DATA", "")
    if not Path(jar).is_file() or not data or not Path(data).is_dir():
        raise ValueError("LIRICAL 程序或数据目录尚未配置")
    with tempfile.TemporaryDirectory(prefix="xinfu-phenotype-") as directory:
        packet_path = Path(directory) / "case.json"
        packet_path.write_text(json.dumps(packet, ensure_ascii=False), encoding="utf-8")
        process = subprocess.run([
            os.getenv("XINFU_JAVA", "java"), "-Xmx4g", "-jar", str(Path(jar).resolve()),
            "phenopacket", "-p", str(packet_path), "-d", str(Path(data).resolve()),
            "--use-orphanet", "-f", "json", "-o", directory, "--parallelism=1",
        ], capture_output=True, text=True, timeout=180, check=False)
        path = Path(directory) / "lirical.json"
        if process.returncode or not path.is_file():
            message = next((line.split(" - ", 1)[-1] for line in reversed(process.stdout.splitlines()) if "ERROR" in line), "")
            logger.warning("LIRICAL exited with status %s", process.returncode)
            raise ValueError("LIRICAL 执行失败" + (f"：{message[:240]}" if message else "，请检查程序与数据目录"))
        output = json.loads(path.read_bytes())
    metadata = output["analysisMetadata"]
    if metadata["liricalVersion"] != LIRICAL_VERSION or hpo_version != metadata["hpoVersion"]:
        raise ValueError("LIRICAL 或 HPO 数据版本与病例快照不一致")
    if not output["analysisResults"]:
        raise ValueError("LIRICAL 未返回任何排序候选")
    return output


def _history_excerpts(patient):
    text = {**patient, **(patient.get("visit_note") or {})}
    return [(label, sentence.strip()) for field, label in HISTORY_FIELDS.items()
            for sentence in re.split(r"(?<=[。！？；!?;\n])", text.get(field) or "") if sentence.strip()]


def _history_suggestion(hpo_id, label, source):
    field, sentence = source
    return {"hpo_id": hpo_id, "label": label, "status": "pending", "source_type": "history",
            "source_text": sentence[:2000], "source_field": field, "excerpt_ref": _digest(sentence)}


class PhenotypeService:
    def __init__(self, repository):
        self.repository = repository

    def observations(self, case_id, *, db=None):
        if db is None:
            with self.repository.sessions() as session:
                return self.observations(case_id, db=session)
        rows = db.scalars(select(CasePhenotypeRecord).where(CasePhenotypeRecord.case_id == case_id)
                          .order_by(CasePhenotypeRecord.hpo_id)).all()
        return [_observation(row) for row in rows]

    def suggestions(self, case_id, *, proposed_id="", excerpt="", excerpt_ref=""):
        patient = self.repository.get_case_patient(case_id)
        if not patient:
            return []
        excerpts = _history_excerpts(patient)
        store = knowledge_store()
        existing = {item["hpo_id"] for item in self.observations(case_id)}
        if proposed_id:
            node = store.node(proposed_id)
            if not node or not _clinical(node) or node["id"] in existing:
                return []
            source = next(((field, sentence) for field, sentence in excerpts
                           if (excerpt and excerpt in sentence) or (excerpt_ref and _digest(sentence) == excerpt_ref)), None)
            return [_history_suggestion(node["id"], node["name"], source)] if source else []

        if not excerpts:
            return []
        version = store.stats()["version"]
        named_terms = {hpo_id: (label, (label, english, *aliases))
                       for hpo_id, (label, english, aliases, _) in QUESTIONS.items()} | SKIN_TERMS
        matches = {}
        for hpo_id, (label, words) in named_terms.items():
            pattern = HISTORY_PATTERNS.get(hpo_id)
            source = next(((field, sentence) for field, sentence in excerpts if any(
                word.casefold() in sentence.casefold() for word in words
            ) or (pattern and pattern.search(sentence))), None)
            if source and hpo_id not in existing:
                matches[hpo_id] = _history_suggestion(hpo_id, label, source)

        searchable = [sentence[:180] for _, sentence in excerpts[:24]]
        for hit in link_entities(store, searchable, [], version, limit=20, kind="phenotype"):
            hpo_id = hit["id"]
            if hpo_id not in existing and hpo_id not in matches:
                matches[hpo_id] = _history_suggestion(hpo_id, hit["name"], excerpts[hit["query_index"]])

        nodes = store.find_ids(matches, version, include_metadata=True)
        return [item for hpo_id, item in matches.items() if hpo_id != "HP:0000118"
                and hpo_id in nodes and _clinical(nodes[hpo_id])][:8]

    def starter_features(self, case_id):
        observations = self.observations(case_id)
        known = {item["hpo_id"]: item["status"] for item in observations}
        store = knowledge_store()
        version = store.stats()["version"]
        common = {hpo_id: SKIN_TERMS[hpo_id][0]
                  for hpo_id in ("HP:0000989", "HP:0010783", "HP:0000958", "HP:0200034")}
        common["HP:0008066"] = QUESTIONS["HP:0008066"][0]
        nodes = store.find_ids([*common, *known], version, include_metadata=True)
        if any(status != "pending" and hpo_id in nodes and not nodes[hpo_id]["metadata"].get("onset")
               for hpo_id, status in known.items()):
            return []
        return [{"hpo_id": hpo_id, "label": label, "source_type": "clinician"}
                for hpo_id, label in common.items() if hpo_id not in known and hpo_id in nodes and _clinical(nodes[hpo_id])]

    def confirm(self, case_id, hpo_id, status, user_id, *, source_text="", source_type="clinician",
                evidence_id="", ranking_job_id=None, validate=None, auto_rank=True):
        store = knowledge_store()
        version = store.stats()["version"]
        node = store.node(hpo_id, version)
        if node is None or not _clinical(node) or node["id"] == "HP:0000118":
            raise ValueError("请选择有效的 HPO 临床表型")
        if evidence_id and not store.evidence(evidence_id, version):
            raise ValueError("关联证据不存在")
        label = SKIN_TERMS[node["id"]][0] if node["id"] in SKIN_TERMS else node["name"]
        values = dict(case_id=case_id, hpo_id=node["id"], label=label, status=status,
                      source_text=source_text.strip(), source_type=source_type, evidence_id=evidence_id,
                      knowledge_version=version, updated_by=user_id)
        for attempt in range(2):
            try:
                with self.repository.sessions.begin() as db:
                    if validate is not None:
                        validate(db)
                    else:
                        self.repository.case_version(case_id, db=db, lock=True, owner=user_id)
                    if ranking_job_id:
                        snapshot = self._snapshot(case_id, db=db)[-1]
                        job = db.get(PhenotypeRankingRecord, ranking_job_id)
                        if not job or job.case_id != case_id or job.snapshot != snapshot or job.status != "COMPLETED":
                            raise StaleRankingError("候选排序已更新，请核对最新追问。")
                    previous = db.get(CasePhenotypeRecord, (case_id, node["id"]))
                    if source_type == "history":
                        saved = previous and previous.source_type == "history" and previous.source_text == source_text
                        patient = self.repository.get_case_patient(case_id, db=db)
                        if not saved and not (source_text and patient and any(
                            source_text in sentence for _, sentence in _history_excerpts(patient)
                        )):
                            raise StaleRankingError("病历原句已更新，请核对最新推荐。")
                    before = previous.status if previous else None
                    db.merge(CasePhenotypeRecord(**values))
                    if before != status:
                        change = {"hpo_id": node["id"], "label": label, "before": before, "after": status,
                                  "knowledge_version": version, "source": source_type, "evidence_id": evidence_id}
                        db.add(EncounterActivityRecord(activity_id=uuid4().hex, case_id=case_id, kind="phenotype",
                                                      payload_json=json.dumps(change, ensure_ascii=False)))
                break
            except IntegrityError:
                if attempt:
                    raise
        state = self.state(case_id)
        if auto_rank and state["rank_ready"]:
            self.start(case_id)
        return self.state(case_id)

    def _snapshot(self, case_id, *, db=None):
        store = knowledge_store()
        stats = store.stats()
        hpo_version = stats.get("sources", {}).get("HPO", {}).get("version")
        observations = self.observations(case_id, db=db)
        confirmed = [item for item in observations if item["status"] != "pending"]
        usable = []
        for item in confirmed:
            node = store.node(item["hpo_id"], stats["version"])
            if node and _clinical(node) and not node["metadata"].get("onset"):
                usable.append(item)
        return stats["version"], hpo_version, observations, confirmed, usable, _digest(
            [case_id, self.repository.case_version(case_id, db=db), stats["version"], LIRICAL_VERSION, confirmed])

    def state(self, case_id):
        version, hpo, observations, confirmed, usable, snapshot = self._snapshot(case_id)
        with self.repository.sessions() as db:
            row = db.get(PhenotypeRankingRecord, "LIR-" + snapshot[:32])
        return {"case_id": case_id, "knowledge_version": version, "snapshot": snapshot,
                "observations": observations, "phenopacket": _packet(case_id, confirmed, hpo or "示例"),
                "rank_ready": bool(usable and hpo),
                "rank_prompt": "核对一项临床表型后开始排序。" if not usable else
                               "导入完整 HPO 版本后即可排序。" if not hpo else "",
                "job": _job(row)}

    def start(self, case_id, *, retry=False):
        version, hpo, _, _, usable, snapshot = self._snapshot(case_id)
        if not usable or not hpo:
            raise ValueError("请先核对一项临床表型，并导入排序数据")
        job_id = "LIR-" + snapshot[:32]
        with self.repository.sessions.begin() as db:
            row = db.get(PhenotypeRankingRecord, job_id)
            if row is not None and row.status != "SUPERSEDED" and (row.status != "FAILED" or not retry):
                return _job(row)
            if row is not None:
                db.execute(update(PhenotypeRankingRecord).where(PhenotypeRankingRecord.job_id == job_id,
                           PhenotypeRankingRecord.status.in_(["FAILED", "SUPERSEDED"])).values(status="QUEUED", error=""))
        if row is None:
            payload = {"phenopacket": _packet(case_id, usable, hpo), "observations": usable, "hpo_version": hpo}
            try:
                with self.repository.sessions.begin() as db:
                    db.add(PhenotypeRankingRecord(job_id=job_id, case_id=case_id, snapshot=snapshot,
                        knowledge_version=version, ranking_version=LIRICAL_VERSION,
                        input_json=json.dumps(payload, ensure_ascii=False), status="QUEUED"))
            except IntegrityError:
                return self.get_job(case_id, job_id)
        _executor.submit(self._execute, job_id)
        return self.get_job(case_id, job_id)

    def get_job(self, case_id, job_id):
        with self.repository.sessions() as db:
            row = db.get(PhenotypeRankingRecord, job_id)
            return _job(row) if row and row.case_id == case_id else None

    def resume(self):
        with self.repository.sessions.begin() as db:
            db.execute(update(PhenotypeRankingRecord).where(PhenotypeRankingRecord.status == "RUNNING")
                       .values(status="FAILED", error="排序进程已重启，请重试"))
            ids = db.scalars(select(PhenotypeRankingRecord.job_id).where(PhenotypeRankingRecord.status == "QUEUED")).all()
        for id in ids:
            _executor.submit(self._execute, id)

    def _execute(self, job_id):
        with self.repository.sessions.begin() as db:
            result = db.execute(update(PhenotypeRankingRecord).where(PhenotypeRankingRecord.job_id == job_id,
                               PhenotypeRankingRecord.status == "QUEUED").values(status="RUNNING"))
            if result.rowcount != 1:
                return
            row = db.get(PhenotypeRankingRecord, job_id)
            data = json.loads(row.input_json)
        try:
            if self._snapshot(row.case_id)[-1] != row.snapshot:
                result, status, error = {}, "SUPERSEDED", ""
            else:
                ranked = _run_lirical(data["phenopacket"], data["hpo_version"])
                result, status, error = self._summarize(row.knowledge_version, ranked, data["observations"]), "COMPLETED", ""
        except subprocess.TimeoutExpired:
            result, status, error = {}, "FAILED", "排序超过等待时限，请重试"
        except Exception as exc:
            logger.exception("Phenotype ranking failed: %s", job_id)
            result, status, error = {}, "FAILED", str(exc)[:300] if isinstance(exc, ValueError) else "排序结果读取失败，请重试"
        with self.repository.sessions.begin() as db:
            db.execute(update(PhenotypeRankingRecord).where(PhenotypeRankingRecord.job_id == job_id,
                PhenotypeRankingRecord.status == "RUNNING").values(
                    status=status, result_json=json.dumps(result, ensure_ascii=False), error=error))

    def _summarize(self, version, output, observations):
        store = knowledge_store()
        ranked = sorted(output["analysisResults"], key=lambda item: -item["posttestProbability"])
        names = store.find_ids([item["diseaseId"] for item in ranked], version)
        overall, skin = [], []
        labels = {item["hpo_id"]: item["label"] for item in observations}
        for index, item in enumerate(ranked, start=1):
            id = item["diseaseId"]
            node = names.get(id, {})
            relevant = node.get("scope") in {"skin", "rare_skin", "skin_related"}
            if index > 10 and (not relevant or len(skin) >= 10):
                continue
            factors = []
            for key in ("observedPhenotypicFeatures", "excludedPhenotypicFeatures"):
                for feature in item.get(key, []):
                    factors.append({"hpo_id": feature["query"], "label": labels.get(feature["query"], feature["query"]),
                        "likelihood_ratio": feature["lr"], "match": feature.get("match"),
                        "status": "absent" if key == "excludedPhenotypicFeatures" else "present"})
            candidate = {"id": id, "name": node.get("name", id), "rank": index,
                         "score": item["posttestProbability"], "factors": factors}
            if index <= 10:
                overall.append(candidate)
            if relevant and len(skin) < 10:
                skin.append(candidate)
        return {"algorithm": ALGORITHM, "algorithm_version": LIRICAL_VERSION, "knowledge_version": version,
                "hpo_version": output["analysisMetadata"]["hpoVersion"], "evaluated_diseases": len(ranked),
                "candidates": overall, "skin_candidates": skin, "observations": observations}

    def questions(self, case_id):
        """Choose binary observations with the biggest expected reduction in uncertainty."""
        state = self.state(case_id)
        job = state["job"]
        if not job or job["status"] != "COMPLETED":
            return []
        result = job["result"]
        candidates = result.get("skin_candidates", [])
        if len(candidates) < 2:
            candidates = result.get("candidates", [])
        candidates = {item["id"]: item for item in candidates[:10]
                      if isfinite(item["score"]) and item["score"] > 0}
        if len(candidates) < 2:
            return []
        version = job["knowledge_version"]
        known = {item["hpo_id"] for item in state["observations"] if item["status"] != "pending"}
        store = knowledge_store()
        options = {}
        for edge in store.phenotype_annotations(list(candidates), version):
            hpo = edge["object"]
            if hpo in known or hpo == "HP:0000118":
                continue
            frequency = edge["metadata"].get("frequency") or ""
            excluded = edge["relation"] == "specified_absence"
            rate = 0.0 if excluded else _frequency(frequency)
            if rate is not None:
                options.setdefault(hpo, {}).setdefault(edge["subject"], []).append(
                    (rate, edge["evidence_id"], excluded))
        entities = store.find_ids([hpo for hpo, notes in options.items() if len(notes) >= 2],
                                  version, include_metadata=True)
        total = sum(item["score"] for item in candidates.values())
        questions = []
        for hpo, node in entities.items():
            if not _clinical(node) or node["metadata"].get("onset"):
                continue
            rates, evidence = {}, {}
            for disease, notes in options[hpo].items():
                values = {note[0] for note in notes}
                if max(values) > 0 and any(note[2] for note in notes):
                    continue
                # Duplicate annotations are not independent patient cohorts.
                rates[disease] = median(values)
                evidence[disease] = min(notes, key=lambda note: (abs(note[0] - rates[disease]), note[1]))[1]
            if len(rates) < 2:
                continue
            covered = sum(candidates[disease]["score"] for disease in rates)
            weights = {disease: candidates[disease]["score"] / covered for disease in rates}
            mean = sum(weights[disease] * rate for disease, rate in rates.items())
            # Unannotated candidates contribute no distinction. Discount by posterior coverage.
            gain = covered / total * (_entropy(mean) - sum(weights[disease] * _entropy(rate)
                                                           for disease, rate in rates.items()))
            if gain <= 1e-12:
                continue
            label = node["name"]
            leading = max(rates, key=lambda disease: (weights[disease] * abs(rates[disease] - mean), disease))
            questions.append({
                "hpo_id": hpo, "label": label, "question": f"病史或查体中是否出现过「{label}」？",
                "information_gain": gain, "frequency_coverage": covered / total,
                "ranking_job_id": job["job_id"], "knowledge_version": version,
                "basis": {candidates[disease]["name"]: f"{rate:.1%}" for disease, rate in rates.items()},
                "evidence_id": evidence[leading],
            })
        return sorted(questions, key=lambda item: (
            -item["information_gain"], -item["frequency_coverage"], item["hpo_id"]))[:2]

    def disease_checklist(self, case_id, entity_id):
        """Read a selected disease's own clinical observations without scoring candidates."""
        known = {item["hpo_id"] for item in self.observations(case_id) if item["status"] != "pending"}
        graph = knowledge_store().graph(entity_id, kind="phenotype", relation="has_phenotype", limit=60)
        if not graph:
            return []
        nodes = {item["id"]: item for item in graph["nodes"]}
        questions = {}
        for edge in graph["edges"]:
            hpo = edge["object"]
            node = nodes.get(hpo)
            if hpo in known or edge["subject"] != graph["center"]["id"] or not node or not _clinical(node):
                continue
            label = node["name"]
            questions.setdefault(hpo, {"hpo_id": hpo, "label": label, "question": _question_text(hpo, label),
                                       "evidence_id": edge["evidence_id"]})
        return list(questions.values())[:2]
