from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):  # pragma: no cover - driver hook
    if DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema() -> None:
    """Create new tables and add backwards-compatible columns for existing SQLite DBs."""
    from app.database.models import Base

    Base.metadata.create_all(bind=engine)
    if not DATABASE_URL.startswith("sqlite"):
        return

    migrations: dict[str, dict[str, str]] = {
        "employees": {
            "department": "VARCHAR(120) NOT NULL DEFAULT ''",
            "description": "TEXT NOT NULL DEFAULT ''",
            "workspace_path": "VARCHAR(300) NOT NULL DEFAULT ''",
            "provisioning_status": "VARCHAR(32) NOT NULL DEFAULT 'seeded'",
            "archived": "BOOLEAN NOT NULL DEFAULT 0",
            "is_manager": "BOOLEAN NOT NULL DEFAULT 0",
            "office_type": "VARCHAR(24) NOT NULL DEFAULT 'shared'",
            "origin": "VARCHAR(24) NOT NULL DEFAULT 'seed'",
            "role_key": "VARCHAR(80) NOT NULL DEFAULT ''",
            "lifecycle_status": "VARCHAR(32) NOT NULL DEFAULT 'idle'",
            "goal_id": "VARCHAR(40)",
        },
        "tasks": {
            "pending_action": "TEXT NOT NULL DEFAULT ''",
            "scheduled_at": "DATETIME",
            "workflow_run_id": "VARCHAR(40)",
            "workflow_step_key": "VARCHAR(80)",
            "goal_id": "VARCHAR(40)",
        },
        "workstations": {
            "kind": "VARCHAR(24) NOT NULL DEFAULT 'desk'",
            "label": "VARCHAR(40) NOT NULL DEFAULT ''",
            "color": "VARCHAR(16) NOT NULL DEFAULT ''",
            "goal_id": "VARCHAR(40)",
        },
        "meetings": {
            "agenda": "TEXT NOT NULL DEFAULT ''",
            "minutes": "TEXT NOT NULL DEFAULT ''",
        },
        "messages": {
            "conversation_id": "VARCHAR(40) NOT NULL DEFAULT ''",
            "message_type": "VARCHAR(32) NOT NULL DEFAULT 'direct'",
            "hop_count": "INTEGER NOT NULL DEFAULT 0",
            "parent_message_id": "VARCHAR(40)",
            "idempotency_key": "VARCHAR(120)",
        },
    }
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table, columns in migrations.items():
            if table not in existing_tables:
                continue
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, definition in columns.items():
                if name not in existing:
                    connection.execute(
                        text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {definition}')
                    )
