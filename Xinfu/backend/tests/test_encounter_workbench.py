import io
import json
from time import monotonic, sleep
from types import SimpleNamespace

from fastapi.testclient import TestClient
from PIL import Image

from backend.app.api import observatory_routes
from backend.app.api.dependencies import create_runtime, get_runtime
from backend.app.auth import require_user
from backend.app.database import CaseRepository, init_database
from backend.app.main import app
from backend.app.services import encounter_ocr
from backend.app.services.container import create_service_container


def test_simulated_encounter_version_material_and_receipt(monkeypatch, test_database_url):
    monkeypatch.setenv("XINFU_ENCOUNTER_SIM", "1")
    repo = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repo))
    user = {"id": 102, "role": "clinician"}
    monkeypatch.setitem(app.dependency_overrides, get_runtime, lambda: runtime)
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: user)
    expected = {"id": "p1-l1", "page": 1, "text": "Fictional timeline sentence.", "bbox": [.1, .26, .8, .31]}
    count = []

    def extract(*args):
        count.append(1)
        return {"version": "test OCR version", "language": "eng", "pages": 1, "lines": [expected]}

    monkeypatch.setattr(encounter_ocr, "extract", extract)
    with TestClient(app) as client:
        launch = "/v1/hospital/simulation/visits/SIM-DERM-0101/launch"
        assert client.get("/v1/hospital/simulation/visits").json()["enabled"]
        case = client.post(launch).json()["case_id"]
        assert client.post(launch).json()["case_id"] == case
        route = f"/v1/encounters/{case}"
        opened = client.get(route).json()
        assert opened["source"] == "simulation" and opened["template_version"] == "skin-first@1"
        assert opened["workspace_visible"] is False
        assert all(item["case_id"] != case for item in client.get("/v1/cases").json())
        followup = client.post(launch.replace("0101", "0102")).json()["case_id"]
        followup_view = client.get(f"/v1/encounters/{followup}").json()
        assert followup != case and followup_view["template_version"] == "skin-followup@1"
        assert followup_view["patient"]["patient_id"] == opened["patient"]["patient_id"]
        scan = next(item["id"] for item in opened["materials"] if item["kind"] == "scan")
        material = f"{route}/materials/{scan}"
        image = client.get(material + "/pages/1")
        assert image.status_code == 200 and Image.open(io.BytesIO(image.content)).size == (1300, 720)
        assert client.get(material + "/pages/2").status_code == 404
        assert client.post(material + "/extract").json() == client.post(material + "/extract").json()
        assert len(count) == 1
        confirm = material + "/ocr/p1-l1/confirm"
        assert client.post(confirm).json() == client.post(confirm).json()
        changed = client.get(route).json()
        edit = f"/v1/cases/{case}"
        response = client.put(edit, headers={"If-Match": opened["note_version"]}, json={"chief_complaint":"Stale edit"})
        assert response.status_code == 409
        assert changed["patient"]["visit_note"]["present_illness"] == expected["text"]
        assert len([e for e in changed["timeline"] if e["kind"] == "ocr_confirmed"]) == 1
        assert client.post(route + "/submit", json={"version": opened["version"]}).status_code == 409
        first = client.post(route + "/submit", json={"version": changed["version"]}).json()
        assert first["receipt_id"].startswith("SIM-RCPT-")
        assert client.post(route + "/submit", json={"version": changed["version"]}).json() == first
        assert len(client.get(route).json()["receipts"]) == 1
        photos = [item for item in changed["materials"] if item["kind"] == "photo"]
        if photos:
            evidence_route = "/v1/knowledge/agentic-evidence"
            payload = {"intent":"case", "case_id":followup, "use_confirmed_clues":True,
                       "photo_material_id":photos[0]["id"]}
            assert client.post(evidence_route, json=payload).status_code == 404
            assert client.post(evidence_route, json={**payload, "intent":"public"}).status_code == 422
            reference = f"{route}/materials/{photos[0]['id']}"
            upload = client.post(route + "/materials", data={"kind":"photo","lesion_id":photos[0]["id"]},
                                 files={"file":("view.png", client.get(reference + "/original").content, "image/png")})
            assert upload.status_code == 201
            assert upload.json()["metadata"]["long_mm"] == photos[0]["metadata"]["long_mm"]
            assert client.put(reference + "/measurements", json={"site":"左面颊","long_mm":7,"short_mm":4}).status_code == 200
            assert all(photo["metadata"]["long_mm"] == 7 for photo in client.get(route).json()["materials"]
                       if photo["kind"] == "photo")
        user["id"] = 103
        assert client.get(route).status_code == 404
        assert client.get(material + "/original").status_code == 404
        assert client.post(route + "/submit", json={"version": changed["version"]}).status_code == 404
        assert client.post(launch).json()["case_id"] != case
        assert client.get("/v1/admin/extensions").status_code == 404


