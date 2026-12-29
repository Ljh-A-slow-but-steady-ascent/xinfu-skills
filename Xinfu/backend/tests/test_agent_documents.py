from __future__ import annotations


import httpx
import pytest

from backend.app.api.dependencies import create_runtime, get_runtime
from backend.app.database import CaseRepository, init_database
from backend.app.main import app
from backend.app.services.container import create_service_container


def test_agent_documents_are_isolated_by_user_and_conversation(test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    item = repository.create_agent_document(
        user_id=1, conversation_id="conversation-a", case_id=None,
        title="文档", filename="document.md", content="内容",
    )
    assert repository.get_agent_document(item["document_id"], 1) is not None
    assert repository.get_agent_document(item["document_id"], 2) is None
    assert repository.list_agent_documents(user_id=1, conversation_id="conversation-b") == []


@pytest.mark.anyio
async def test_agent_document_can_be_edited_and_downloaded_from_api(test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repository))
    item = repository.create_agent_document(
        user_id=0, conversation_id="conversation-api", case_id=None,
        title="可编辑文档", filename="可编辑文档.md", content="初稿",
    )

    async def override_runtime():
        return runtime

    app.dependency_overrides[get_runtime] = override_runtime
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            updated = await client.put(
                f'/v1/agent/documents/{item["document_id"]}',
                json={"title": "可编辑文档", "content": "医生修改后的第二版"},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["revision"] == 2
            downloaded = await client.get(
                f'/v1/agent/documents/{item["document_id"]}/download'
            )
            assert downloaded.status_code == 200
            assert downloaded.text == "医生修改后的第二版"
            assert "filename*=UTF-8''" in downloaded.headers["content-disposition"]
            deleted = await client.delete(f'/v1/agent/documents/{item["document_id"]}')
            assert deleted.status_code == 200
            assert repository.get_agent_document(item["document_id"], 0) is None
    finally:
        app.dependency_overrides.clear()


def test_case_linked_markdown_contains_secure_lesion_image_reference(test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    item = repository.create_agent_document(
        user_id=7, conversation_id="case-doc", case_id="CASE_IMAGE_1",
        title="患者随访", filename="患者随访.md", content="# 随访记录\n\n病灶稳定。",
    )
    assert "![患者病灶图片](/v1/cases/CASE_IMAGE_1/image)" in item["content"]
    updated = repository.update_agent_document(
        item["document_id"], 7, content="# 第二版\n\n继续观察。"
    )
    assert updated["content"].count("/v1/cases/CASE_IMAGE_1/image") == 1


@pytest.mark.anyio
async def test_doctor_can_upload_text_document_and_file_it(test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repository))
    folder = repository.create_folder(0, "门诊资料")

    async def override_runtime():
        return runtime

    app.dependency_overrides[get_runtime] = override_runtime
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            uploaded = await client.post(
                "/v1/agent/documents/upload",
                files={"file": ("复诊记录.md", "# 复诊\n病灶稳定".encode(), "text/markdown")},
                data={"conversation_id": "workspace", "folder_id": folder["folder_id"]},
            )
            assert uploaded.status_code == 200, uploaded.text
            document_id = uploaded.json()["document_id"]
            listed = await client.get(
                "/v1/agent/documents", params={"folder_id": folder["folder_id"]}
            )
            assert [item["document_id"] for item in listed.json()] == [document_id]
    finally:
        app.dependency_overrides.clear()
