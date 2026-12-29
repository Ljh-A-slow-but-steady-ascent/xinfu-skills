from pathlib import Path

from backend.app.database import CaseRepository, init_database


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def test_react_workspace_keeps_navigation_inside_single_page() -> None:
    source = (FRONTEND / "src" / "App.jsx").read_text(encoding="utf-8")
    package = (FRONTEND / "package.json").read_text(encoding="utf-8")

    assert '"react"' in package
    storage = (FRONTEND / "src" / "storage.js").read_text(encoding="utf-8")
    assert 'TOKEN_KEY = "xinfu_auth_token"' in storage
    assert "browserStorage.getItem(TOKEN_KEY)" in source
    assert "/v1/auth/me" in (FRONTEND / "src" / "api.js").read_text(encoding="utf-8")
    assert "function WorkspaceDrawer" in source
    assert "<WorkspaceNavigation" in source
    assert 'window.addEventListener("popstate", restore)' in source
    assert 'window.addEventListener("hashchange", restore)' in source
    assert "window.history.pushState" in source
    assert "CaseAssistantPicker" in source
    assert '"#case-assistant"' in source
    assert "最近对话" not in source
    assert "推理模式" not in source
    assert 'target="_top"' not in source


def test_case_summaries_never_expose_local_image_paths(tmp_path: Path, create_visit, test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    image = tmp_path / "lesion.png"
    image.write_bytes(b"image")
    case_id = create_visit(repository, image=image)

    summaries = repository.list_cases()

    assert summaries[0]["case_id"] == case_id
    assert "local_image_path" not in summaries[0]


def test_workspace_folder_case_edit_and_placement(create_visit, test_database_url) -> None:
    repository = CaseRepository(init_database(test_database_url))
    user = repository.create_user("doctor", "hash", "医生")
    case_id = create_visit(repository, user.id, name="原始姓名", sex="女", age=36,
                           outpatient_no="OP-FOLDER", lesion_site="左前臂", chief_complaint="病灶变化")
    folder = repository.create_folder(user.id, "待复核病例")
    repository.move_workspace_item(user.id, "case", case_id, folder["folder_id"])
    filtered = repository.list_cases(folder_id=folder["folder_id"], user_id=user.id)
    assert [item["case_id"] for item in filtered] == [case_id]

    updated = repository.update_case_record(
        case_id, {"name": "已更新姓名", "lesion_site": "面部"}
    )
    assert updated["name"] == "已更新姓名"
    assert updated["lesion_site"] == "面部"


def test_react_clinical_actions_are_attached_to_the_encounter() -> None:
    source = (FRONTEND / "src" / "App.jsx").read_text(encoding="utf-8")
    encounter = (FRONTEND / "src" / "EncounterView.jsx").read_text(encoding="utf-8")
    assistant = (FRONTEND / "src" / "CaseAssistant.jsx").read_text(encoding="utf-8")
    assistant_window = (FRONTEND / "src" / "CaseAssistantWindow.jsx").read_text(encoding="utf-8")
    markdown = (FRONTEND / "src" / "RichMarkdown.jsx").read_text(encoding="utf-8")
    assert "导入或新建病例" in assistant
    assert "确认写入" in assistant
    assert "onSource(source)" in assistant
    assert '<CaseAssistant open={assistant.open}' in encounter
    assert "<CaseAssistantWindow " in assistant
    assert "<FloatingWindow.ResizeHandle " in assistant_window
    assert "has-assistant" not in encounter
    assert 'role="dialog"' in assistant_window
    assert "分析照片" in encounter
    assert 'path + "/materials/" + materialId + "/analyze"' in encounter
    documents = (FRONTEND / "src" / "DocumentLibrary.jsx").read_text(encoding="utf-8")
    assert 'documentsPath + "/upload"' in documents
    assert "/v1/workspace/folders" in documents
    assert 'initialMaterial={view.material}' in source
    assert '本次就诊文档' in encounter
    assert 'import("./RichMarkdown")' in source
    assert "function SecureMarkdownImage" in markdown
    assert "图片加载中" in markdown
    assert "fetchBlob(text, token)" in markdown
    assert "确认删除报告" not in source
