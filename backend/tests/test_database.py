from functools import partial

from anyio import to_thread
import pytest

from backend.app.database import CaseRepository, init_database


def test_business_database_requires_configuration(monkeypatch):
    monkeypatch.delenv("DERMAGUARD_DATABASE_URL")
    with pytest.raises(RuntimeError, match="DERMAGUARD_DATABASE_URL"):
        init_database()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_database_commits_are_visible_across_worker_threads(create_visit, test_database_url):
    engine = init_database(test_database_url)
    repository = CaseRepository(engine)
    try:
        case_id = await to_thread.run_sync(partial(
            create_visit, repository, name="跨线程测试", outpatient_no="THREAD-001",
        ))
        assert repository.get_case_patient(case_id)["name"] == "跨线程测试"
        patient = await to_thread.run_sync(repository.get_case_patient, case_id)
        assert patient["outpatient_no"] == "THREAD-001"
    finally:
        engine.dispose()
