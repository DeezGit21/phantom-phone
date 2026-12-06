"""Tests for /goal/pause, /goal/resume and /goal/cancel (cooperative step-boundary control)."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

import phantom_phone.agent.grounder as grounder_module
from phantom_phone.agent.grounder import Decision, Grounder
from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import Action
from phantom_phone.server.app import create_app
from tests.test_server import SCRIPT, TOKEN


def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


class PairedGrounder(Grounder):
    """Returns the decision paired with each gate, in order; each decide()
    blocks on its gate until the test releases it (synchronises with the worker
    thread so pause/cancel requests land at deterministic points)."""

    def __init__(self, queue: list):
        self.queue = queue

    def decide(self, goal, history, tree, screenshot_png):
        if not self.queue:
            return Decision(action=None, done=True, answer="exhausted")
        gate, decision = self.queue[0]
        gate.wait(timeout=5)
        self.queue.pop(0)
        return decision


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-openrouter-key")
    return TestClient(create_app(MockProvider(SCRIPT, start="home"), TOKEN))


def wait_for(c: TestClient, pred, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    st = {}
    while time.monotonic() < deadline:
        st = c.get("/goal/status", headers=auth()).json()
        if pred(st):
            return st
        time.sleep(0.05)
    pytest.fail(f"condition not met in {timeout}s; last status: {st}")


def tap_decision():
    # (50, 25) hits YouTube on the mock home screen; after the first tap the
    # mock is on the video screen where the tap fails — either outcome is fine,
    # the test only cares about step-boundary control flow.
    return Decision(action=Action(type="tap", params={"x": 50, "y": 25}),
                    done=False, thought="tap something")


def test_pause_then_resume_finishes(client, monkeypatch):
    queue = []
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: PairedGrounder(queue))
    c = client

    # d1, d2, d3 are taps; d4 (never reached pre-pause) would finish it
    queue.extend([(threading.Event(), tap_decision()),
                  (threading.Event(), tap_decision()),
                  (threading.Event(), tap_decision()),
                  (threading.Event(), Decision(action=None, done=True, answer="all done"))])

    assert c.post("/goal", headers=auth(), json={"goal": "explore"}).json()["started"] is True
    queue[0][0].set()  # release decision 1
    wait_for(c, lambda st: len(st["steps"]) == 1)
    queue[0][0].set()  # release decision 2 (queue[0] was popped)
    wait_for(c, lambda st: len(st["steps"]) == 2)

    # worker is now blocked inside decide() for decision 3; request the pause
    # NOW, then release — the loop must honour it at the NEXT boundary
    assert c.post("/goal/pause", headers=auth()).json()["pausing"] is True
    queue[0][0].set()
    st = wait_for(c, lambda s: s.get("paused") is True and s["running"] is False)
    assert st["ok"] is None
    assert [s["step"] for s in st["steps"]] == [1, 2, 3, 4]  # 3 actions + paused marker
    assert st["steps"][3]["thought"] == "paused"
    assert st["steps_done"] == 3

    # invalid transitions while paused
    assert c.post("/goal/pause", headers=auth()).status_code == 409
    assert c.post("/goal", headers=auth(), json={"goal": "another"}).status_code == 409

    # resume: the remaining decision finishes the goal; numbering continues
    r = c.post("/goal/resume", headers=auth())
    assert r.status_code == 200 and r.json()["steps_done"] == 3
    queue[0][0].set()  # release decision 4 — without this the worker blocks on the gate for its full 5s timeout and races wait_for
    st = wait_for(c, lambda s: s["running"] is False and s.get("paused") is False
                  and s["ok"] is not None)
    assert st["ok"] is True and st["answer"] == "all done"
    assert [s["step"] for s in st["steps"]] == [1, 2, 3, 4, 5]
    assert st["steps"][4]["thought"] == "done"


def test_cancel_while_paused_discards(client, monkeypatch):
    queue = []
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: PairedGrounder(queue))
    c = client
    queue.extend([(threading.Event(), tap_decision()),
                  (threading.Event(), tap_decision())])
    c.post("/goal", headers=auth(), json={"goal": "second"}).raise_for_status()
    queue[0][0].set()
    wait_for(c, lambda st: len(st["steps"]) == 1)
    # worker blocked in decide() for decision 2: pause, release, confirm paused
    c.post("/goal/pause", headers=auth()).raise_for_status()
    queue[0][0].set()
    wait_for(c, lambda s: s.get("paused") is True)

    r = c.post("/goal/cancel", headers=auth())
    assert r.status_code == 200 and r.json()["cancelled"] is True
    st = wait_for(c, lambda s: s.get("paused") is False and s["ok"] is False)
    assert "cancelled" in st["answer"]
    # a cancelled/paused-then-discarded goal frees the slot
    assert c.post("/goal", headers=auth(), json={"goal": "third"}).status_code == 200


def test_cancel_while_running_aborts_at_boundary(client, monkeypatch):
    queue = []
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: PairedGrounder(queue))
    c = client
    queue.extend([(threading.Event(), tap_decision()),
                  (threading.Event(), tap_decision()),
                  (threading.Event(), tap_decision()),
                  (threading.Event(), Decision(action=None, done=True, answer="unreachable"))])

    c.post("/goal", headers=auth(), json={"goal": "third"}).raise_for_status()
    queue[0][0].set()
    wait_for(c, lambda st: len(st["steps"]) == 1)
    queue[0][0].set()
    wait_for(c, lambda st: len(st["steps"]) == 2)
    # worker blocked in decide() for decision 3: cancel, release, and the loop
    # must abort at the next boundary instead of running decision 4
    assert c.post("/goal/cancel", headers=auth()).json()["cancelling"] is True
    queue[0][0].set()
    st = wait_for(c, lambda s: s["running"] is False and s["ok"] is False)
    assert "cancelled by user" in st["answer"]
    assert len([s for s in st["steps"] if s["action"] is not None]) == 3

    # housekeeping: 409s with nothing running or paused
    assert c.post("/goal/pause", headers=auth()).status_code == 409
    assert c.post("/goal/resume", headers=auth()).status_code == 409
    assert c.post("/goal/cancel", headers=auth()).status_code == 409
