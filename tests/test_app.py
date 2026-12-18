import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import main


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(main, "engine", engine)
    with TestClient(main.app) as client:
        yield client
    engine.dispose()


def token(c, path="/"):
    page = c.get(path).text
    match = re.search('name="token" value="([^"]+)"', page)
    if not match:
        page = c.get("/register").text
        match = re.search('name="token" value="([^"]+)"', page)
    return match.group(1)


def register(c, name="student"):
    return c.post(
        "/register",
        data={
            "name": name,
            "password": "secure-pass-123",
            "token": token(c, "/register"),
        },
        follow_redirects=False,
    )


def test_registration_duplicate_and_login(client):
    assert register(client).status_code == 303
    assert client.get("/api/notes").json() == []
    client.post("/logout", data={"token": token(client)})
    assert client.get("/api/notes").status_code == 401
    assert register(client).status_code == 409
    assert (
        client.post(
            "/login",
            data={
                "name": "student",
                "password": "wrong-password",
                "token": token(client, "/login"),
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/login",
            data={
                "name": "student",
                "password": "secure-pass-123",
                "token": token(client, "/login"),
            },
            follow_redirects=False,
        ).status_code
        == 303
    )
    with main.Session(main.engine) as db:
        user = db.scalar(main.select(main.User))
        assert user.password != "secure-pass-123"


def test_crud_and_escaping(client):
    register(client)
    assert (
        client.post(
            "/notes",
            data={"title": "<script>", "body": "Text", "token": token(client)},
            follow_redirects=False,
        ).status_code
        == 303
    )
    note = client.get("/api/notes").json()[0]
    assert "&lt;script&gt;" in client.get("/").text
    assert (
        client.post(
            f"/notes/{note['id']}",
            data={"title": "Updated", "body": "Changed", "token": token(client)},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert client.get("/api/notes").json()[0]["body"] == "Changed"
    assert (
        client.post(
            f"/notes/{note['id']}/delete",
            data={"token": token(client)},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert client.get("/api/notes").json() == []


def test_ownership(client):
    register(client, "alice")
    client.post(
        "/notes", data={"title": "Private", "body": "Secret", "token": token(client)}
    )
    note_id = client.get("/api/notes").json()[0]["id"]
    client.post("/logout", data={"token": token(client)})
    register(client, "bob")
    assert client.get("/api/notes").json() == []
    assert (
        client.post(
            f"/notes/{note_id}",
            data={"title": "Stolen", "body": "x", "token": token(client)},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/notes/{note_id}/delete", data={"token": token(client)}
        ).status_code
        == 404
    )


def test_validation_csrf(client):
    assert (
        client.post(
            "/register",
            data={"name": "valid", "password": "secure-pass-123", "token": "fake"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/register",
            data={
                "name": "  ",
                "password": "secure-pass-123",
                "token": token(client, "/register"),
            },
        ).status_code
        == 400
    )
    register(client)
    for title, body in [
        (" ", "text"),
        ("ok", " "),
        ("x" * 121, "text"),
        ("ok", "x" * 10001),
    ]:
        assert (
            client.post(
                "/notes", data={"title": title, "body": body, "token": token(client)}
            ).status_code
            == 400
        )
    assert (
        client.post(
            "/notes", data={"title": "ok", "body": "ok", "token": "bad"}
        ).status_code
        == 403
    )


def test_unicode_csrf_and_literal_placeholder(client):
    register(client)
    assert (
        client.post(
            "/notes", data={"title": "ok", "body": "ok", "token": "неверный"}
        ).status_code
        == 403
    )
    client.post(
        "/notes",
        data={
            "title": "Literal {csrf}",
            "body": "Keep {csrf} text",
            "token": token(client),
        },
    )
    assert "Literal {csrf}" in client.get("/").text
    assert "Keep {csrf} text" in client.get("/").text
    assert client.get("/api/notes").json()[0]["body"] == "Keep {csrf} text"