def test_extension_catalog_has_one_authenticated_view(monkeypatch):
    user = {"id": 102, "role": "clinician"}
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: user)
    monkeypatch.setenv("XINFU_PUBLIC_URL", "https://workspace.example.org/")
    client = TestClient(app)

    catalog = client.get("/v1/extensions")
    assert catalog.status_code == 200
    data = catalog.json()
    assert data["public_url"] == "https://workspace.example.org/"
    assert data["interfaces"]["public_knowledge"] == "LightRAG"
    assert data["plugins"]["visual"]["tools"]["xinfu_visual"]["output"]
    assert data["plugins"]["visual"]["tool_ids"] == ["xinfu_visual"]
    assert "instruction" not in data["skills"]["lesion-analysis"]
    assert client.get("/v1/admin/extensions").status_code == 404

    monkeypatch.setenv("XINFU_PUBLIC_URL", "https://user:secret@workspace.example.org/")
    assert client.get("/v1/extensions").json()["public_url"] is None


def test_marketplace_installs_and_imports_per_account(monkeypatch, test_database_url):
    repo = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repo))
    user = {"id": 102, "role": "clinician"}
    monkeypatch.setitem(app.dependency_overrides, get_runtime, lambda: runtime)
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: user)
    client = TestClient(app)
    base = "/v1/extensions"
    package = client.get(base + "/package/plugins/visual")
    assert package.status_code == 200 and "visual.xinfu.json" in package.headers["content-disposition"]
    assert client.get(base + "/installed").json() == []
    assert client.put(base + "/installed/plugins/visual").status_code == 200
    assert client.post(base + "/import", json=package.json()).status_code == 200
    assert client.get(base + "/installed").json() == [{"kind": "plugins", "id": "visual"}]
    assert client.post(base + "/import", json={**package.json(), "source": "foreign"}).status_code == 422
    assert client.put(base + "/installed/plugins/unknown").status_code == 404
    user["id"] = 103
    assert client.get(base + "/installed").json() == []
    assert client.delete(base + "/installed/plugins/visual").status_code == 204
    user["id"] = 102
    assert client.get(base + "/installed").json() == [{"kind": "plugins", "id": "visual"}]


def test_training_replay_and_thumbnails_are_available_to_signed_in_users(monkeypatch, tmp_path):
    user = {"id": 102, "role": "clinician"}
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: user)
    monkeypatch.setattr(observatory_routes, "PAD_IMAGES", tmp_path)
    monkeypatch.setattr(observatory_routes, "PAD_REPLAY_DIR", tmp_path)
    client = TestClient(app)
    root = "/v1/observatory"

    replay_path = tmp_path / "image_text" / "validation_replay.json"
    assert client.get(f"{root}/pad/replay").status_code == 404
    replay_path.parent.mkdir()
    recording = {"mode": "image_text", "samples": [{"img_id": "pad.png", "label": "BCC"}],
                 "frames": [{"epoch": 0, "predictions": [{"label": "ACK", "score": .8}]},
                            {"epoch": 1, "predictions": [{"label": "BCC", "score": .9}]}]}
    replay_path.write_text(json.dumps(recording))
    reply = client.get(f"{root}/pad/replay").json()
    assert reply == {
        **recording, "class_names": ["NEV", "BCC", "ACK", "SEK", "SCC", "MEL"],
        "class_names_cn": observatory_routes.PAD_CLASSES,
    }
    Image.new("RGB", (800, 600), "#d1ab8e").save(tmp_path / "pad.png")
    original = client.get(f"{root}/pad/image/pad.png")
    assert original.status_code == 200
    thumb = client.get(f"{root}/pad/image/pad.png?thumbnail=true")
    assert thumb.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(thumb.content)).size) == 360


