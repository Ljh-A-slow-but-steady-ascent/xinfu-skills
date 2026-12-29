from __future__ import annotations

from pathlib import Path
import shutil

from backend.app.database import CaseRepository


class CaseService:
    def __init__(self, repository: CaseRepository | None = None, data_root: Path | None = None) -> None:
        self.repository = repository or CaseRepository()
        self.data_root = data_root or Path(__file__).resolve().parents[3] / "data" / "cases"

    def get_local_image_path(self, case_id: str) -> Path:
        record = self.repository.get_case(case_id)
        if record is None:
            raise KeyError(f"case not found: {case_id}")
        if not record.local_image_path:
            raise KeyError("病例尚未添加图片")
        return Path(record.local_image_path)

    def delete(self, case_id: str, user_id: int) -> None:
        """Delete an owned case and remove only its validated local asset directory."""
        image_path = self.repository.delete_case_record(case_id, user_id=user_id)
        if not image_path:
            return
        case_dir = Path(image_path).resolve().parent
        root = self.data_root.resolve()
        if case_dir != root and root in case_dir.parents:
            shutil.rmtree(case_dir, ignore_errors=True)
