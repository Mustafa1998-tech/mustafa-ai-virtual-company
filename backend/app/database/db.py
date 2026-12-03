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
    columns = {
        "department": "VARCHAR(120) NOT NULL DEFAULT ''",
        "description": "TEXT NOT NULL DEFAULT ''",
        "workspace_path": "VARCHAR(300) NOT NULL DEFAULT ''",
        "provisioning_status": "VARCHAR(32) NOT NULL DEFAULT 'seeded'",
        "archived": "BOOLEAN NOT NULL DEFAULT 0",
        "is_manager": "BOOLEAN NOT NULL DEFAULT 0",
        "office_type": "VARCHAR(24) NOT NULL DEFAULT 'shared'",
    }
    existing = {column["name"] for column in inspect(engine).get_columns("employees")}
    with engine.begin() as connection:
        for name, definition in columns.items():
            if name not in existing:
                connection.execute(text(f'ALTER TABLE employees ADD COLUMN "{name}" {definition}'))
