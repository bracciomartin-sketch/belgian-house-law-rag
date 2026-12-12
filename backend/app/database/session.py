from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": max(1, int(settings.health_check_timeout_seconds))},
    )


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with factory() as session:
        yield session


def check_database() -> dict:
    """Return connectivity and migration state. Raises on connection failure."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
        server_version = conn.execute(text("SHOW server_version")).scalar_one()
        has_alembic = conn.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")).scalar_one()
        revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar() if has_alembic else None
    return {"server_version": server_version, "schema_revision": revision}
