import asyncio
import base64
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend.app.api.dependencies import create_runtime, get_runtime
from backend.app.auth import require_user
from backend.app.database import CaseRepository, init_database
from backend.app.database.models import ReportRecord, ReportRevisionRecord
from backend.app.main import app
from backend.app.services.container import create_service_container
from backend.app.services.hospital_fhir import read_encounter
from backend.app.services.knowledge.light_roles import role_endpoint, complete
from backend.app.services.knowledge.public_documents import prepare, published_chunks
from backend.app.services.knowledge.light_index import public_graph
from backend.app.services.privacy import EgressGuard, EgressRequest
from backend.app.services.privacy.network import hospital_endpoint


def test_hospital_case_isolation_and_template(monkeypatch, test_database_url):
    monkeypatch.setenv("XINFU_NETWORK_MODE", "hospital")
    repo = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repo))
    user = {"id": 1}
    app.dependency_overrides[get_runtime] = lambda: runtime
    app.dependency_overrides[require_user] = lambda: user
    try:
        client = TestClient(app)
        data = {"name":"教学", "sex":"其他", "age":7, "outpatient_no":"A", "chief_complaint":"演示",
                "visit_note":{"visit_type":"first", "examination":"瘢痕", "plan":"教学讨论"}}
        res = client.post("/v1/outpatient-cases", json=data)
        assert res.status_code == 201, res.text
        case = res.json()["case_id"]
        root = f"/v1/cases/{case}"
        assert client.get(root+"/patient").json()["visit_note"]["examination"] == "瘢痕"
        assert client.get(root+"/patient").headers["cache-control"] == "no-store"
        assert client.put(root, json={"visit_note": {"visit_type":"followup", "assessment":"复核"}}).status_code == 200
        report_id = "RPT_ARCHIVED"
        citation = {"id": "chunk-archive", "index_version": "old-index", "quote": "归档出处"}
        content = "[原文](/#knowledge?chunk=chunk-archive&index=old-index)"
        with repo.sessions.begin() as db:
            db.add(ReportRecord(
                report_id=report_id, case_id=case, patient_id=repo.get_case_patient(case, db=db)["patient_id"],
                filename="historical.md", content=content, created_by=user["id"], status="final",
                structured_json=json.dumps({"citations": [citation], "has_image": False}),
            ))
            db.add(ReportRevisionRecord(report_id=report_id, content=content, editor_user_id=user["id"]))
        path = "/v1/reports/" + report_id
        assert client.get("/v1/reports").json()[0]["report_id"] == report_id
        assert client.get(path).json()["structured"]["citations"] == [citation]
        assert client.get(path + "/download").text == content
        assert client.post(root + "/reports", json={}).status_code in (404, 405)
        assert client.put(path, json={"content": "篡改"}).status_code == 405
        assert client.delete(path).status_code == 405
        assert client.get(path).json()["content"] == content
        assert client.post("/v1/knowledge/agentic-evidence", json={"intent": "draft", "case_id": case}).status_code == 422
        user["id"] = 2
        assert client.get(root+"/patient").status_code == 404
        assert client.put(root, json={"chief_complaint":"更改"}).status_code == 404
        assert client.post("/v1/agent/runs", data={"case_id":case,"message":"查看"}).status_code == 404
        assert client.get(path).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_external_destinations_blocked_even_with_cloud_key(monkeypatch):
    monkeypatch.setenv("XINFU_NETWORK_MODE", "hospital")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    monkeypatch.delenv("XINFU_LOCAL_LLM_MODEL", raising=False)
    monkeypatch.delenv("XINFU_QUERY_LLM_MODEL", raising=False)
    checked = EgressGuard().check(EgressRequest(channel="http", destination="public_search", payload={"query":"示例"}))
    assert not checked.allowed
    for url in ("https://8.8.8.8", "https://public.example", "http://10.1.2.3", "https://user@10.1.2.3"):
        with pytest.raises(ValueError):
            hospital_endpoint(url)


