import os
os.environ.setdefault("API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL",
    "postgresql+psycopg2://chat_user:chat_pass@localhost:5432/chat_db")
os.environ.setdefault("RATE_LIMIT_MESSAGES", "3")

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
H = {"X-API-Key": "test-key"}

def test_rate_limit_429():
    for i in range(3):
        s = client.post("/sessions", headers=H).json()["id"]
        r = client.post(f"/sessions/{s}/chat", headers=H, json={"content": f"msg {i}"})
        assert r.status_code == 200

    s = client.post("/sessions", headers=H).json()["id"]
    r = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "msg 4"})
    assert r.status_code == 429
    assert r.json() == {"detail": "Rate limit exceeded"}
    assert "Retry-After" in r.headers

def test_session_isolation():
    a, b = {"X-API-Key": "key-a"}, {"X-API-Key": "key-b"}
    sa = client.post("/sessions", headers=a).json()["id"]
    r = client.post(f"/sessions/{sa}/messages", headers=b, json={"content": "hi"})
    assert r.status_code == 404