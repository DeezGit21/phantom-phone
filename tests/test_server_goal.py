"""Hermetic tests for the /goal endpoints (fake grounder, MockProvider, no device)."""
import time

import pytest
from fastapi.testclient import TestClient

import phantom_phone.agent.grounder as grounder_module
import phantom_phone.server.app as app_module
from phantom_phone.agent.grounder import Decision, FakeGrounder
from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import Action
from phantom_phone.server.app import create_app
from tests.test_server import SCRIPT, TOKEN


def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def wait_status(c: TestClient, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        st = c.get("/goal/status", headers=auth()).json()
        if not st["running"]:
            return st
        time.sleep(0.05)
    pytest.fail("goal never finished")


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-openrouter-key")
    return TestClient(create_app(MockProvider(SCRIPT, start="home"), TOKEN))


def test_goal_requires_token(client):
    assert client.post("/goal", json={"goal": "x"}).status_code == 403
    assert client.get("/goal/status").status_code == 403


def test_goal_requires_openrouter_key(client, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    r = client.post("/goal", headers=auth(), json={"goal": "open the launcher"})
    assert r.status_code == 503


def test_goal_validation(client):
    assert client.post("/goal", headers=auth(), json={}).status_code == 400
    assert client.post("/goal", headers=auth(), json={"goal": "g", "autonomy": "yolo"}).status_code == 422
    assert client.post("/goal", headers=auth(), json={"goal": "g", "max_steps": "many"}).status_code == 422


def test_goal_runs_to_completion_and_streams_steps(client, monkeypatch):
    decisions = [
        Decision(action=Action(type="tap", params={"x": 50, "y": 25}),
                 done=False, thought="launch the app"),
        Decision(action=None, done=True, answer="App is open"),
    ]
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: FakeGrounder(list(decisions)))
    c = client
    r = c.post("/goal", headers=auth(), json={"goal": "open YouTube"})
    assert r.json()["started"] is True
    st = wait_status(c)
    assert st["ok"] is True and st["answer"] == "App is open"
    assert [s["step"] for s in st["steps"]] == [1, 2]
    assert st["steps"][0]["thought"] == "launch the app"
    assert st["steps"][0]["action"] == {"type": "tap", "params": {"x": 50, "y": 25}}
    assert st["steps"][1]["action"] is None and st["steps"][1]["thought"] == "done"
    # side effect visible through /status: the tap moved the mock device
    assert c.get("/status", headers=auth()).json()["current_app"] == "com.google.android.youtube"


def test_goal_worker_failure_is_recorded(client, monkeypatch):
    # grounder with no scripted decisions -> IndexError -> worker records the failure
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: FakeGrounder([]))
    c = client
    assert c.post("/goal", headers=auth(), json={"goal": "g1"}).status_code == 200
    st = wait_status(c)
    assert st["ok"] is False and "server error" in st["answer"]


def test_goal_rejects_concurrent_runs(client, monkeypatch):
    import threading

    release = threading.Event()

    class SlowGrounder(FakeGrounder):
        def decide(self, *a, **kw):
            release.wait(3.0)
            return super().decide(*a, **kw)

    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: SlowGrounder([Decision(action=None, done=True, answer="done")]))
    c = client
    assert c.post("/goal", headers=auth(), json={"goal": "g1"}).status_code == 200
    assert c.post("/goal", headers=auth(), json={"goal": "g2"}).status_code == 409
    release.set()
    st = wait_status(c)
    assert st["ok"] is True
