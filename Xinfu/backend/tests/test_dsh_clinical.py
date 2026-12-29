from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from backend.app.api.dependencies import create_runtime
from backend.app.database import CaseRepository
from backend.app.database.repository import init_database
from backend.app.harness.dsh_plugins import ClinicalTools
from backend.app.harness.dsh_runtime import GENERAL_PROFILE, PROFILE, ClinicalRequest, DeepSeekClinicalRuntime
from backend.app.services.container import create_service_container
from backend.app.services.knowledge import phenotypes
from backend.app.services.knowledge.seed import XP, seed


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def workbench(monkeypatch, create_visit, test_graph_store, test_database_url):
    store = test_graph_store
    store.publish("test-release", *seed(), statistics={"sources": {"HPO": {"version": "test-hpo"}}})
    monkeypatch.setattr(phenotypes, "knowledge_store", lambda: store)
    repo = CaseRepository(init_database(test_database_url))
    case = create_visit(repo, 5, age=8, sex="女", lesion_site="面部",
                        chief_complaint="面部色素沉着", medical_history="")
    runtime = create_runtime(create_service_container(repo))
    assert isinstance(runtime.clinical, DeepSeekClinicalRuntime)
    return runtime.clinical, case


def test_unlinked_package_has_no_write_tools_and_another_owner_is_rejected(workbench):
    runtime, case = workbench
    run = runtime.create_run(user_id=5, case_id=None, message="查证据")
    request = ClinicalRequest(run.run_id, 5, None, "", "image_text", None, False)
    tools = ClinicalTools(runtime, request, {"package": {"package_id": "example", "top_predictions": []}})
    assert tools.invoke("xinfu_report", {}, "old-tool")["status"] == "invalid_input"
    assert tools.invoke("xinfu_phenotype", {"entity_id": XP}, "phenotype-call")["status"] == "case_required"
    assert tools.pending is None
    with pytest.raises(KeyError):
        runtime.create_run(user_id=6, case_id=case, message="查证据")


@pytest.mark.anyio
async def test_confirmation_is_durable_and_clinical_change_invalidates_it(workbench, monkeypatch):
    runtime, case = workbench

    def execute_tools(request, tools, _session, _mode):
        model_context = tools.invoke("xinfu_phenotype", {"entity_id": XP}, "suggest-list")
        hpo = model_context["data"]["suggestions"][0]["hpo_id"]
        assert tools.invoke("xinfu_phenotype", {"entity_id": XP, "hpo_id": hpo}, "suggest")["status"] == "ok"
        return SimpleNamespace(session_id="official-session", finish_reason="completed",
                               final_response="请核对表型。", events=[])

    monkeypatch.setattr(runtime, "_run_sdk", execute_tools)
    run = runtime.create_run(user_id=5, case_id=case, message="核对表型")
    proposed = await runtime.execute(run_id=run.run_id, user_id=5, case_id=case, message="核对表型",
                                     model="auto", detail_level="concise", conversation_id="encounter")
    assert proposed.status == "WAITING_CONFIRM"
    assert runtime.services.phenotypes.observations(case) == []
    assert runtime.recover(5, case, "encounter")[0].pending_action == proposed.pending_action
    assert runtime.recover(6, case, "encounter") == []
    with pytest.raises(KeyError):
        await runtime.confirm(run.run_id, 6, proposed.pending_action.action_id, "present")

    runtime.repository.update_case_record(case, {"lesion_site": "手部"})
    response = await runtime.confirm(run.run_id, 5, proposed.pending_action.action_id, "present")
    assert response.status == "FAILED"
    assert "病例版本已更新" in response.message
    assert runtime.services.phenotypes.observations(case) == []


def test_official_route_requires_opt_in_and_never_permits_an_arbitrary_hospital_url(monkeypatch):
    monkeypatch.setenv("XINFU_NETWORK_MODE", "hospital")
    monkeypatch.setenv("XINFU_DSH_MODEL_URL", "https://api.deepseek.com/anthropic")
    monkeypatch.delenv("XINFU_DSH_ALLOW_OFFICIAL", raising=False)
    with pytest.raises(ValueError):
        DeepSeekClinicalRuntime.model_endpoint()
    monkeypatch.setenv("XINFU_DSH_ALLOW_OFFICIAL", "1")
    assert DeepSeekClinicalRuntime.model_endpoint() == "https://api.deepseek.com/anthropic"
    monkeypatch.setenv("XINFU_DSH_MODEL_URL", "https://example.com/anthropic")
    with pytest.raises(ValueError):
        DeepSeekClinicalRuntime.model_endpoint()


