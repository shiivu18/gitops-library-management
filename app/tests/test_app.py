import os, sys, tempfile
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import create_app


@pytest.fixture()
def client():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    app = create_app(path)
    app.config["TESTING"] = True
    yield app.test_client()
    os.remove(path)


def test_health(client):
    assert client.get("/healthz").get_json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 200


def test_index_renders(client):
    assert client.get("/").status_code == 200


def test_full_flow(client):
    b = client.post("/api/books", json={"title": "Clean Code", "author": "R. Martin", "copies": 1})
    m = client.post("/api/members", json={"name": "Asha", "email": "asha@example.com"})
    assert b.status_code == 201 and m.status_code == 201
    loan = client.post("/api/issue", json={"book_id": b.get_json()["id"], "member_id": m.get_json()["id"]})
    assert loan.status_code == 201
    # no copies left
    again = client.post("/api/issue", json={"book_id": b.get_json()["id"], "member_id": m.get_json()["id"]})
    assert again.status_code == 409
    assert client.post(f"/api/return/{loan.get_json()['loan_id']}").status_code == 200
    assert client.get("/api/books").get_json()[0]["available"] == 1


def test_duplicate_member(client):
    client.post("/api/members", json={"name": "A", "email": "a@x.com"})
    assert client.post("/api/members", json={"name": "B", "email": "a@x.com"}).status_code == 409


def test_validation(client):
    assert client.post("/api/books", json={"title": "x"}).status_code == 400
