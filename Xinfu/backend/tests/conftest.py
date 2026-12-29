import os
from contextlib import contextmanager
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url


@contextmanager
def isolated_schema(engine):
    name = "xinfu_test_" + uuid4().hex
    with engine.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {name}")
    options = engine.url.query.get("options", "")
    url = engine.url.update_query_dict({"options": f"{options} -c search_path={name},public".strip()})
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {name} CASCADE")


def pytest_configure(config):
    dsn = os.environ.get("XINFU_TEST_DATABASE_URL")
    if not dsn or make_url(dsn).get_backend_name() != "postgresql":
        raise pytest.UsageError("请将 XINFU_TEST_DATABASE_URL 指向 PostgreSQL 测试库")
    engine = create_engine(dsn, hide_parameters=True)
    scope = isolated_schema(engine)
    dsn = scope.__enter__()
    config.add_cleanup(engine.dispose)
    config.add_cleanup(lambda: scope.__exit__(None, None, None))
    config.xinfu_test_engine = engine

    # The FastAPI application is imported during collection.
    os.environ.update({
        "DERMAGUARD_DATABASE_URL": dsn, "XINFU_KNOWLEDGE_DSN": dsn,
        "XINFU_ADMIN_USERNAME": "", "XINFU_ADMIN_PASSWORD": "",
        "XINFU_LIGHTRAG_ALLOW_OFFICIAL": "0", "XINFU_LOCAL_LLM_URL": "",
    })
    for role in ("EXTRACT", "KEYWORDS", "QUERY", "VLM"):
        for field in ("URL", "MODEL", "TOKEN"):
            os.environ[f"XINFU_{role}_LLM_{field}"] = ""
    from backend.app.services.knowledge.seed import SEED_VERSION, seed
    from backend.app.services.knowledge.store import KnowledgeStore

    store = KnowledgeStore(dsn)
    try:
        store.publish(SEED_VERSION, *seed(), statistics={"scope": "example", "sources": {}})
    finally:
        store.engine.dispose()


@pytest.fixture
def test_database_url(request):
    with isolated_schema(request.config.xinfu_test_engine) as dsn:
        yield dsn


@pytest.fixture
def test_graph_store(test_database_url, monkeypatch):
    from backend.app.services.knowledge.seed import SEED_VERSION, seed
    from backend.app.services.knowledge.store import KnowledgeStore

    monkeypatch.setenv("XINFU_KNOWLEDGE_DSN", test_database_url)
    store = KnowledgeStore(test_database_url)
    try:
        store.publish(SEED_VERSION, *seed(), statistics={"scope": "example", "sources": {}})
        yield store
    finally:
        store.engine.dispose()


@pytest.fixture(autouse=True)
def force_offline_mock_provider(monkeypatch):
    """单元测试不得消耗任何云端免费额度。"""
    monkeypatch.setenv("XINFU_NETWORK_MODE", "development")
    monkeypatch.setenv("DERMAGUARD_AUTH_DISABLED", "1")


@pytest.fixture
def create_visit():
    from backend.app.api.schemas import OutpatientCase
    from backend.app.database.models import CaseRecord

    def create(repository, owner=1, *, image=None, **fields):
        payload = OutpatientCase.model_validate({
            "name": "测试患者", "sex": "其他", "age": 42, "outpatient_no": f"TEST-{uuid4().hex}",
            "chief_complaint": "皮损复查", "visit_note": {}, **fields,
        })
        case_id = repository.create_outpatient_case(payload.model_dump(), owner)
        if image:
            with repository.sessions.begin() as db:
                db.get(CaseRecord, case_id).local_image_path = str(image.resolve())
        return case_id

    return create
