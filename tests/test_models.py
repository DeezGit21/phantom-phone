"""Tests for the vision-model catalog and the /models + per-goal model override."""
import pytest
from fastapi.testclient import TestClient

import phantom_phone.agent.grounder as grounder_module
import phantom_phone.models as models_module
from phantom_phone.agent.grounder import Decision, FakeGrounder
from phantom_phone.models import FALLBACK_MODEL, MODELS, default_model, is_model_slug
from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import Action
from phantom_phone.server.app import create_app
from tests.test_server import SCRIPT, TOKEN


def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-openrouter-key")
    monkeypatch.delenv("PHANTOM_PHONE_VISION_MODEL", raising=False)
    return TestClient(create_app(MockProvider(SCRIPT, start="home"), TOKEN))


def test_slug_validation():
    assert is_model_slug("qwen/qwen4-35b-a3b")
    assert is_model_slug("a/b")
    assert not is_model_slug("no-slash")
    assert not is_model_slug("two/slashes/here")
    assert not is_model_slug("")
    assert not is_model_slug(None)
    assert not is_model_slug("x" * 90 + "/y")
    assert not is_model_slug("vendor/my model")


def test_default_model_env_override(monkeypatch):
    assert default_model() == FALLBACK_MODEL
    monkeypatch.setenv("PHANTOM_PHONE_VISION_MODEL", "qwen/qwen4-35b-a3b")
    assert default_model() == "qwen/qwen4-35b-a3b"


def test_models_endpoint(client):
    r = client.get("/models", headers=auth())
    assert r.status_code == 200
    body = r.json()
    assert body["default"] == FALLBACK_MODEL
    slugs = [m["slug"] for m in body["models"]]
    assert slugs == [m["slug"] for m in MODELS]
    assert FALLBACK_MODEL in slugs
    # every entry carries the display fields the pane picker needs
    for m in body["models"]:
        assert m["label"] and "latency_s" in m and "tested" in m
    assert client.get("/models").status_code == 403


def test_models_endpoint_reports_env_default(client, monkeypatch):
    monkeypatch.setenv("PHANTOM_PHONE_VISION_MODEL", "qwen/qwen4-35b-a3b")
    assert client.get("/models", headers=auth()).json()["default"] == "qwen/qwen4-35b-a3b"


def test_goal_rejects_bad_model(client):
    r = client.post("/goal", headers=auth(), json={"goal": "g", "model": "not a slug"})
    assert r.status_code == 422


def test_goal_records_model_override(client, monkeypatch):
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: FakeGrounder(
                            [Decision(action=None, done=True, answer="done")]))
    r = client.post("/goal", headers=auth(),
                    json={"goal": "do the thing", "model": "xiaomi/mimo-v2.6-flash-mopd"})
    assert r.status_code == 200 and r.json()["model"] == "xiaomi/mimo-v2.6-flash-mopd"
    st = client.get("/goal/status", headers=auth()).json()
    assert st["model"] == "xiaomi/mimo-v2.6-flash-mopd"


def test_goal_defaults_to_default_model(client, monkeypatch):
    captured = {}

    def fake_grounder(model=None, **kw):
        captured["model"] = model
        return FakeGrounder([Decision(action=None, done=True, answer="done")])

    monkeypatch.setattr(grounder_module, "OpenRouterGrounder", fake_grounder)
    r = client.post("/goal", headers=auth(), json={"goal": "go"})
    assert r.json()["model"] == FALLBACK_MODEL
    assert captured["model"] == FALLBACK_MODEL


def test_goal_env_default_used_when_no_override(client, monkeypatch):
    captured = {}

    def fake_grounder(model=None, **kw):
        captured["model"] = model
        return FakeGrounder([Decision(action=None, done=True, answer="done")])

    monkeypatch.setenv("PHANTOM_PHONE_VISION_MODEL", "qwen/qwen4-35b-a3b")
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder", fake_grounder)
    client.post("/goal", headers=auth(), json={"goal": "go"})
    assert captured["model"] == "qwen/qwen4-35b-a3b"


def test_unknown_but_slug_shaped_model_allowed(client, monkeypatch):
    monkeypatch.setattr(grounder_module, "OpenRouterGrounder",
                        lambda **kw: FakeGrounder(
                            [Decision(action=None, done=True, answer="done")]))
    r = client.post("/goal", headers=auth(), json={"goal": "g", "model": "acme/new-hotness-9"})
    assert r.status_code == 200