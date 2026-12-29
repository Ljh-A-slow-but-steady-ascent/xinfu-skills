from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from backend.app.api.dependencies import create_runtime, get_runtime
from backend.app.database import CaseRepository, init_database
from backend.app.main import app
from backend.app.services.container import create_service_container


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def mode_client(monkeypatch, test_database_url):
    repository = CaseRepository(init_database(test_database_url))
    runtime = create_runtime(create_service_container(repository))
    calls = []

    def run_sdk(request, tools, session_id, mode):
        calls.append((request, mode))
        return SimpleNamespace(
            session_id="test-session", finish_reason="completed", final_response="Python可以读写CSV。",
        )

    monkeypatch.setattr(runtime.clinical, "_run_sdk", run_sdk)

    async def override_runtime():
        return runtime

    app.dependency_overrides[get_runtime] = override_runtime
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client, runtime, calls
    finally:
        app.dependency_overrides.pop(get_runtime, None)
        repository.engine.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize("mode", [None, "standard", "deep"])
async def test_mode_reaches_runtime_independently_of_answer_length(mode_client, mode):
    client, runtime, calls = mode_client
    data = {"message": "解释Python读取CSV", "detail_level": "detailed", "conversation_id": "shared-conversation"}
    if mode is not None:
        data["reasoning_mode"] = mode
    response = await client.post("/v1/agent/runs", data=data)
    assert response.status_code == 200, response.text
    request, reasoning_mode = calls[-1]
    assert reasoning_mode == (mode or "standard")
    assert request.conversation_id == "shared-conversation"
    saved = runtime.services.repository.get_agent_run(response.json()["run_id"])["state"]
    assert saved["reasoning_mode"] == (mode or "standard")
    assert saved["conversation_id"] == "shared-conversation"


@pytest.mark.anyio
async def test_same_conversation_can_switch_out_of_deep_mode(mode_client):
    client, _, calls = mode_client
    for mode in ("deep", "standard"):
        response = await client.post("/v1/agent/runs", data={
            "message": "解释Python读取CSV", "conversation_id": "same-chat", "reasoning_mode": mode,
        })
        assert response.status_code == 200, response.text
    assert [mode for _, mode in calls] == ["deep", "standard"]


@pytest.mark.anyio
async def test_invalid_mode_is_rejected_before_runtime(mode_client):
    client, _, calls = mode_client
    response = await client.post("/v1/agent/runs", data={
        "message": "解释Python", "reasoning_mode": "detailed",
    })
    assert response.status_code == 422
    assert calls == []