def test_case_assistant_sources_review_and_isolation(monkeypatch, test_database_url):
    repo = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repo))
    user = {"id": 102, "role": "clinician"}
    monkeypatch.setitem(app.dependency_overrides, get_runtime, lambda: runtime)
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: user)
    image = io.BytesIO()
    Image.new("RGB", (20, 20), "#d1ab8e").save(image, format="PNG")
    with TestClient(app) as client:
        def visit(number, diameter):
            case = client.post("/v1/outpatient-cases", json={
                "name":"合成测试患者", "outpatient_no":number, "sex":"女", "age":42,
                "chief_complaint":"左面颊皮损", "visit_note":{"present_illness":"记录了原始病史"},
            }).json()["case_id"]
            route = f"/v1/encounters/{case}"
            material = client.post(route + "/materials", data={
                "kind":"photo", "site":"左面颊", "long_mm":diameter, "short_mm":4,
            }, files={"file":("test.png", image.getvalue(), "image/png")})
            assert material.status_code == 201
            return case, route, material.json()["id"]

        prior, _, prior_photo = visit("TEST-01", 6)
        case, route, photo = visit("TEST-01", 7)
        _, other_route, _ = visit("TEST-02", 18)
        chat = route + "/assistant"

        monkeypatch.setattr(runtime.clinical, "case_lookup_models", lambda: {
            "dsh-default": "deepseek-flash", "dsh-reasoning": "deepseek-v4-pro",
        })
        case_calls = []

        def run_sdk(request, tools, session_id, mode):
            assert request.case_assistant
            case_calls.append((request.message, mode))
            tools.invoke("xinfu_case", {}, "patient-lookup")
            return SimpleNamespace(
                session_id="case-test-session", finish_reason="completed",
                final_response="已读取病例记录。",
            )

        monkeypatch.setattr(runtime.clinical, "_run_sdk", run_sdk)

        def ask(text, conversation_id="default", **options):
            response = client.post(chat, json={"message":text, "conversation_id":conversation_id, **options})
            assert "no-store" in response.headers["cache-control"]
            if response.status_code == 201:
                return response.json()
            assert response.status_code == 202, response.text
            run_id = response.json()["assistant_run_id"]
            until = monotonic() + 5
            while monotonic() < until:
                run = client.get("/v1/agent/runs/" + run_id).json()
                if run["status"] == "COMPLETED":
                    break
                assert run["status"] == "RUNNING", run["message"]
                sleep(0.02)
            assert run["status"] == "COMPLETED"
            return next(turn for turn in client.get(chat, params={"conversation_id":conversation_id}).json()
                        if turn["id"] == run_id)

        materials = ask("本次就诊有哪些材料？")
        assert [(item["case_id"], item["material_id"]) for item in materials["sources"]] == [(case, photo)]

        comparison = ask("上次和本次的左面颊皮损测量有什么变化？")
        assert "6 → 7" in comparison["answer"]
        assert [(item["case_id"], item["material_id"]) for item in comparison["sources"]] == [
            (case, photo), (prior, prior_photo),
        ]
        assert client.get(chat).json()[-1]["id"] == comparison["id"]
        followup = ask("上次呢？")
        assert [(item["case_id"], item["material_id"]) for item in followup["sources"]] == [(prior, prior_photo)]
        overview = ask("根据线索回答")
        assert "左面颊皮损" in overview["answer"]
        assert overview["sources"][0]["case_id"] == case
        assert [item["id"] for item in client.get(chat + "/models").json()] == [
            "dsh-default", "dsh-reasoning",
        ]
        question = "合成测试患者 TEST-01 上次左面颊长径是多少？"
        assisted = ask(question, model="dsh-reasoning")
        assert assisted["model"] == "deepseek-v4-pro"
        assert [item["case_id"] for item in assisted["sources"]] == [prior]
        assert case_calls[-1] == (question, "deep")
        fresh = ask("病史需要补充哪些信息？", agent=False, model="local")
        assert not fresh["action"] and fresh["id"].startswith("DSH_")

        general_runs = []

        async def general_execution(**kwargs):
            general_runs.append(kwargs)

        run_case = runtime.clinical.execute

        async def execute(**kwargs):
            if kwargs.get("general_chat"):
                return await general_execution(**kwargs)
            return await run_case(**kwargs)

        monkeypatch.setattr(runtime.clinical, "execute", execute)
        conversational = client.post(chat, json={
            "message":"2 + 2 等于几？", "scope":"auto", "model":"auto", "conversation_id":"example",
        })
        assert conversational.status_code == 202
        assert client.get("/v1/assistant/models").json()[0]["id"] == "dsh-default"
        assert len(general_runs) == 1
        assert general_runs[0]["case_id"] is None and general_runs[0]["general_chat"] is True
        assert general_runs[0]["conversation_id"] == "assistant-public:example"
        public_history = "/v1/assistant/general/history?conversation_id=example"
        public_turn = client.get(public_history).json()[0]
        assert public_turn["question"] == "2 + 2 等于几？" and public_turn["id"] == general_runs[0]["run_id"]
        assert client.get("/v1/assistant/general/history").json() == []
        assert client.post("/v1/assistant/general", json={"message":"本次就诊的主诉是什么？"}).status_code == 422
        assert client.post(chat, json={
            "message":"合成测试患者的长径是多少？", "scope":"auto", "model":"auto",
        }).status_code == 202
        assert not any(turn["question"] == "2 + 2 等于几？" for turn in client.get(chat).json())
        first = client.post(chat + "/conversations").json()["id"]
        second = client.post(chat + "/conversations").json()["id"]
        identity = ask("患者叫什么，今年多大？她为什么来看诊？", first)
        assert all(value in identity["answer"] for value in ("合成测试患者", "42 岁", "左面颊皮损"))
        assert identity["sources"][0]["case_id"] == case
        assert "记录了原始病史" in ask("她是什么时候开始的？", first)["answer"]
        assert "照片分析结果" in ask("这张图看出什么了？", first)["answer"]
        assert "报告" in ask("报告好了吗？", first)["answer"]
        ask("这次左面颊皮损有多大？", first)
        assert "6 mm" in ask("那上回呢？", first)["sources"][0]["text"]
        assert not ask("那上回呢？", second)["sources"]
        assert len(client.get(chat, params={"conversation_id":second}).json()) == 1
        assert client.get(chat, params={"conversation_id": first}).json()[0]["id"] == identity["id"]
        conversations = client.get(chat + "/conversations", params={"focus_turn":identity["id"]}).json()
        assert conversations["selected"] == first
        assert {item["id"] for item in conversations["items"]} == {first, second, "default"}
        assert client.get(other_route + "/assistant", params={"conversation_id":first}).status_code == 404
        general_id = client.post("/v1/assistant/general/conversations").json()["id"]
        assert client.post("/v1/assistant/general", json={
            "message":"2 + 2 等于几？", "conversation_id":general_id,
        }).status_code == 202
        assert client.get("/v1/assistant/general/history", params={"conversation_id":general_id}).json()[0]["question"] == "2 + 2 等于几？"
        assert client.get("/v1/assistant/general/history", params={"conversation_id":first}).status_code == 404
        scoped = ask("长径改为 8 mm", first)
        manage = "/v1/assistant/conversations/"
        assert client.patch(manage + first, params={"case_id":case}, json={"title":"复诊线索"}).json()["title"] == "复诊线索"
        checkpoint = client.post(manage + first + "/restore", params={"case_id":case}, json={"turn_id":identity["id"]})
        assert checkpoint.status_code == 201
        restored = checkpoint.json()["id"]
        assert [turn["question"] for turn in client.get(chat, params={"conversation_id":restored}).json()] == [
            identity["question"],
        ]
        copied_proposal = client.post(manage + first + "/restore", params={"case_id":case}, json={"turn_id":scoped["id"]}).json()
        copied = client.get(chat, params={"conversation_id":copied_proposal["id"]}).json()[-1]
        assert copied["action"]["status"] == "dismissed"
        assert client.delete(manage + restored, params={"case_id":case}).json()["deleted"]
        assert client.get(chat, params={"conversation_id":restored}).status_code == 404
        assert client.get(route).json()["materials"][0]["metadata"]["long_mm"] == 7
        assert client.delete(manage + first, params={"case_id":other_route.rsplit("/", 1)[1]}).status_code == 404
        assert client.post(f"{chat}/{scoped['id']}/decision", json={
            "confirm":False, "conversation_id":second,
        }).status_code == 404
        assert client.post(f"{chat}/{scoped['id']}/decision", json={
            "confirm":False, "conversation_id":first,
        }).json()["action"]["status"] == "dismissed"
        proposal = ask("把左面颊皮损长径改为 0.8 cm，补充现病史：近两周增大。")
        assert proposal["action"]["status"] == "pending"
        assert [item["before"] for item in proposal["action"]["changes"]] == ["记录了原始病史", "7 mm"]
        assert [item["after"] for item in proposal["action"]["changes"]] == ["记录了原始病史\n近两周增大。", "8 mm"]
        assert not ask("把右面颊皮损长径改为 9 mm")["action"]
        assert client.get(route).json()["materials"][0]["metadata"]["long_mm"] == 7
        confirm = f"/assistant/{proposal['id']}/decision"
        assert client.post(other_route + confirm, json={"confirm":True}).status_code == 404
        user["id"] = 103
        assert client.get(chat).status_code == 404
        assert client.get(public_history).json() == []
        assert client.get("/v1/assistant/general/history", params={"conversation_id":general_id}).status_code == 404
        assert client.post(route + confirm, json={"confirm":True}).status_code == 404
        user["id"] = 102
        applied = client.post(route + confirm, json={"confirm":True}).json()
        assert applied["action"]["status"] == "applied"
        assert client.post(route + confirm, json={"confirm":True}).json() == applied
        updated = client.get(route).json()
        assert updated["patient"]["visit_note"]["present_illness"] == "记录了原始病史\n近两周增大。"
        assert updated["materials"][0]["metadata"]["long_mm"] == 8
        assert len([event for event in updated["timeline"] if event["kind"] == "assistant_edit"]) == 1
        assert any(turn["id"] == proposal["id"] and turn["action"]["status"] == "applied" for turn in client.get(chat).json())
        stale_id = ask("长径改为 10 mm")["id"]
        assert client.put(route + f"/materials/{photo}/measurements", json={
            "site":"左面颊", "long_mm":9, "short_mm":4,
        }).status_code == 200
        stale = client.post(f"{chat}/{stale_id}/decision", json={"confirm":True}).json()
        assert stale["action"]["status"] == "stale"
        assert client.get(route).json()["materials"][0]["metadata"]["long_mm"] == 9
        monkeypatch.setattr(runtime.clinical, "case_lookup_models", lambda: {})
        down = client.post(chat, json={"message": "本次主诉是什么？", "model": "local"})
        assert down.status_code == 503
        assert client.request("DELETE", f"/v1/cases/{case}", json={"confirm_case_id":prior}).status_code == 409
        assert client.request("DELETE", f"/v1/cases/{case}", json={"confirm_case_id":case}).status_code == 200
        assert client.get(route).status_code == 404
        assert client.get(f"/v1/encounters/{prior}").status_code == 200


