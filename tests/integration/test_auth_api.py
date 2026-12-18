"""Integration tests for registration, login, profile, and password change."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


class TestRegisterAndLogin:
    async def test_register_then_login_succeeds(self, client):
        resp = await client.post("/auth/register", json={
            "email": "alice@example.com", "username": "alice", "password": "StrongPass123!",
        })
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["email"] == "alice@example.com"
        assert body["username"] == "alice"
        assert "hashed_password" not in body  # never leak the hash

        resp = await client.post("/auth/login", json={"email": "alice@example.com", "password": "StrongPass123!"})
        assert resp.status_code == 200
        assert "access_token" in resp.json()

    async def test_duplicate_email_rejected(self, client):
        await client.post("/auth/register", json={"email": "bob@example.com", "username": "bob1", "password": "StrongPass123!"})
        resp = await client.post("/auth/register", json={"email": "bob@example.com", "username": "bob2", "password": "StrongPass123!"})
        assert resp.status_code == 409

    async def test_duplicate_username_rejected(self, client):
        await client.post("/auth/register", json={"email": "carol1@example.com", "username": "carol", "password": "StrongPass123!"})
        resp = await client.post("/auth/register", json={"email": "carol2@example.com", "username": "carol", "password": "StrongPass123!"})
        assert resp.status_code == 409

    async def test_wrong_password_rejected(self, client):
        await client.post("/auth/register", json={"email": "dave@example.com", "username": "dave", "password": "StrongPass123!"})
        resp = await client.post("/auth/login", json={"email": "dave@example.com", "password": "WrongPassword!"})
        assert resp.status_code == 401

    async def test_nonexistent_user_rejected(self, client):
        resp = await client.post("/auth/login", json={"email": "nobody@example.com", "password": "whatever123"})
        assert resp.status_code == 401

    async def test_unauthenticated_request_rejected(self, client):
        resp = await client.get("/projects")
        assert resp.status_code in (401, 403)


class TestProfile:
    async def test_me_returns_the_authenticated_user(self, client, auth_headers):
        resp = await client.get("/auth/me", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["email"] == "user1@example.com"

    async def test_update_full_name(self, client, auth_headers):
        resp = await client.put("/auth/me", json={"full_name": "New Name"}, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["full_name"] == "New Name"

    async def test_update_to_email_already_in_use_rejected(self, client, auth_headers, other_auth_headers):
        # other_auth_headers belongs to user2@example.com
        resp = await client.put("/auth/me", json={"email": "user2@example.com"}, headers=auth_headers)
        assert resp.status_code == 409


class TestChangePassword:
    async def test_wrong_current_password_rejected(self, client, auth_headers):
        resp = await client.post("/auth/password", json={
            "current_password": "NotTheRealPassword", "new_password": "BrandNewPass123!",
        }, headers=auth_headers)
        assert resp.status_code == 400

    async def test_successful_change_then_old_password_stops_working(self, client, auth_headers):
        resp = await client.post("/auth/password", json={
            "current_password": "StrongPass123!", "new_password": "BrandNewPass123!",
        }, headers=auth_headers)
        assert resp.status_code == 200

        old_login = await client.post("/auth/login", json={"email": "user1@example.com", "password": "StrongPass123!"})
        assert old_login.status_code == 401

        new_login = await client.post("/auth/login", json={"email": "user1@example.com", "password": "BrandNewPass123!"})
        assert new_login.status_code == 200
