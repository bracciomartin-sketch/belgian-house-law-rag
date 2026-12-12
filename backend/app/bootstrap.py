"""One-shot initialisation, run by the `init` service in docker-compose:

1. apply database migrations (alembic upgrade head)
2. register the known sources (idempotent upsert)
3. create the Qdrant collection, payload indexes and alias (idempotent)

Usage: python -m app.bootstrap
"""

import logging
import time
from pathlib import Path

from alembic.config import Config
from sqlalchemy.dialects.postgresql import insert

from alembic import command
from app.database.models import Source
from app.database.session import get_engine
from app.ingestion.connectors.base import SOURCES
from app.rag.vector_store import ensure_legal_collection

logger = logging.getLogger("bootstrap")
BACKEND_DIR = Path(__file__).resolve().parent.parent


def migrate() -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["configure_logger"] = False  # keep our logging config
    command.upgrade(cfg, "head")


def seed_sources() -> int:
    rows = [
        {
            "code": s.code,
            "name": s.name,
            "base_url": s.base_url,
            "access_method": s.access_method.value,
            "is_official_publisher": s.is_official_publisher,
            "terms_url": s.terms_url,
            "notes": s.notes,
        }
        for s in SOURCES.values()
    ]
    stmt = insert(Source).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Source.code],
        set_={
            c: stmt.excluded[c]
            for c in ("name", "base_url", "access_method", "is_official_publisher", "terms_url", "notes")
        },
    )
    with get_engine().begin() as conn:
        conn.execute(stmt)
    return len(rows)


def _retry(fn, what: str, attempts: int = 10, delay: float = 2.0):
    for i in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            if i == attempts:
                raise
            logger.info("%s not ready (%s), retry %d/%d", what, type(exc).__name__, i, attempts)
            time.sleep(delay)


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s %(message)s")
    _retry(migrate, "postgres")
    logger.info("migrations applied")
    logger.info("sources registered: %d", seed_sources())
    logger.info("qdrant collection ready: %s", _retry(ensure_legal_collection, "qdrant"))


if __name__ == "__main__":
    main()
