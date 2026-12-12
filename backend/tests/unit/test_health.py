"""Health endpoint behaviour with the dependency checks replaced (no network)."""

import pytest
from fastapi.testclient import TestClient

from app.api import health
from app.main import app

client = TestClient(app)

PG_OK = {"server_version": "16", "schema_revision": "0001"}
QD_OK = {
    "collection": "legal_chunks_v1",
    "collection_exists": True,
    "alias": "legal_chunks",
    "alias_target": "legal_chunks_v1",
}


def _boom() -> dict:
    raise ConnectionRefusedError("postgresql://user:secret@host")


@pytest.fixture
def checks(monkeypatch):
    def set_checks(pg, qd):
        monkeypatch.setitem(health.CHECKS, "postgres", (pg, health.CHECKS["postgres"][1]))
        monkeypatch.setitem(health.CHECKS, "qdrant", (qd, health.CHECKS["qdrant"][1]))

    return set_checks


def test_liveness_needs_no_dependencies(checks):
    checks(_boom, _boom)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ready_when_all_ok(checks):
    checks(lambda: PG_OK, lambda: QD_OK)
    r = client.get("/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["components"]["postgres"]["details"]["schema_revision"] == "0001"


def test_not_ready_when_database_down_and_no_secret_leak(checks):
    checks(_boom, lambda: QD_OK)
    r = client.get("/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "error"
    assert body["components"]["postgres"]["error"] == "ConnectionRefusedError"
    assert "secret" not in r.text


def test_degraded_when_schema_not_migrated(checks):
    checks(lambda: {**PG_OK, "schema_revision": None}, lambda: QD_OK)
    r = client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["components"]["postgres"]["status"] == "degraded"


def test_degraded_when_collection_missing(checks):
    checks(lambda: PG_OK, lambda: {**QD_OK, "collection_exists": False, "alias_target": None})
    r = client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["status"] == "degraded"
