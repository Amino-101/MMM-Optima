"""Integration tests for project CRUD and ownership isolation."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


class TestProjectCRUD:
    async def test_create_list_get_update_delete_roundtrip(self, client, auth_headers):
        resp = await client.post("/projects", json={"name": "Q1 Plan", "description": "desc"}, headers=auth_headers)
        assert resp.status_code == 201, resp.text
        project = resp.json()
        assert project["name"] == "Q1 Plan"

        resp = await client.get("/projects", headers=auth_headers)
        assert resp.status_code == 200
        assert any(p["id"] == project["id"] for p in resp.json())

        resp = await client.get(f"/projects/{project['id']}", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["name"] == "Q1 Plan"

        resp = await client.put(f"/projects/{project['id']}", json={"name": "Q1 Plan Updated"}, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["name"] == "Q1 Plan Updated"

        resp = await client.delete(f"/projects/{project['id']}", headers=auth_headers)
        assert resp.status_code == 204

        resp = await client.get(f"/projects/{project['id']}", headers=auth_headers)
        assert resp.status_code == 404

    async def test_missing_name_rejected(self, client, auth_headers):
        resp = await client.post("/projects", json={}, headers=auth_headers)
        assert resp.status_code == 422

    async def test_get_nonexistent_project_404s(self, client, auth_headers):
        resp = await client.get("/projects/000000000000000000000000", headers=auth_headers)
        assert resp.status_code == 404

    async def test_invalid_object_id_does_not_500(self, client, auth_headers):
        resp = await client.get("/projects/not-a-valid-object-id", headers=auth_headers)
        assert resp.status_code in (400, 404, 422)


class TestOwnershipIsolation:
    async def test_user_cannot_see_another_users_project(self, client, auth_headers, other_auth_headers, project):
        resp = await client.get(f"/projects/{project['id']}", headers=other_auth_headers)
        assert resp.status_code == 404

    async def test_user_cannot_delete_another_users_project(self, client, auth_headers, other_auth_headers, project):
        resp = await client.delete(f"/projects/{project['id']}", headers=other_auth_headers)
        assert resp.status_code == 404
        # The project must still exist for its real owner.
        resp = await client.get(f"/projects/{project['id']}", headers=auth_headers)
        assert resp.status_code == 200

    async def test_project_list_is_scoped_to_the_caller(self, client, auth_headers, other_auth_headers, project):
        resp = await client.get("/projects", headers=other_auth_headers)
        assert resp.status_code == 200
        assert all(p["id"] != project["id"] for p in resp.json())
