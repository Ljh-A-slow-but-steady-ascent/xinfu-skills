from __future__ import annotations

import os

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import make_url

from backend.app.database.models import Base


def init_database(database_url: str | None = None) -> Engine:
    database_url = database_url or os.getenv("DERMAGUARD_DATABASE_URL")
    if not database_url:
        raise RuntimeError("请设置 DERMAGUARD_DATABASE_URL 以连接信肤业务数据库")
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("信肤业务数据库需要 PostgreSQL")
    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET full_name = :name WHERE full_name = :old"),
                           {"name": "信肤管理员", "old": "霁肤管理员"})
    if "visit_note_json" not in {c["name"] for c in inspect(engine).get_columns("case_patients")}:
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE case_patients ADD COLUMN visit_note_json TEXT NOT NULL DEFAULT '{}'")
    if "conversation_id" not in {c["name"] for c in inspect(engine).get_columns("encounter_activities")}:
        with engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE encounter_activities ADD COLUMN conversation_id VARCHAR(64)")
    columns = {c["name"] for c in inspect(engine).get_columns("assistant_conversations")}
    with engine.begin() as connection:
        if "deleted_at" not in columns:
            connection.exec_driver_sql("ALTER TABLE assistant_conversations ADD COLUMN deleted_at TIMESTAMP")
        if "base_json" not in columns:
            connection.exec_driver_sql("ALTER TABLE assistant_conversations ADD COLUMN base_json TEXT")
    return engine
