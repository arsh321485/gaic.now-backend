import pytest
from rest_framework.test import APIClient


@pytest.fixture
def client():
    return APIClient()


def test_health(client, db):
    res = client.get("/api/v1/health/")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "database": "ok"}


def test_register_login_me(client, db):
    payload = {"username": "alice", "email": "alice@example.com", "password": "S3cure!pass42"}
    assert client.post("/api/v1/auth/register/", payload).status_code == 201

    res = client.post("/api/v1/auth/login/", {"username": "alice", "password": "S3cure!pass42"})
    assert res.status_code == 200
    token = res.json()["access"]

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    me = client.get("/api/v1/auth/me/").json()
    assert me["username"] == "alice"
    assert me["email"] == "alice@example.com"


def test_me_requires_auth(client, db):
    assert client.get("/api/v1/auth/me/").status_code == 401
