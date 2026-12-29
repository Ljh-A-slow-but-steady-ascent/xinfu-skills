"""Clinical services behind the dsh bundle. Tool arguments never carry authority."""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from time import monotonic
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy import select

from backend.app.database.models import EncounterMaterialRecord
from backend.app.harness.schemas import PendingAction
from backend.app.services import rare_disease_service
from backend.app.services.knowledge import agentic_evidence
from backend.app.services.privacy.egress import EgressRequest, sanitize_for_storage, sanitize_text

logger = logging.getLogger(__name__)
BUNDLE = Path(__file__).resolve().parents[3] / "deploy/dsh/xinfu-clinical"
TOOLS = {
    name: spec for plugin in json.loads((BUNDLE / "plugins.json").read_text()).values()
    for name, spec in plugin["tools"].items()
}
MODES = {"image_only", "image_text", "text_only", "zero_shot"}


EVIDENCE_TOOLS = {
    "public": {"xinfu_evidence"},
    "case": {"xinfu_case", "xinfu_evidence"},
}


def decision_purpose(arguments):
    if not isinstance(arguments, dict) or not isinstance(arguments.get("purpose"), str):
        return ""
    cleaned, _ = sanitize_text(" ".join(arguments["purpose"].split())[:160])
    return cleaned


def case_token(services, case_id, user_id, *, db=None, lock=False):
    repo = services.repository
    if db is None:
        with repo.sessions() as db:
            return case_token(services, case_id, user_id, db=db)
    version = repo.case_version(case_id, db=db, owner=user_id, lock=lock)
    payload = json.dumps([version, services.phenotypes.observations(case_id, db=db)], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


class ClinicalTools:
    def __init__(self, runtime, request, previous):
        self.runtime = runtime
        self.services = runtime.services
        self.repo = runtime.repository
        self.request = request
        self.case_id = request.case_id
        self.user_id = request.user_id
        self.package = previous.get("package")
        self.citations = {item["id"]: item for item in previous.get("citations", [])}
        self.related = previous.get("related", [])
        self.case_clues = None
        self.evidence_case_version = previous.get("evidence_case_version")
        self.public_evidence = None
        self.phenotype_sources = {}
        self.pending = None
        self.calls = []
        self.assistant_facts = {}
        self.assistant_sources = []
        self.handlers = {
            "xinfu_case": self.case, "xinfu_visual": self.visual, "xinfu_evidence": self.evidence,
            "xinfu_phenotype": self.phenotype,
        }

    def invoke(self, tool, arguments, call_id):
        spec = TOOLS.get(tool)
        if not spec or not isinstance(arguments, dict):
            return {"status": "invalid_input", "data": {}}
        started = monotonic()
        purpose = decision_purpose(arguments)
        basis_id = arguments.get("basis_id")
        basis = None
        if isinstance(basis_id, str) and len(basis_id) <= 190:
            basis = self.citations.get(basis_id) or self.phenotype_sources.get(basis_id)
        inputs = {name: value for name, value in arguments.items() if name not in {"purpose", "basis_id"}}
        try:
            allowed = EVIDENCE_TOOLS.get(self.request.evidence_intent)
            if self.request.case_assistant:
                allowed = {"xinfu_case", "xinfu_evidence"}
            if allowed is not None and tool not in allowed:
                raise PermissionError("工具超出本次就诊授权范围")
            if any(key not in spec["parameters"] or not isinstance(value, str) or len(value) > 160
                   for key, value in inputs.items()):
                raise ValueError("无效的工具输入")
            if self.case_id:
                case_token(self.services, self.case_id, self.user_id)
            status, data = self.handlers[tool](**inputs)
        except (KeyError, PermissionError):
            status, data = "forbidden", {}
        except (ValueError, TypeError):
            status, data = "invalid_input", {}
        except TimeoutError:
            status, data = "timeout", {}
        except FileNotFoundError:
            logger.warning("Missing local service dependency for %s on %s", tool, self.request.run_id)
            status, data = "not_available", {}
        except Exception:
            logger.exception("Clinical tool failed: %s on %s", tool, self.request.run_id)
            status, data = "unavailable", {}
        result = {"status": status, "data": data}
        trace = {
            "tool": tool, "call_id": call_id, "latency_ms": round((monotonic() - started) * 1000),
            "decision": {"purpose": purpose, "basis": (
                {key: basis[key] for key in ("id", "title", "workbench_url")} if basis else None
            )},
            "input": {"arguments": sanitize_for_storage(inputs),
                      "case_id": self.case_id, "package_id": (self.package or {}).get("package_id"),
                      "mode": self.request.task_mode},
            "result": result,
        }
        self.calls.append(trace)
        self.repo.add_agent_event(
            self.request.run_id, event_type="tool", node=tool,
            message="插件执行完成" if status == "ok" else "插件状态 · " + status, payload=trace,
        )
        return result

    def case(self, section=""):
        if not self.case_id:
            return "ok", {"linked": False}
        case = self.repo.get_case(self.case_id)
        state = self.services.phenotypes.state(self.case_id)
        with self.repo.sessions() as db:
            version = case_token(self.services, self.case_id, self.user_id, db=db)
            observations = self.services.phenotypes.observations(self.case_id, db=db)
            has_image = bool(case.local_image_path or db.scalar(select(EncounterMaterialRecord.material_id).where(
                EncounterMaterialRecord.case_id == self.case_id, EncounterMaterialRecord.kind == "photo",
            ).limit(1)))
        confirmed = [{key: item[key] for key in ("hpo_id", "label", "status")}
                     for item in observations if item["status"] in {"present", "absent"}]
        if self.request.evidence_intent == "case" or self.request.case_assistant:
            self.case_clues = confirmed
            self.evidence_case_version = version
        data = {
            "linked": True, "has_image": has_image,
            "case_version": version,
            "observations": confirmed,
            "ranking": self._ranking(state),
        }
        if self.request.case_assistant:
            from backend.app.services.encounter_assistant import agent_local_lookup

            if section in {"", "identity", "note", "measurements", "materials", "phenotypes", "overview", "reports"}:
                answer, sources = agent_local_lookup(
                    self.services, self.case_id, self.user_id,
                    self.request.conversation_id.removeprefix("assistant-case:"), self.request.message, section,
                )
                if answer:
                    self.assistant_facts[section] = (answer, sources)
                    data["local_result_displayed_in_workbench"] = True
            runs = self.repo.clinical_agent_runs(self.user_id, self.case_id, include_assistant=False)
            package = next((run["state"]["package"] for run in runs if run["status"] == "COMPLETED"
                            and (run["state"].get("package") or {}).get("top_predictions")), {})
            data["photo_candidates"] = [
                {key: item[key] for key in ("entity_id", "label", "score") if key in item}
                for item in package.get("top_predictions", [])[:4]
            ]
            self.package = package or None
        return "ok", data

    def visual(self):
        if self.package and self.package.get("package_id") and not self.request.recompute_visual:
            return "ok", self.package
        image = self.request.image_bytes
        if image is None and self.case_id and self.request.task_mode != "text_only":
            case = self.repo.get_case(self.case_id)
            if case.local_image_path:
                image = self.services.cases.get_local_image_path(self.case_id).read_bytes()
        text = self.request.message
        if self.request.task_mode in {"image_text", "text_only"} and not text:
            return "not_available", {}
        if self.request.task_mode != "text_only" and not image:
            return "not_available", {}
        visual = rare_disease_service.infer_visual(
            image=image, filename="clinical-image", text=text if self.request.task_mode != "image_only" else "",
            mode=self.request.task_mode, timeout=110,
        )
        self.package = {
            key: visual.get(key) for key in ("candidate_set", "mode", "task", "prediction_mode",
                                            "top_predictions", "model_version", "input_modality")
        }
        self.package.update(package_id=f"PKG_{self.request.run_id}", provenance="live_inference")
        return "ok", self.package

    def evidence(self, query=""):
        intent = self.request.evidence_intent
        if intent and self.public_evidence is not None:
            return "ok", {"citation_ids": list(self.citations), "retrieval": self.public_evidence["retrieval"]}
        ids = list(self.request.evidence_entities)
        if intent == "case":
            if self.case_clues is None:
                return "case_required", {}
            present = [item for item in self.case_clues if item["status"] == "present"]
            if not present:
                return "not_available", {}
            ids = list(dict.fromkeys([*(item["hpo_id"] for item in present), *ids]))[:6]
            query = " ".join(item["label"] for item in present[:6])
        elif intent == "public":
            query = self.request.message
        elif self.request.case_assistant and not query.strip():
            present = [item for item in self.case_clues or [] if item["status"] == "present"]
            ids = [item["hpo_id"] for item in present[:6]]
            ids.extend(item["entity_id"] for item in (self.package or {}).get("top_predictions", [])[:2]
                       if item.get("entity_id"))
            query = " ".join(item["label"] for item in present[:6])
        else:
            predictions = (self.package or {}).get("top_predictions", [])
            ids.extend(item["entity_id"] for item in predictions[:3] if item.get("entity_id"))
        query = self.services.knowledge._safe_query(query.strip(), self.case_id)
        if not ids and not query:
            return "invalid_input", {}
        options = {}
        if intent:
            query = self.runtime.guard.enforce(EgressRequest(
                channel="llm", destination="lightrag-evidence", payload=query,
                case_id=self.case_id, tool_name="xinfu_evidence",
            )).sanitized_payload
            feed = self.runtime.assistant_feeds.get(self.request.run_id)
            options = {"use_keywords": True, "generate": True,
                       "on_delta": feed.append_evidence if feed else None}
        result, citations, related = agentic_evidence.search(self.services.knowledge.retriever, query, ids, **options)
        self.public_evidence = result
        if intent:
            self.citations.clear()
        self.citations.update({item["id"]: item for item in citations})
        self.related = related
        # The workbench displays the native answer and original citations directly.
        if intent:
            return "ok", {"citation_ids": [item["id"] for item in citations], "retrieval": result["retrieval"]}
        return "ok", {"citations": citations, "related": related, "retrieval": result["retrieval"]}

    @staticmethod
    def _ranking(state):
        job = state["job"]
        if not job:
            return None
        result = job.get("result") or {}
        return {"job_id": job["job_id"], "status": job["status"],
                "candidates": [{"id": item["id"], "label": item["name"], "rank": item["rank"]}
                               for item in (result.get("skin_candidates") or result.get("candidates") or [])[:5]]}

    def _prepare(self, kind, title, summary, preview, version):
        self.pending = PendingAction(
            action_id=uuid4().hex, kind=kind, title=title, summary=summary,
            preview={**preview, "case_version": version},
        )
        return {"pending": True}

    def phenotype(self, entity_id="", hpo_id=""):
        if not self.case_id:
            return "case_required", {}
        service = self.services.phenotypes
        version = case_token(self.services, self.case_id, self.user_id)
        entities = list(dict.fromkeys(
            [entity_id, *[item["subject_id"] for item in self.related],
             *[item.get("entity_id") for item in (self.package or {}).get("top_predictions", [])[:2]]]
        ))
        state = service.state(self.case_id)
        questions = service.questions(self.case_id)
        if not state["job"]:
            for entity in filter(None, entities[:4]):
                questions.extend(service.disease_checklist(self.case_id, entity))
        by_id = {}
        for item in questions:
            by_id.setdefault(item["hpo_id"], {key: item[key] for key in
                                             ("hpo_id", "label", "question", "evidence_id")})
        data = {"suggestions": list(by_id.values())[:5], "ranking": self._ranking(state)}
        for suggestion in data["suggestions"]:
            source_id = suggestion["evidence_id"]
            if source_id:
                link = urlencode({"evidence": source_id, "version": state["knowledge_version"]})
                self.phenotype_sources[source_id] = {
                    "id": source_id, "title": suggestion["label"], "workbench_url": "/#knowledge?" + link,
                }
        if hpo_id:
            if self.pending:
                return "approval_pending", data
            selected = by_id.get(hpo_id)
            if not selected:
                return "invalid_input", data
            data.update(self._prepare("CONFIRM_PHENOTYPE", "核对临床表型", selected["question"], selected, version))
        return "ok", data
