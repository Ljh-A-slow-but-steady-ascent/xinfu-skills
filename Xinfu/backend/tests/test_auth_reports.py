from backend.app.auth import hash_password, login, token_hash, verify_password
from backend.app.database import CaseRepository, init_database
from backend.app.database.models import UserRecord


def test_existing_default_brand_name_migrates_without_changing_accounts(test_database_url):
    url = test_database_url
    repository = CaseRepository(init_database(url))
    original_hash = hash_password("unchanged-password")
    repository.create_user("original-admin", original_hash, "霁肤管理员")
    repository.create_user("doctor", original_hash, "张医生")
    migrated = CaseRepository(init_database(url))
    assert migrated.get_user_by_username("original-admin").full_name == "信肤管理员"
    assert migrated.get_user_by_username("original-admin").password_hash == original_hash
    assert migrated.get_user_by_username("doctor").full_name == "张医生"


def test_password_session_and_patient_link(create_visit, test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    encoded = hash_password("doctor-password")
    assert verify_password("doctor-password", encoded)
    assert not verify_password("wrong", encoded)
    user = repository.create_user("doctor", encoded, "测试医生")
    with repository.sessions.begin() as db:
        db.get(UserRecord, user.id).role = "clinician"
    logged_in = login(repository, "doctor", "doctor-password")
    assert logged_in is not None
    token, public_user = logged_in
    assert public_user["role"] == "admin"
    assert repository.get_session_user(token_hash(token), __import__("datetime").datetime.utcnow()) is not None

    case_id = create_visit(repository, user.id, outpatient_no="OP-001", lesion_site="左前臂")
    assert repository.get_case_patient(case_id)["name"] == "测试患者"
    assert repository.case_belongs_to_user(case_id, user.id)
