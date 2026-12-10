from fastapi.testclient import TestClient

from app.main import app


def test_health():
    with TestClient(app) as c:
        r = c.get("/api/health")
        assert r.status_code == 200
        assert "llm" in r.json()


def test_chat_echo_stream():
    with TestClient(app) as c:
        r = c.post("/api/chat", json={"user_id": "u1", "message": "hello"})
        assert r.status_code == 200
        assert "event: final" in r.text
        assert "event: route" in r.text
