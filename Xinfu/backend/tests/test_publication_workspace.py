import json
from hashlib import sha256

from fastapi.testclient import TestClient

from backend.app.api import publication_routes as publications
from backend.app.auth import require_user
from backend.app.main import app
from backend.app.services.knowledge import light_index
from backend.app.services.knowledge.light_embeddings import BGE_M3
from backend.app.services.knowledge.light_roles import DEEPSEEK_CHAT_ENDPOINT
from backend.app.services.knowledge.public_documents import approved_pdf, pdf_figures


def test_public_vision_requires_the_approved_original_hash(tmp_path, monkeypatch):
    original = tmp_path / "original.pdf"
    data = b"%PDF-1.7\npublic document"
    original.write_bytes(data)
    monkeypatch.setenv("XINFU_PUBLIC_INGEST_SHA256", sha256(data).hexdigest())
    assert approved_pdf(original)
    original.write_bytes(data + b"modified")
    assert not approved_pdf(original)
    assert pdf_figures(tmp_path, [{"modality": "image", "asset_url": "arbitrary.png"}],
                       (DEEPSEEK_CHAT_ENDPOINT, "deepseek-flash", "disabled-by-checksum")) == {}


def test_public_pdf_search_keeps_global_rank_and_active_release(tmp_path, monkeypatch):
    digest = "a" * 64
    bundle = tmp_path / digest
    bundle.mkdir()
    (bundle / "publication.json").write_text("{}")
    record_id = "PUB:" + digest + "#p5-table-30"
    (bundle / "records.json").write_text(json.dumps([{"id": record_id}]))
    monkeypatch.setattr(publications, "PUBLIC", tmp_path)
    monkeypatch.setattr(
        publications,
        "release_info",
        lambda _: (("current", {"embedding": BGE_M3.version}), {"PUB:" + digest: 1}),
    )
    calls = []

    def search(*args):
        calls.append(args)
        return ["another", record_id]

    monkeypatch.setattr(publications.reader, "search", search)
    result = publications.search(digest, publications.Question(query="figure"), {}, None)
    assert result["hits"] == [{"rank": 2, "id": record_id}]
    assert result["release"] == "current"
    assert calls[0][1] == BGE_M3
    assert calls[0][2] == ["figure"]


def test_signed_in_account_can_read_and_publish_pdf(tmp_path, monkeypatch):
    digest = "a" * 64
    bundle = tmp_path / digest
    bundle.mkdir()
    (bundle / "original.pdf").write_bytes(b"%PDF-1.7")
    monkeypatch.setattr(publications, "PUBLIC", tmp_path)
    monkeypatch.setattr(publications.pdf_jobs, "submit", lambda data, metadata: {"id": "submitted"})
    previous = app.dependency_overrides.get(require_user)
    app.dependency_overrides[require_user] = lambda: {"role": "clinician", "id": 17}
    try:
        with TestClient(app) as client:
            assert client.get(
                "/v1/knowledge/publications/" + digest + "/original"
            ).content.startswith(b"%PDF-")
            r = client.post(
                "/v1/knowledge/publications/jobs",
                files={"file": ("paper.pdf", b"%PDF-1.7")},
                data={
                    "author": "Author",
                    "year": "2018",
                    "source": "https://example.org/paper",
                    "title": "Paper",
                    "license": "CC BY 4.0",
                },
            )
            assert r.status_code == 202 and r.json()["id"] == "submitted"
    finally:
        if previous is None:
            app.dependency_overrides.pop(require_user, None)
        else:
            app.dependency_overrides[require_user] = previous
def test_public_light_storage_copies_release_without_sharing_sdk_lock(monkeypatch, tmp_path):
    publish_root = tmp_path / "published"
    work_root = tmp_path / "public-workbench"
    monkeypatch.setattr(light_index, "PUBLISH_ROOT", publish_root)
    monkeypatch.setattr(light_index, "ROOT", work_root)
    source = publish_root / "v1-release"
    source.mkdir(parents=True)
    (source / "sample.json").write_text("{}")
    (source / ".lightrag_storage.lock").touch()

    replica = light_index.snapshot_directory("release")

    assert replica == work_root / source.name
    assert (replica / "sample.json").read_text() == "{}"
    assert not (replica / ".lightrag_storage.lock").exists()
    (replica / "sample.json").write_text('{"replica": true}')
    assert (source / "sample.json").read_text() == "{}"
    assert light_index.snapshot_directory("release") == replica
