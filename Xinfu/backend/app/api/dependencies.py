from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from backend.app.auth import require_user

from backend.app.harness.dsh_runtime import DeepSeekClinicalRuntime
from backend.app.services.container import ServiceContainer, create_service_container
from backend.app.services.privacy import EgressGuard
from backend.app.services.privacy.network import test_auth_disabled


@dataclass
class ApiRuntime:
    services: ServiceContainer
    clinical: DeepSeekClinicalRuntime
    tasks: set[asyncio.Task[Any]]


def create_runtime(services: ServiceContainer | None = None) -> ApiRuntime:
    services = services or create_service_container()
    guard = EgressGuard(services.repository)
    clinical = DeepSeekClinicalRuntime(services, guard)
    return ApiRuntime(services=services, clinical=clinical, tasks=set())


def schedule_agent_run(app: ApiRuntime, execution: Coroutine[Any, Any, Any]) -> None:
    task = asyncio.create_task(execution)
    app.tasks.add(task)
    task.add_done_callback(app.tasks.discard)
    task.add_done_callback(lambda finished: finished.exception() if not finished.cancelled() else None)


runtime = create_runtime()


async def get_runtime() -> ApiRuntime:
    return runtime


Runtime = Annotated[ApiRuntime, Depends(get_runtime)]


def check_case_owner(case_id, app, user):
    if not test_auth_disabled() and not app.services.repository.case_belongs_to_user(case_id, int(user["id"])):
        raise HTTPException(404, "病例不存在")


def require_case_owner(case_id: str, app: Runtime, user: dict = Depends(require_user)):
    check_case_owner(case_id, app, user)
