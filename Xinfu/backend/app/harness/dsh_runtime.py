"""FastAPI adapter for the pinned DeepSeek Harness SDK."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Lock, Thread, Timer
from uuid import uuid4

from sqlalchemy import select

from backend.app.database.models import AgentRunRecord
from backend.app.harness.dsh_events import clinical_event
from backend.app.harness.dsh_plugins import ClinicalTools, MODES, case_token
from backend.app.harness.dsh_reasoning import AssistantFeed
from backend.app.harness.schemas import HarnessResponse
from backend.app.services import rare_disease_service
from backend.app.services.privacy.egress import EgressRequest, sanitize_for_storage
from backend.app.services.privacy.network import hospital_endpoint, hospital_mode

logger = logging.getLogger(__name__)
HOME = Path(__file__).resolve().parents[3] / "data/dsh"
PROFILE = "xinfu-clinical"
GENERAL_PROFILE = "xinfu-general"
BUNDLE = HOME.parents[1] / "deploy/dsh" / PROFILE
WORKFLOWS = json.loads((BUNDLE / "workflows.json").read_text(encoding="utf-8"))
OFFICIAL_MESSAGES_ENDPOINT = "https://api.deepseek.com/anthropic"


@dataclass
class ClinicalRequest:
    run_id: str
    user_id: int
    case_id: str | None
    message: str
    task_mode: str
    image_bytes: bytes | None
    recompute_visual: bool
    evidence_entities: tuple[str, ...] = ()
    evidence_intent: str = ""
    general_chat: bool = False
    conversation_id: str = ""
    case_assistant: bool = False


@contextmanager
def tool_bridge(tools):
    """Give one dsh process a loopback-only capability for its authenticated run."""
    secret = token_urlsafe(32)
    gate = Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if self.path != "/tool" or not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + secret,
            ):
                self.send_error(404)
                return
            try:
                self.connection.settimeout(5)
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError("invalid body size")
                body = json.loads(self.rfile.read(size))
                with gate:
                    result = tools.invoke(body["tool"], body["arguments"], str(body["call_id"])[:200])
                data = json.dumps(result, ensure_ascii=False).encode()
            except (KeyError, TypeError, ValueError, TimeoutError):
                self.send_error(400)
                return
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield {"XINFU_DSH_BRIDGE_URL": f"http://127.0.0.1:{server.server_port}/tool",
                   "XINFU_DSH_BRIDGE_TOKEN": secret}
        finally:
            server.shutdown()
            thread.join()


class DeepSeekClinicalRuntime:
    def __init__(self, services, guard):
        self.services = services
        self.repository = services.repository
        self.guard = guard
        self.assistant_feeds: dict[str, AssistantFeed] = {}

    @staticmethod
    def model_for(reasoning_mode):
        deep = reasoning_mode == "deep"
        return os.getenv("XINFU_DSH_DEEP_MODEL" if deep else "XINFU_DSH_MODEL") or (
            "deepseek-v4-pro" if deep else "deepseek-flash"
        )

    @staticmethod
    def model_endpoint():
        endpoint = os.getenv("XINFU_DSH_MODEL_URL") or os.getenv("DEEPSEEK_BASE_URL")
        endpoint = (endpoint or OFFICIAL_MESSAGES_ENDPOINT).rstrip("/")
        if endpoint == OFFICIAL_MESSAGES_ENDPOINT and os.getenv("XINFU_DSH_ALLOW_OFFICIAL") == "1":
            return endpoint
        if hospital_mode():
            return hospital_endpoint(endpoint)
        return endpoint

    def case_lookup_models(self):
        if not os.getenv("DEEPSEEK_API_KEY"):
            return {}
        try:
            self.model_endpoint()
        except (PermissionError, ValueError):
            return {}
        return {"dsh-default": self.model_for("standard"), "dsh-reasoning": self.model_for("deep")}

    def create_run(self, *, user_id, case_id, message, reasoning_mode="standard", public_thread=None, assistant_thread=None):
        if case_id:
            self.repository.case_version(case_id, owner=user_id)
        run_id = "DSH_" + uuid4().hex
        profile = GENERAL_PROFILE if public_thread else PROFILE
        state = {"profile": profile, "reasoning_mode": reasoning_mode}
        if public_thread:
            state.update(general_chat=True, conversation_id=public_thread,
                         public_question=sanitize_for_storage(message), model=self.model_for(reasoning_mode))
        if assistant_thread:
            state.update(case_assistant=True, conversation_id=assistant_thread, model=self.model_for(reasoning_mode),
                         assistant_question=message)
        self.repository.create_agent_run(
            run_id=run_id, user_id=user_id, case_id=case_id,
            status="RUNNING", current_node="dsh", state=state,
        )
        self.repository.add_agent_event(
            run_id, event_type="started", node="dsh",
            message="已开始对话" if public_thread else "已启动病例工作流", payload={"profile": profile},
        )
        return self.response(run_id)

    def response(self, run_id, message="正在处理病例工作流。"):
        run = self.repository.get_agent_run(run_id)
        state = run["state"]
        result = state.get("last_result", {})
        feed = self.assistant_feeds.get(run_id)
        live = feed.snapshot() if feed and run["status"] == "RUNNING" else None
        return HarnessResponse(
            run_id=run_id, status=run["status"], current_node=run["current_node"], case_id=run["case_id"],
            version=run["version"], pending_action=run["pending_action"] or None,
            message=state.get("message") or message, result=result, events=self.repository.list_agent_events(run_id),
            assistant_text=live.text if live else "",
            reasoning=live.reasoning if live else state.get("reasoning", []),
        )

    def _owned(self, run_id, user_id):
        run = self.repository.get_agent_run(run_id)
        if not run or run["user_id"] != user_id or not run_id.startswith("DSH_"):
            raise KeyError("执行记录不存在")
        if run["case_id"]:
            self.repository.case_version(run["case_id"], owner=user_id)
        return run

    def _package(self, package_id, user_id, case_id):
        if package_id == "DEMO-PAD-B" and os.getenv("XINFU_DEMO") == "1":
            replay = rare_disease_service.replay_public_bcc()
            return {key: value for key, value in replay.items() if key not in {"text", "image_preview"}} | {
                "provenance": "public_score_replay",
            }
        if not package_id.startswith("PKG_DSH_"):
            raise KeyError("证据包不存在")
        run = self._owned(package_id.removeprefix("PKG_"), user_id)
        if run["case_id"] and case_id != run["case_id"]:
            raise KeyError("证据包不属于当前病例")
        package = run["state"].get("package") or {}
        if package.get("package_id") != package_id:
            raise KeyError("证据包不存在")
        return package

    def _previous(self, run, conversation, *, general_chat=False):
        for other in self.repository.clinical_agent_runs(run["user_id"], run["case_id"], conversation_id=conversation):
            if other["run_id"] == run["run_id"]:
                continue
            state = other["state"]
            if conversation and state.get("conversation_id") == conversation and bool(state.get("general_chat")) == general_chat:
                if (general_chat or state.get("case_assistant")) and other["status"] != "COMPLETED":
                    continue
                if other["status"] == "RUNNING":
                    raise ValueError("同一会话正在执行，请稍后提交")
                if state.get("sdk_session_id"):
                    return state
        return {}

    def public_history(self, user_id, conversation, *, include_profile=False):
        from backend.app.services.encounter_assistant import general_conversation

        base = general_conversation(self.repository, user_id, conversation.removeprefix("assistant-public:"))
        turns = []
        for run in self.repository.clinical_agent_runs(user_id, None, conversation_id=conversation):
            state = run["state"]
            if not state.get("general_chat") or state.get("conversation_id") != conversation or not state.get("public_question"):
                continue
            if run["status"] not in {"COMPLETED", "RUNNING"}:
                continue
            turns.append({"id": run["run_id"], "created_at": run["created_at"], "status": run["status"],
                          "question": state["public_question"], "model": state.get("model"),
                          "answer": (state.get("last_result") or {}).get("chat", {}).get("response", ""), "sources": [],
                          "profile": state.get("profile")})
        history = [*base, *reversed(turns)]
        if include_profile:
            return history
        return [{key: value for key, value in turn.items() if key != "profile"} for turn in history]

    async def execute(self, **kwargs):
        return await asyncio.to_thread(self._execute, **kwargs)

    def _execute(
        self, *, run_id, user_id, case_id, message, model, detail_level, reasoning_mode="standard",
        image_bytes=None,
        conversation_id=None, task_mode=None, package_id=None,
        evidence_entities=(), evidence_intent="", evidence_photo_id=None,
        general_chat=False, case_assistant=False,
    ):
        run = self._owned(run_id, user_id)
        if run["case_id"] != case_id or run["status"] != "RUNNING":
            raise ValueError("执行状态已变化")
        conversation = (conversation_id or run_id)[:128]
        profile = GENERAL_PROFILE if general_chat else PROFILE
        state = {**run["state"], "conversation_id": conversation, "general_chat": general_chat, "profile": profile}
        if general_chat and (case_id or image_bytes or task_mode or package_id or evidence_intent):
            return self._finish(run_id, state, "FAILED", "请通过病例入口处理就诊资料。")
        if image_bytes is not None and len(image_bytes) > 10 * 1024 * 1024:
            return self._finish(run_id, state, "FAILED", "图片不能超过 10 MB。")
        if task_mode and task_mode not in MODES:
            return self._finish(run_id, state, "FAILED", "推理模式不受支持。")
        try:
            with self._claim_session(run, conversation):
                if general_chat:
                    from backend.app.services.encounter_assistant import general_conversation

                    general_conversation(self.repository, user_id, conversation.removeprefix("assistant-public:"))
                previous = self._previous(run, conversation, general_chat=general_chat)
                if case_assistant:
                    previous = {key: previous[key] for key in ("sdk_session_id", "sdk_route", "profile")
                                if key in previous}
                package = self._package(package_id, user_id, case_id) if package_id else previous.get("package")
                recompute = bool(image_bytes or task_mode)
                request = ClinicalRequest(
                    run_id, user_id, case_id, message.strip(),
                    task_mode or (package or {}).get("mode") or ("image_text" if message.strip() else "image_only"),
                    image_bytes, recompute, tuple(evidence_entities), evidence_intent, general_chat, conversation, case_assistant,
                )
                tools = ClinicalTools(self, request, {**previous, "package": package})
                if package_id and package != previous.get("package"):
                    tools.citations.clear()
                    tools.related = []
                if recompute:
                    tools.citations.clear()
                    tools.related = []
                route = f"{self.model_for(reasoning_mode)}:{reasoning_mode}"
                same_profile = previous.get("profile") == profile
                session_id = previous.get("sdk_session_id") if same_profile and previous.get("sdk_route") == route else None
                with self._assistant_capture(run_id, state=state):
                    result = self._run_sdk(request, tools, session_id, reasoning_mode)
                state.update(sdk_session_id=result.session_id, sdk_route=route, finish_reason=result.finish_reason,
                             model=self.model_for(reasoning_mode))
                state.update(package=tools.package, citations=list(tools.citations.values())[:12], related=tools.related)
                if tools.public_evidence:
                    state["public_evidence"] = tools.public_evidence
                if evidence_entities or previous.get("evidence_entities"):
                    state["evidence_entities"] = list(evidence_entities or previous["evidence_entities"])
                if tools.evidence_case_version:
                    state["evidence_case_version"] = tools.evidence_case_version
                if evidence_photo_id:
                    state["evidence_photo_id"] = evidence_photo_id
                if evidence_intent in {"public", "case"} and not tools.public_evidence:
                    return self._finish(run_id, state, "FAILED", "未取得本次检索结果。")
                fresh = tools.calls
                response = result.final_response or ("这次未生成回答，请重试。" if general_chat else "病例工作流已完成。")
                if tools.pending:
                    response = tools.pending.title
                elif evidence_intent or (tools.package and tools.citations and not case_assistant):
                    response = f"已查到 {len(tools.related)} 条候选关系和 {len(state['citations'])} 条引用来源。"
                if recompute and not any(c["tool"] == "xinfu_visual" and c["result"]["status"] == "ok" for c in fresh):
                    state["failure"] = "visual_unavailable"
                    return self._finish(run_id, state, "FAILED", "本地图像分析未完成，请检查视觉服务后重试。")
                if (recompute or package_id) and not any(c["tool"] == "xinfu_evidence" and c["result"]["status"] == "ok" for c in fresh):
                    state["failure"] = "evidence_unavailable"
                    return self._finish(run_id, state, "FAILED", "证据查询未完成。")
                if result.finish_reason not in (None, "completed"):
                    state["failure"] = result.finish_reason
                    return self._finish(run_id, state, "FAILED",
                                        "这次未生成完整回答，请重试。" if general_chat else "病例工作流未完成。")
                if case_assistant:
                    from backend.app.services.encounter_assistant import save_agent_reply

                    response = save_agent_reply(self.services, request, response, tools, self.model_for(reasoning_mode))
                    state["assistant_sources"] = tools.assistant_sources
                return self._finish(run_id, state, "WAITING_CONFIRM" if tools.pending else "COMPLETED",
                                    response, tools.pending.model_dump() if tools.pending else None)
        except (KeyError, ValueError) as exc:
            return self._finish(run_id, state, "FAILED", str(exc))
        except Exception:
            logger.exception("DeepSeek Harness run failed: %s", run_id)
            state["failure"] = "dsh_unavailable"
            return self._finish(run_id, state, "FAILED",
                                "模型连接暂不可用，请重试。" if general_chat else "病例工作流暂不可用，请检查模型连接。")
        finally:
            self.assistant_feeds.pop(run_id, None)

    @contextmanager
    def _claim_session(self, run, conversation):
        # A session can have one active SDK process. flock also spans Uvicorn workers.
        import fcntl

        root = self._home() / "run-locks"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = hashlib.sha256(f"{run['user_id']}:{run['case_id']}:{conversation}".encode()).hexdigest()
        with (root / key).open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("同一会话正在执行，请稍后提交") from exc
            yield

    @contextmanager
    def _assistant_capture(self, run_id, *, state):
        with TemporaryDirectory(prefix="xinfu-dsh-assistant-") as directory:
            feed = AssistantFeed(Path(directory) / "frames.ndjson")
            self.assistant_feeds[run_id] = feed
            try:
                yield
            finally:
                state["reasoning"] = [block.model_dump() for block in feed.snapshot(settled=True).reasoning]

    @staticmethod
    def _home():
        return Path(os.getenv("XINFU_DSH_HOME", str(HOME))).resolve()

    @contextmanager
    def _sdk_session(self, model, effort, max_tokens, env, *, deadline_seconds=185, profile=PROFILE):
        from deepseek_harness import DeepSeekHarness

        home = self._home()
        if not os.getenv("DEEPSEEK_API_KEY"):
            raise RuntimeError("DeepSeek API key is missing")
        sdk = DeepSeekHarness(
            profile=profile, dsh_home=str(home), cwd=str(home), base_url=self.model_endpoint(),
            provider="deepseek-official", model=model, reasoning_effort=effort, max_tokens=max_tokens,
            request_timeout_seconds=20, env={**env, "DSH_TELEMETRY_DISABLED": "1"},
        )
        closed = Lock()

        def close():
            with closed:
                sdk.close()

        deadline = Timer(deadline_seconds, close)
        deadline.daemon = True
        try:
            deadline.start()
            yield sdk
        finally:
            deadline.cancel()
            close()

    def _run_sdk(self, request, tools, previous_session, reasoning_mode):
        if request.general_chat:
            guarded = self.guard.enforce(EgressRequest(
                channel="llm", destination=GENERAL_PROFILE, payload=request.message,
            )).sanitized_payload
            env = {"XINFU_DSH_BRIDGE_URL": "", "XINFU_DSH_BRIDGE_TOKEN": ""}
            if feed := self.assistant_feeds.get(request.run_id):
                env["XINFU_DSH_ASSISTANT_FILE"] = str(feed.path)
                env["XINFU_DSH_INCLUDE_REASONING"] = "0"
            deep = reasoning_mode == "deep"
            with self._sdk_session(self.model_for(reasoning_mode), "high" if deep else "off",
                                   6000 if deep else 2500, env, deadline_seconds=60, profile=GENERAL_PROFILE) as sdk:
                session = sdk.resume_session(previous_session) if previous_session else sdk.start_session()
                prompt = guarded
                if not previous_session:
                    previous = [turn for turn in self.public_history(request.user_id, request.conversation_id, include_profile=True)
                                if turn["status"] == "COMPLETED"][-4:]
                    if previous:
                        history = []
                        for turn in previous:
                            item = {"question": turn["question"][:450]}
                            # Earlier runs inherited the clinical profile. Their replies remain
                            # visible but are omitted when rebuilding the new model's context.
                            if turn.get("profile") == GENERAL_PROFILE:
                                item["answer"] = turn["answer"][:700]
                            history.append(item)
                        prompt = "此前这条对话的上下文：" + json.dumps(sanitize_for_storage(history), ensure_ascii=False)
                        prompt += "\n\n用户本轮问题：" + guarded
                return session.run(prompt)
        if request.case_assistant:
            from backend.app.services.encounter_assistant import agent_prompt

            chat = agent_prompt(self.repository, request.case_id, request.user_id,
                                request.conversation_id.removeprefix("assistant-case:"), request.message)
            if previous_session:
                chat.pop("previous", None)
            guarded = self.guard.enforce(EgressRequest(channel="llm", destination=PROFILE, payload=chat)).sanitized_payload
            flags = [
                "你是皮肤科病例助手。用自然、直接的中文回答医生。简单问题直接回答，遇到省略或代词先结合本对话上下文理解。",
                "问本次或此前就诊的实际记录时调用 xinfu_case。section 可选 identity、note、measurements、materials、"
                "phenotypes、overview 或 reports；综合追问可以省略 section。工具的本地记录会直接出现在答案中。只查记录时用「已读取病例记录。」作答。有额外解释时直接给出解释。"
                "需要解释医学依据或核对出处时调用 xinfu_evidence；日常常识和简单计算直接回答。",
                "病例线索和公开医学知识分别表述。优先引用检索到的原文，不编造来源。依据不足时先回答能确认的部分。",
                "对话内容如下，按 question 回答，previous 是本对话前文：\n" + json.dumps(guarded, ensure_ascii=False),
            ]
        else:
            flags = self._workflow_prompt(request, tools)
        with tool_bridge(tools) as env:
            if request.case_assistant:
                env["XINFU_DSH_CASE_ASSISTANT"] = "1"
            feed = self.assistant_feeds.get(request.run_id)
            if feed and not request.evidence_intent:
                env["XINFU_DSH_ASSISTANT_FILE"] = str(feed.path)
                env["XINFU_DSH_INCLUDE_REASONING"] = "1" if reasoning_mode == "deep" and not request.case_assistant else "0"
            deep = reasoning_mode == "deep"
            with self._sdk_session(self.model_for(reasoning_mode), "high" if deep else "off",
                                   6000 if deep else 2500, env,
                                   deadline_seconds=90 if request.case_assistant else 185) as sdk:
                session = sdk.resume_session(previous_session) if previous_session else sdk.start_session()
                def record(notification):
                    event = clinical_event(notification, session.id)
                    if event:
                        self.repository.add_agent_event(
                            request.run_id, event_type="dsh_session", node=event["type"],
                            message="DeepSeek Harness", payload=event,
                        )

                return session.run("\n".join(flags), on_notification=record)

    def _workflow_prompt(self, request, tools):
        # Patient narrative stays with Python services. The hosted model sees task
        # intent, public knowledge, and structured observations only.
        flags = [WORKFLOWS["encounter-review"]["instruction"]] if request.case_id else ["当前是未关联病例的只读查询。"]
        if request.recompute_visual:
            flags.append(WORKFLOWS["lesion-analysis"]["instruction"])
        elif tools.package:
            flags.append("已选择证据包，调用 xinfu_evidence 查阅来源。")
        message = request.message
        if request.evidence_intent == "public":
            public_query = self.guard.enforce(EgressRequest(
                channel="llm", destination=PROFILE, payload=message,
            )).sanitized_payload
            flags.append("医生点击查找依据，请直接调用 xinfu_evidence 查找原文。"
                         f"检索目标：{public_query or '选中的条目'} {' '.join(request.evidence_entities)}")
        if request.evidence_intent == "case":
            flags.append(WORKFLOWS["case-evidence"]["instruction"])
        if request.evidence_intent:
            flags.append("完成证据工具调用后以「依据已整理」结束。工作台会直接显示 LightRAG 生成的综述和引用。")
        if any(term in message for term in ("表型", "核对", "排序")):
            flags.append(WORKFLOWS["phenotype-review"]["instruction"])
        is_clinical = request.case_id or request.recompute_visual or tools.package
        if not is_clinical and not request.evidence_intent:
            safe_text = self.guard.enforce(EgressRequest(
                channel="llm", destination=PROFILE, payload=message[:1000],
            )).sanitized_payload
            flags.append("医生的公开医学问题：" + safe_text)
        return flags

    def _finish(self, run_id, state, status, message, pending=None, result=None):
        node = {"FAILED": "failed", "COMPLETED": "completed", "WAITING_CONFIRM": "confirm_agent_action",
                "CANCELLED": "cancelled"}[status]
        state["message"] = message
        state["last_result"] = result or {
            "kind": "chat", "chat": {"response": message, "sources": state.get("assistant_sources", [])},
            "clinical": {key: state.get(key) for key in ("package", "citations", "related", "model", "public_evidence")},
        }
        self.repository.add_agent_event(run_id, event_type="status", node=node, message=message,
                                        payload={"session_id": state.get("sdk_session_id"),
                                                 "finish_reason": state.get("finish_reason"), "model": state.get("model")})
        self.repository.update_agent_run(run_id, status=status, current_node=node, state=state,
                                         pending_action=pending or {})
        return self.response(run_id)

    async def confirm(self, run_id, user_id, action_id, phenotype_status=None):
        return await asyncio.to_thread(self._confirm, run_id, user_id, action_id, phenotype_status)

    def _confirm(self, run_id, user_id, action_id, selected):
        run = self._owned(run_id, user_id)
        pending = run["pending_action"]
        if pending.get("kind") != "CONFIRM_PHENOTYPE" or pending["action_id"] != action_id or not run["case_id"]:
            raise ValueError("当前核对事项已失效")
        case_id, state = run["case_id"], run["state"]
        preview = pending["preview"]
        if selected not in {"present", "absent"}:
            raise ValueError("请选择已确认有或明确无")
        if not self.repository.claim_agent_action(run_id, user_id, run["version"]):
            raise ValueError("当前核对事项已处理")

        def validate(db):
            if case_token(self.services, case_id, user_id, db=db, lock=True) != preview["case_version"]:
                raise ValueError("病例版本已更新，请重新发起核对。")

        try:
            observation = self.services.phenotypes.confirm(
                case_id, preview["hpo_id"], selected, user_id, evidence_id=preview["evidence_id"],
                validate=validate, auto_rank=False,
            )
            self.repository.add_agent_event(
                run_id, event_type="confirmation", node="xinfu_case", message="医生已保存表型",
                payload={"hpo_id": preview["hpo_id"], "status": selected, "evidence_id": preview["evidence_id"]},
            )
            job = self.services.phenotypes.start(case_id) if observation["rank_ready"] else None
            self.repository.add_agent_event(run_id, event_type="job", node="xinfu_phenotype",
                                            message="表型排序状态", payload={"job": job})
            return self._finish(run_id, state, "COMPLETED",
                                "表型已保存，排序任务已提交。" if job else "表型已保存。",
                                result={"kind": "phenotype", "job": job})
        except ValueError as exc:
            return self._finish(run_id, state, "FAILED", str(exc))
        except Exception:
            logger.exception("DeepSeek clinical confirmation failed: %s", run_id)
            return self._finish(run_id, state, "FAILED", "病例写入未完成，请刷新病例核对当前状态。")

    def reject(self, run_id, user_id):
        run = self._owned(run_id, user_id)
        if run["pending_action"].get("kind") != "CONFIRM_PHENOTYPE":
            raise ValueError("当前核对事项已失效")
        if not self.repository.claim_agent_action(run_id, user_id, run["version"]):
            raise ValueError("当前核对事项已处理")
        return self._finish(run_id, run["state"], "CANCELLED", "已取消本次操作。")

    def recover(self, user_id, case_id, conversation):
        return [self.response(run["run_id"]) for run in self.repository.clinical_agent_runs(user_id, case_id)
                if run["status"] == "WAITING_CONFIRM"
                and (case_id or run["state"].get("conversation_id") == conversation)]

    def mark_interrupted(self):
        with self.repository.sessions.begin() as db:
            runs = db.scalars(select(AgentRunRecord).where(
                AgentRunRecord.status == "RUNNING", AgentRunRecord.run_id.startswith("DSH_"),
            )).all()
            for run in runs:
                state = json.loads(run.state_json)
                state["message"] = "执行进程已重启，请重新提交任务。"
                state["failure"] = "interrupted"
                run.state_json = json.dumps(state, ensure_ascii=False)
                run.status, run.current_node = "FAILED", "failed"
                run.pending_action_json = "{}"
                run.version += 1
