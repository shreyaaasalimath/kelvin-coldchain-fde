"""Test fixtures. Tests run against a real Postgres (kelvin_test) and Redis — no DB mocks.

The mock enterprise app is served in-process through httpx.ASGITransport, so integration tests need
no network ports. A session fixture migrates, seeds both tenants and runs the pipeline once.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("KELVIN_DATABASE_URL", "postgresql+psycopg://kelvin_app:kelvin_app@localhost:5432/kelvin_test")
os.environ.setdefault("KELVIN_ADMIN_DATABASE_URL", "postgresql+psycopg://kelvin:kelvin@localhost:5432/kelvin_test")
os.environ.setdefault("KELVIN_REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("KELVIN_DROP_DIR", "/tmp/kelvin_test_drop")
os.environ["MOCK_LOGGER_RPM"] = "100000"
sys.path.insert(0, str(ROOT))

from mock_enterprise.app import app as mock_app  # noqa: E402
from mock_enterprise.app import reset_state  # noqa: E402

MOCK_BASE = "http://localhost:9100"


def mock_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=MOCK_BASE)


@pytest.fixture(scope="session", autouse=True)
def pipeline():
    from sqlalchemy import create_engine, text
    eng = create_engine(os.environ["KELVIN_ADMIN_DATABASE_URL"])
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    eng.dispose()
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT / "backend", check=True,
                   env=os.environ.copy(), capture_output=True)
    import redis
    redis.Redis.from_url(os.environ["KELVIN_REDIS_URL"]).flushdb()
    from kelvin.seed import main as seed_main
    sys.argv = ["seed", "--reset"]
    seed_main()

    # Route every outbound httpx call made by Kelvin adapters to the in-process mock.
    import kelvin.ingestion.adapters as ing
    import kelvin.integrations.outbox as ob
    import kelvin.workflow.decisions as dec
    orig_init = httpx.AsyncClient.__init__

    def patched(self, *a, **kw):
        if "transport" not in kw:
            kw["transport"] = httpx.ASGITransport(app=mock_app)
        orig_init(self, *a, **kw)
    httpx.AsyncClient.__init__ = patched
    _ = (ing, ob, dec)
    from kelvin.worker import drain
    asyncio.run(drain())
    yield
    httpx.AsyncClient.__init__ = orig_init


@pytest.fixture
def mock_state():
    from mock_enterprise.app import STATE
    return STATE


@pytest.fixture(autouse=True)
def _reset_mock_faults():
    from mock_enterprise.app import STATE
    STATE["faults"].clear()
    yield
    STATE["faults"].clear()


@pytest.fixture
def api():
    from fastapi.testclient import TestClient

    from kelvin.api.main import app
    return TestClient(app)


def token(api, user: str) -> dict:
    r = api.post("/api/v1/auth/dev-login", json={"username": user})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


__all__ = ["mock_client", "token", "reset_state"]