@pytest.mark.anyio
async def test_general_chat_restarts_legacy_clinical_session_but_keeps_its_history(workbench, monkeypatch):
    runtime, _ = workbench
    thread = "assistant-public:default"
    ask = "教我 C++ 代码"
    refusal = "我只负责皮肤科问题。"
    route = f"{runtime.model_for('standard')}:standard"
    legacy = runtime.create_run(user_id=5, case_id=None, message=ask, public_thread=thread)
    runtime.repository.update_agent_run(legacy.run_id, status="COMPLETED", current_node="completed", state={
        "general_chat": True, "conversation_id": thread, "public_question": ask,
        "profile": PROFILE, "sdk_route": route, "sdk_session_id": "clinical-session",
        "last_result": {"chat": {"response": refusal}},
    })
    calls = []

    def reply(prompt):
        calls.append(prompt)
        return SimpleNamespace(session_id="general-session", finish_reason="completed", final_response="从 main 函数开始。")

    session = SimpleNamespace(run=reply)

    @contextmanager
    def sdk(_model, _effort, _tokens, env, *, deadline_seconds, profile):
        assert profile == GENERAL_PROFILE
        assert env["XINFU_DSH_BRIDGE_URL"] == ""
        yield SimpleNamespace(start_session=lambda: session,
                              resume_session=lambda previous: calls.append(previous) or session)

    monkeypatch.setattr(runtime, "_sdk_session", sdk)

    async def send(question):
        run = runtime.create_run(user_id=5, case_id=None, message=question, public_thread=thread)
        return await runtime.execute(run_id=run.run_id, user_id=5, case_id=None, message=question, model="auto",
                                     detail_level="concise", general_chat=True, conversation_id=thread)

    assert (await send("接着教我")).status == "COMPLETED"
    assert len(calls) == 1 and ask in calls[0] and refusal not in calls[0]
    assert runtime.public_history(5, thread)[0]["answer"] == refusal
    assert (await send("main 是什么？")).status == "COMPLETED"
    assert calls[1:] == ["general-session", "main 是什么？"]


def test_timeline_projects_native_result_without_raw_model_messages():
    from backend.app.harness.dsh_events import clinical_event

    def notice(kind, data, session="primary"):
        return SimpleNamespace(method="session.event", payload={
            "sessionId": session, "event": {"type": kind, "seq": 3, "data": data},
        })

    native = notice("tool/result", {"turn": 2, "step": 1, "message": {
        "toolCallId": "native-call", "isError": True, "content": "tool payload",
    }})
    assert clinical_event(native, "primary") == {
        "type": "tool/result", "sdk_sequence": 3, "turn": 2, "step": 1, "call_id": "native-call", "ok": False,
    }
    assert clinical_event(native, "another") is None
    assert clinical_event(notice("assistant/message", {"message": {}}), "primary") is None
    call = notice("tool/call", {"name": "xinfu_evidence", "callId": "native-call",
                                "arguments": '{"purpose": "核对病例候选的证据"}'})
    assert clinical_event(call, "primary")["purpose"] == "核对病例候选的证据"


def test_decision_annotation_resolves_only_a_source_already_seen(workbench):
    runtime, case = workbench
    run = runtime.create_run(user_id=5, case_id=case, message="核对病例")
    request = ClinicalRequest(run.run_id, 5, case, "", "image_text", None, False)
    source = {"id": "XP:risk", "title": "GeneReviews", "workbench_url": "/#knowledge?evidence=XP%3Arisk"}
    tools = ClinicalTools(runtime, request, {"citations": [source]})

    assert tools.invoke("xinfu_case", {"purpose": "先读取当前病例", "basis_id": "unknown"}, "a")["status"] == "ok"
    assert tools.calls[-1]["decision"] == {"purpose": "先读取当前病例", "basis": None}
    assert tools.invoke("xinfu_case", {"purpose": "结合既有资料核对病例", "basis_id": "XP:risk"}, "b")["status"] == "ok"
    assert tools.calls[-1]["decision"]["basis"] == source
    assert tools.calls[-1]["input"]["arguments"] == {}


