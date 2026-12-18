"""Integration-test infrastructure: a real, isolated MongoDB database and
the FastAPI app driven in-process (no live uvicorn server needed) via
httpx's ASGI transport.

Key design choices
-------------------
- **Real MongoDB, not a mock.** This app leans on Motor/PyMongo query and
  aggregation behavior (unique indexes, `$group`, `$in`, etc.) throughout
  its controllers. A mock would only prove the mock works. The suite uses
  a dedicated `mmm_optima_test` database on the same local MongoDB instance
  dev already runs, and wipes every collection between tests.
- **In-process ASGI, not a subprocess server.** `httpx.AsyncClient` +
  `ASGITransport(app=app)` calls the FastAPI app directly in the test
  process. This also means `BackgroundTasks` (used for model fitting) run
  to completion *before* the request returns — no polling loop needed in
  tests, unlike the live `tests/verification/*.py` scripts which talk to a
  real running server.
- **BayesianMMM forced, not real Meridian HMC.** Training a real Meridian
  model takes minutes; BayesianMMM (MAP+Laplace) takes seconds and is
  fitted with the exact same downstream API contract. The `force_bayesian`
  autouse fixture patches `_MERIDIAN_AVAILABLE` off for the whole
  integration suite. Meridian's own fitting path is exercised separately
  by the live scripts in tests/verification/.
"""
from __future__ import annotations

from typing import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from motor.motor_asyncio import AsyncIOMotorClient

import app.core.database as db_module
from app.core.database import ensure_indexes, get_database
from app.main import app

TEST_DB_NAME = "mmm_optima_test"


@pytest_asyncio.fixture(scope="session")
async def _test_db_connection() -> AsyncIterator:
    """Session-scoped Motor client pointed at the isolated test database.

    Also wires it into app.core.database's module-level singleton so any
    code path that calls get_database() directly (outside the FastAPI
    dependency graph, e.g. ensure_indexes()) still lands on the test DB.
    """
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    database = client[TEST_DB_NAME]
    db_module._state.client = client
    db_module._state.database = database
    await ensure_indexes()
    yield database
    await client.drop_database(TEST_DB_NAME)
    client.close()


@pytest_asyncio.fixture(autouse=True)
async def _clean_db(_test_db_connection):
    """Wipe every collection after each test so tests never see each
    other's data, without paying to recreate indexes every time."""
    yield
    for name in await _test_db_connection.list_collection_names():
        if not name.startswith("system."):
            await _test_db_connection[name].delete_many({})


@pytest.fixture(autouse=True)
def force_bayesian_backend(monkeypatch):
    """Force the fast MAP+Laplace fallback for every integration test —
    see module docstring. Meridian's real HMC path is covered by the live
    tests/verification/*.py scripts instead (minutes per run, needs a
    live server, not suitable for a suite meant to run on every change)."""
    import app.services.mmm_model.meridian_service as meridian_service_module
    monkeypatch.setattr(meridian_service_module, "_MERIDIAN_AVAILABLE", False)


@pytest_asyncio.fixture
async def client(_test_db_connection) -> AsyncIterator[AsyncClient]:
    """Unauthenticated async client talking to the app in-process."""
    app.dependency_overrides[get_database] = lambda: _test_db_connection
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver/api/v1") as ac:
        yield ac
    app.dependency_overrides.clear()


async def _register_and_login(client: AsyncClient, email: str, username: str, password: str = "StrongPass123!") -> str:
    resp = await client.post("/auth/register", json={"email": email, "username": username, "password": password})
    assert resp.status_code == 201, resp.text
    resp = await client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest_asyncio.fixture
async def auth_headers(client: AsyncClient) -> dict:
    """A fresh registered+logged-in user's Authorization header."""
    token = await _register_and_login(client, "user1@example.com", "user1")
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def other_auth_headers(client: AsyncClient) -> dict:
    """A second, distinct user — for cross-tenant ownership-isolation tests."""
    token = await _register_and_login(client, "user2@example.com", "user2")
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def project(client: AsyncClient, auth_headers: dict) -> dict:
    resp = await client.post("/projects", json={"name": "Test Project"}, headers=auth_headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest_asyncio.fixture
async def dataset(client: AsyncClient, auth_headers: dict, project: dict) -> dict:
    """A small (52-period) dummy dataset — enough for BayesianMMM to fit,
    too short to trigger the trend+seasonal baseline path (kept fast)."""
    resp = await client.post(
        f"/projects/{project['id']}/dummy", json={"n_periods": 52}, headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest_asyncio.fixture
async def trained_run(client: AsyncClient, auth_headers: dict, project: dict, dataset: dict) -> dict:
    """A fully-trained model run (BayesianMMM, fast) ready for
    forecasting/scenario/optimize tests. Background fitting completes
    synchronously under the ASGI transport, so this comes back already
    TRAINED -- no polling."""
    resp = await client.post(
        f"/projects/{project['id']}/runs",
        json={"name": "Test Run", "dataset_id": dataset["id"], "auto_fit": True,
              "config": {"profile": "quick"}},
        headers=auth_headers,
    )
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["id"]

    resp = await client.get(f"/runs/{run_id}", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "trained", f"run did not train synchronously: {body}"
    return body
