import logging

from fastapi import FastAPI

from app import __version__
from app.api.health import router as health_router
from app.config import get_settings

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(
    title=settings.app_name,
    version=__version__,
    description=(
        "Legal information about Belgian residential rental law (federal, Brussels, Flanders, Wallonia). "
        "General information only; not legal advice."
    ),
    # Interactive docs only outside production.
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url=None,
)

app.include_router(health_router)