def test_fhir_and_role_adapters_on_loopback(monkeypatch):
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, data):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
        def log_message(self, *args):
            pass
        def do_GET(self):
            calls.append((self.path, self.headers["Authorization"]))
            if self.path == "/Encounter/E1":
                self.send_json({"resourceType":"Encounter", "id":"E1","period":{"start":"2024-05-20"},
                    "identifier":[{"system":"urn:visit","value":"OP1"}],"subject":{"reference":"Patient/P1"}})
            else:
                self.send_json({"resourceType":"Patient", "id":"P1", "gender":"female","birthDate":"2010-06-02",
                                "name":[{"text":"教学患者","use":"official"}]})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body["model"]))
            self.send_json({"id":"fixture", "object":"chat.completion", "created":0, "model":body["model"],
                            "choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant","content":"verified"}}]})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = Thread(target=server.serve_forever, daemon=True); t.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        for k,v in {"XINFU_FHIR_URL":url,"XINFU_FHIR_VISIT_IDENTIFIER_SYSTEM":"urn:visit",
                    "XINFU_FHIR_TOKEN_7":"user7","XINFU_LOCAL_LLM_URL":url+"/v1"}.items():
            monkeypatch.setenv(k,v)
        assert read_encounter(7,"E1") == dict(name="教学患者", sex="女", age=13, outpatient_no="OP1")
        assert calls == [("/Encounter/E1","Bearer user7"),("/Patient/P1","Bearer user7")]
        monkeypatch.setenv("XINFU_NETWORK_MODE","hospital")
        for role in ("extract","keywords","query","vlm"):
            monkeypatch.setenv(f"XINFU_{role.upper()}_LLM_MODEL",role+"-test")
            assert asyncio.run(complete(role_endpoint(role, public_ingest=True),"fixture")) == "verified"
            assert calls[-1] == ("/v1/chat/completions", role+"-test")
    finally:
        server.shutdown(); server.server_close(); t.join()


def test_native_public_multimodal_bundle(tmp_path, monkeypatch):
    for role in ("extract","keywords","query","vlm"):
        monkeypatch.setenv(f"XINFU_{role.upper()}_LLM_MODEL", "")
    png = io.BytesIO(); Image.new("RGB",(12,12)).save(png,format="PNG")
    uri = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
    source = tmp_path/"article.md"
    source.write_text(f"# Test section\n\nPublic text.\n\n| A | B |\n|---|---|\n| 2 | 5 |\n\n$$\nx=2\n$$\n\n![Figure]({uri})")
    root = tmp_path/"published"
    args = (source,"https://example.org/paper","Sample","v1","CC0","native",root)
    dest = asyncio.run(prepare(*args))
    assert source.exists() and asyncio.run(prepare(*args)) == dest
    docs = list(published_chunks(root))
    assert {d["modality"] for d in docs} == {"text","table","equation","image"}
    figure = next(d for d in docs if d["modality"] == "image")
    assert (dest / figure["asset_url"].split("/")[-1]).read_bytes() == png.getvalue()
    assert all(d["parent_block"] for d in docs)
    graph = public_graph(docs)
    assert {edge["tgt_id"] for edge in graph["relationships"]} == {d["id"] for d in docs}


def test_native_docx_and_sdk_role_names(tmp_path, monkeypatch):
    from docx import Document
    from lightrag.llm_roles import ROLE_NAMES
    from backend.app.services.knowledge.light_roles import role_configs
    for role in ("extract","keywords","query","vlm"):
        monkeypatch.setenv(f"XINFU_{role.upper()}_LLM_MODEL", role)
    monkeypatch.setenv("XINFU_LOCAL_LLM_URL","http://127.0.0.1:8111/v1")
    assert set(role_configs(public_ingest=True)) == set(ROLE_NAMES)
    assert set(role_configs()) == {"keyword", "query"}
    for role in ("extract","keywords","query","vlm"):
        monkeypatch.setenv(f"XINFU_{role.upper()}_LLM_MODEL", "")
    doc = Document()
    doc.add_heading("A reference", 1)
    doc.add_paragraph("Technical fixture")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0,0).text, table.cell(0,1).text = "A", "B"
    image = io.BytesIO(); Image.new("RGB",(12,12)).save(image,format="PNG"); image.seek(0)
    doc.add_picture(image)
    file = tmp_path/"example.docx"; doc.save(file)
    root = tmp_path/"published"
    asyncio.run(prepare(file,"https://example.org/reference","Sample","v1","CC0","native",root))
    assert {"table","image","text"} <= {d["modality"] for d in published_chunks(root)}
