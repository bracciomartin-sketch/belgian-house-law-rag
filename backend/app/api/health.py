"""Health endpoints.

* GET /health       liveness: the process is up. Never touches dependencies.
* GET /health/ready readiness: PostgreSQL and Qdrant reachable, schema migrated,
                    collection created. 503 if any check fails.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app import __version__
from app.database.session import check_database
from app.rag.vector_store import check_qdrant

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class ComponentHealth(BaseModel):
    status: Literal["ok", "degraded", "error"]
    latency_ms: float | None = None
    details: dict = {}
    error: str | None = None


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


class ReadinessResponse(BaseModel):
    status: Literal["ok", "degraded", "error"]
    version: str
    components: dict[str, ComponentHealth]


def _run(check: Callable[[], dict], ready: Callable[[dict], bool]) -> ComponentHealth:
    start = time.perf_counter()
    try:
        details = check()
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
        logger.warning("health check failed: %s", exc)
        # Do not leak connection strings or stack traces to clients.
        return ComponentHealth(status="error", error=type(exc).__name__)
    latency = round((time.perf_counter() - start) * 1000, 1)
    return ComponentHealth(status="ok" if ready(details) else "degraded", latency_ms=latency, details=details)


# Indirection so tests can replace the checks without network access.
CHECKS: dict[str, tuple[Callable[[], dict], Callable[[dict], bool]]] = {
    "postgres": (check_database, lambda d: d.get("schema_revision") is not None),
    "qdrant": (check_qdrant, lambda d: bool(d.get("collection_exists")) and d.get("alias_target") is not None),
}


@router.get("/health", response_model=LivenessResponse)
def liveness() -> LivenessResponse:
    return LivenessResponse(status="ok", version=__version__)


@router.get("/health/ready", response_model=ReadinessResponse)
def readiness(response: Response) -> ReadinessResponse:
    components = {name: _run(check, ready) for name, (check, ready) in CHECKS.items()}
    states = {c.status for c in components.values()}
    overall = "error" if "error" in states else "degraded" if "degraded" in states else "ok"
    if overall != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status=overall, version=__version__, components=components)
