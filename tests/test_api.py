import os
os.environ.setdefault("API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://chat_user:chat_pass@localhost:5432/chat_test")

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
HEADERS = {"X-API-Key": "test-key"}

def test_auth_required():
    assert client.post("/sessions").status_code == 401
    assert client.get("/sessions/00000000-0000-0000-0000-000000000000/messages").status_code == 401

def test_session_lifecycle():
    r = client.post("/sessions", headers=HEADERS)
    assert r.status_code == 201
    sid = r.json()["id"]

    assert client.get(f"/sessions/{sid}/messages", headers=HEADERS).json() == []
    assert client.delete(f"/sessions/{sid}", headers=HEADERS).status_code == 204
    assert client.get(f"/sessions/{sid}/messages", headers=HEADERS).status_code == 404