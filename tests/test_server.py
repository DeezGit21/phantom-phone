"""Tests for the gateway server (MockProvider + TestClient, no device)."""
import pytest
from fastapi.testclient import TestClient

from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import PhoneEvent
from phantom_phone.server.app import create_app

TOKEN = "test-token-123"
SCRIPT = {
    "home": {
        "package": "com.launcher",
        "elements": [
            {"id": 0, "text": "YouTube", "content_desc": "next:video",
             "bounds": [0, 0, 100, 50], "clickable": True},
        ],
    },
    "video": {"package": "com.google.android.youtube", "elements": []},
}


def client(token: str | None = TOKEN) -> TestClient:
    app = create_app(MockProvider(SCRIPT, start="home"), token)
    return TestClient(app)


def auth(headers=None):
    return {"Authorization": f"Bearer {TOKEN}", **(headers or {})}


def test_health_is_open():
    r = client().get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_authed_routes_reject_missing_token():
    c = client()
    for method, path in (("get", "/status"), ("get", "/screenshot"), ("get", "/ui-tree"),
                         ("post", "/action"), ("get", "/events"), ("post", "/events")):
        kwargs = {"json": {}} if method == "post" else {}
        r = getattr(c, method)(path, **kwargs)
        assert r.status_code == 403, f"{method} {path}"


def test_authed_routes_reject_wrong_token():
    assert client().get("/status", headers={"Authorization": "Bearer wrong"}).status_code == 403


def test_fails_closed_when_token_unset():
    c = client(token=None)
    assert c.get("/status", headers={"Authorization": "Bearer anything"}).status_code == 403


def test_status_and_ui_tree_with_token():
    c = client()
    status = c.get("/status", headers=auth()).json()
    assert status["current_app"] == "com.launcher"
    tree = c.get("/ui-tree", headers=auth()).json()
    assert tree["elements"][0]["text"] == "YouTube"


def test_screenshot_content_type():
    r = client().get("/screenshot", headers=auth())
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"


def test_action_tap_navigates():
    c = client()
    r = c.post("/action", headers=auth(), json={"type": "tap", "params": {"x": 50, "y": 25}})
    assert r.json()["ok"] is True
    assert c.get("/status", headers=auth()).json()["current_app"] == "com.google.android.youtube"


def test_action_bad_body_is_422():
    assert client().post("/action", headers=auth(), json={}).status_code == 422


def test_events_drain_and_ingest_roundtrip():
    c = client()
    r = c.post("/events", headers=auth(),
               json={"type": "notification", "package": "com.bank", "text": "Payment posted"})
    assert r.json()["ok"] is True
    drained = c.get("/events", headers=auth()).json()["events"]
    assert len(drained) == 1 and drained[0]["text"] == "Payment posted"
    assert c.get("/events", headers=auth()).json()["events"] == []