def test_case_assistant_creates_an_editable_document_under_the_current_visit(monkeypatch, test_database_url):
    repo = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repo))
    user = {"id": 42, "role": "clinician"}
    monkeypatch.setitem(app.dependency_overrides, get_runtime, lambda: runtime)
    monkeypatch.setitem(app.dependency_overrides, require_user, lambda: user)
    with TestClient(app) as client:
        case = client.post("/v1/outpatient-cases", json={
            "name": "验收病例", "sex": "其他", "age": 32, "outpatient_no": "D-1",
            "chief_complaint": "反复出现红斑", "visit_note": {"present_illness": "近期复现。"},
        }).json()["case_id"]
        root = f"/v1/encounters/{case}"
        assistant_path = root + "/assistant"
        response = client.post(assistant_path, json={"message": "帮我整理成病例报告", "agent": True})
        assert response.status_code == 201
        turn = response.json()
        doc_id = turn["document"]["document_id"]
        assert client.get(assistant_path).json()[0]["document"]["document_id"] == doc_id
        view = client.get(root).json()
        assert view["documents"][0]["id"] == doc_id
        assert view["reports"] == []
        path = "/v1/agent/documents/" + doc_id
        first = client.get(path).json()
        assert first["case_id"] == case
        assert "反复出现红斑" in first["content"]
        revision = client.put(path, json={"content": first["content"] + "\n医生复核。"}).json()
        assert revision["case_id"] == case and revision["revision"] == 2
        assert "医生复核" in client.get(path + "/download").text
        user["id"] = 43
        assert client.get(path).status_code == 404
        assert client.post(assistant_path, json={"message": "生成报告"}).status_code == 404