def test_assistant_feed_accumulates_native_text_and_reasoning_before_settlement(tmp_path):
    from backend.app.harness.dsh_reasoning import AssistantFeed

    path = tmp_path / "frames.ndjson"
    feed = AssistantFeed(path)
    assert feed.snapshot().text == ""
    path.write_text(
        '{"kind":"start","attempt":"first"}\n'
        '{"kind":"text","attempt":"first","index":1,"text":"第一"}\n'
        '{"kind":"reasoning","id":"first:0","text":"思考"}\n'
        '{"kind":"text","attempt":"first","index":1,"text":"段"',
        encoding="utf-8",
    )
    early = feed.snapshot()
    assert early.text == "第一"
    assert [(block.text, block.running) for block in early.reasoning] == [("思考", True)]
    with path.open("a", encoding="utf-8") as handle:
        handle.write('}\n{"kind":"reasoning","id":"first:0","done":true}\n')
    assert feed.snapshot().text == "第一段"
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"kind":"discard","attempt":"first"}\n')
    assert feed.snapshot().text == ""
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            '{"kind":"start","attempt":"retry"}\n'
            '{"kind":"text","attempt":"first","index":1,"text":"过期"}\n'
            '{"kind":"text","attempt":"retry","index":1,"text":"新回复"}\n'
            '{"kind":"reasoning","id":"retry:0","text":"复查"}\n'
        )
    assert feed.snapshot().text == "新回复"
    assert all(not block.running for block in feed.snapshot(settled=True).reasoning)


def test_published_case_evidence_requires_case_tool_and_uses_only_confirmed_present(workbench, monkeypatch):
    from backend.app.services.knowledge import agentic_evidence

    runtime, case = workbench
    runtime.services.phenotypes.confirm(case, "HP:0000992", "present", 5, auto_rank=False)
    runtime.services.phenotypes.confirm(case, "HP:0001480", "pending", 5, auto_rank=False)
    run = runtime.create_run(user_id=5, case_id=case, message="")
    request = ClinicalRequest(run.run_id, 5, case, "private narrative", "text_only", None, False,
                              evidence_intent="case")
    tools = ClinicalTools(runtime, request, {})
    assert tools.invoke("xinfu_evidence", {}, "before")["status"] == "case_required"
    assert tools.invoke("xinfu_visual", {}, "wrong-tool")["status"] == "forbidden"
    assert tools.invoke("xinfu_case", {}, "case")["status"] == "ok"

    def search(_retriever, query, entities, **options):
        assert entities == ["HP:0000992"]
        assert "private narrative" not in query
        assert options["use_keywords"] and options["generate"]
        return {"retrieval": {"index_version": "test"}}, [], []

    monkeypatch.setattr(agentic_evidence, "search", search)
    assert tools.invoke("xinfu_evidence", {"query": "model-supplied text"}, "after")["status"] == "ok"
    assert tools.evidence_case_version


@pytest.mark.anyio
async def test_archived_report_proposal_is_readable_but_cannot_write(workbench):
    runtime, case_id = workbench
    created = runtime.create_run(user_id=5, case_id=case_id, message="")
    runtime.repository.update_agent_run(
        created.run_id, status="WAITING_CONFIRM", current_node="confirm_agent_action",
        pending_action={"action_id": "ARCHIVED", "kind": "GENERATE_REPORT", "title": "旧报告", "summary": ""},
    )
    assert runtime.response(created.run_id).pending_action.kind == "GENERATE_REPORT"
    with pytest.raises(ValueError):
        await runtime.confirm(created.run_id, 5, "ARCHIVED")
    with pytest.raises(ValueError):
        runtime.reject(created.run_id, 5)
    assert runtime.repository.list_reports(user_id=5) == []
