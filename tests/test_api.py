import json
import uuid
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
H = {"X-API-Key": "test-key"}
UUID_404 = "00000000-0000-0000-0000-000000000000"


# ---------- helpers ----------
def make_session(key=H):
    return client.post("/sessions", headers=key).json()["id"]


def fake_stream():
    """Simulates the Groq streaming generator."""
    yield "Hello"
    yield " world"
    yield {"__usage__": {"input_tokens": 10, "output_tokens": 3}}


# ---------- 1. AUTH ----------
def test_missing_api_key_rejected():
    assert client.post("/sessions").status_code == 401

def test_wrong_api_key_rejected():
    assert client.post("/sessions", headers={"X-API-Key": "nope"}).status_code == 401

def test_valid_key_accepted():
    r = client.post("/sessions", headers=H)
    assert r.status_code == 201
    assert "id" in r.json()

def test_unknown_session_404():
    assert client.get(f"/sessions/{UUID_404}/messages", headers=H).status_code == 404


# ---------- 2. SESSION ISOLATION ----------
def test_messages_scoped_to_session():
    s1, s2 = make_session(), make_session()
    with patch("app.main.chat_completion", return_value="reply1"):
        client.post(f"/sessions/{s1}/messages", headers=H, json={"content": "for s1"})
    msgs1 = client.get(f"/sessions/{s1}/messages", headers=H).json()
    msgs2 = client.get(f"/sessions/{s2}/messages", headers=H).json()
    assert len(msgs1) == 2                      # user + assistant
    assert msgs2 == []                          # session 2 untouched
    assert all(m["content"] == "reply1" or m["content"] == "for s1" for m in msgs1)

def test_streaming_endpoint_checks_owner():
    # key B cannot chat in key A's session
    s = client.post("/sessions", headers={"X-API-Key": "key-a"}).json()["id"]
    r = client.post(f"/sessions/{s}/chat",
                    headers={"X-API-Key": "key-b"}, json={"content": "hi"})
    assert r.status_code == 404


# ---------- 3. RATE LIMITING ----------
def test_rate_limit_429_with_retry_after():
    for _ in range(5):                          # limit = 5 (set in conftest)
        s = make_session()
        with patch("app.main.stream_chat_completion", fake_stream):
            r = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "x"})
            assert r.status_code == 200
    s = make_session()
    r = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "one too many"})
    assert r.status_code == 429
    assert r.json() == {"detail": "Rate limit exceeded"}
    assert int(r.headers["Retry-After"]) >= 1

def test_rate_limit_counter_ignores_assistant_messages():
    # only user messages count; assistant reply stored must not push us over
    s = make_session()
    with patch("app.main.stream_chat_completion", fake_stream):
        r1 = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "a"})
        r2 = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "b"})
    assert r1.status_code == r2.status_code == 200


# ---------- 4. MOCKED STREAMING REPLY ----------
def test_chat_streams_deltas_and_persists_reply():
    s = make_session()
    with patch("app.main.stream_chat_completion", fake_stream):
        r = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "hi"})
    assert r.status_code == 200
    events = [json.loads(line.removeprefix("data: "))
              for line in r.text.strip().split("\n\n") if line.startswith("data: ")]
    deltas = "".join(e["content"] for e in events if e["type"] == "delta")
    assert deltas == "Hello world"              # progressive chunks preserved
    assert events[-1]["type"] == "done"
    assert events[-1]["usage"] == {"input_tokens": 10, "output_tokens": 3}

    # reply + tokens persisted in DB
    msgs = client.get(f"/sessions/{s}/messages", headers=H).json()
    assistant = [m for m in msgs if m["role"] == "assistant"]
    assert assistant[0]["content"] == "Hello world"
    assert assistant[0]["tokens"] == 3

def test_chat_records_usage_and_cost():
    s = make_session()
    with patch("app.main.stream_chat_completion", fake_stream):
        client.post(f"/sessions/{s}/chat", headers=H, json={"content": "hi"})
    u = client.get(f"/sessions/{s}/usage", headers=H).json()
    assert u["requests"] == 1
    assert u["input_tokens"] == 10 and u["output_tokens"] == 3
    assert u["total_cost_usd"] > 0

def test_llm_down_returns_friendly_message():
    s = make_session()
    with patch("app.main.stream_chat_completion",
               side_effect=Exception("connection reset")):
        r = client.post(f"/sessions/{s}/chat", headers=H, json={"content": "hi"})
    assert r.status_code == 200                 # stream still opens...
    assert '"type": "error"' in r.text          # ...with a friendly SSE error