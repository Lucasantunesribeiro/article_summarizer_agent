"""Database session factory utilities."""

from __future__ import annotations

import os
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock

from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from alembic import command
from db_url import escape_for_alembic_ini, normalize_database_url

DATABASE_URL = normalize_database_url(os.getenv("DATABASE_URL", "sqlite:///./dev.db"))

ENGINE_OPTIONS: dict[str, object] = {"pool_pre_ping": True}
if not DATABASE_URL.startswith("sqlite"):
    # Postgres gerenciado no plano gratuito (Neon/Supabase) derruba conexões
    # ociosas quando suspende o banco: pool pequeno, conexões recicladas e
    # pool_pre_ping para descartar as que morreram.
    ENGINE_OPTIONS.update(
        {
            "pool_size": int(os.getenv("DB_POOL_SIZE", "3")),
            "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "2")),
            "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "280")),
        }
    )

engine = create_engine(DATABASE_URL, **ENGINE_OPTIONS)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
_migration_lock = Lock()


@contextmanager
def session_scope():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Validate database connectivity without mutating the schema."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@lru_cache(maxsize=1)
def upgrade_schema() -> None:
    """Apply Alembic migrations once per process before the app starts serving."""
    if os.getenv("SKIP_DB_MIGRATIONS_ON_STARTUP", "").lower() == "true":
        return

    with _migration_lock:
        project_root = Path(__file__).resolve().parent
        alembic_cfg = AlembicConfig(str(project_root / "alembic.ini"))
        alembic_cfg.set_main_option("sqlalchemy.url", escape_for_alembic_ini(DATABASE_URL))
        # O app já configurou o log (JSON com request_id); ver alembic/env.py.
        alembic_cfg.attributes["configure_logger"] = False
        command.upgrade(alembic_cfg, "head")
        engine.dispose()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
