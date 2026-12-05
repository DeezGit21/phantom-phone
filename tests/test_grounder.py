"""Tests for grounder parsing and error handling (no network, no API key)."""
import json

import httpx
import pytest

from phantom_phone.agent.grounder import (
    Decision,
    FakeGrounder,
    GrounderError,
    OpenRouterGrounder,
    _parse_decision,
)
from phantom_phone.protocol import Action, Element, UiTree


def test_fake_grounder_returns_script_and_records_calls():
    g = FakeGrounder([Decision(action=Action.tap(1, 2), done=False, thought="t")])
    d = g.decide("goal", [], UiTree([], "a"), b"png")
    assert d.action == Action.tap(1, 2)
    assert g.calls[0]["activity"] == "a"


def test_parse_decision_plain_json():
    d = _parse_decision(json.dumps({"action": {"type": "tap", "params": {"x": 1, "y": 2}},
                                    "done": False, "answer": "", "thought": "tap it"}))
    assert d.action == Action.tap(1, 2)
    assert not d.done


def test_parse_decision_fenced_json():
    raw = "```json\n{\"action\": null, \"done\": true, \"answer\": \"did it\", \"thought\": \"ok\"}\n```"
    d = _parse_decision(raw)
    assert d.done and d.answer == "did it" and d.action is None


def test_parse_decision_garbage_raises():
    with pytest.raises(GrounderError):
        _parse_decision("I cannot do that, sorry.")


def _grounded_with(handler) -> OpenRouterGrounder:
    transport = httpx.MockTransport(handler)
    g = OpenRouterGrounder(model="test-model", api_key="k")
    # swap in the mock transport by constructing a client-aware poster
    g._client = httpx.Client(transport=transport)  # type: ignore[attr-defined]
    return g


def test_openrouter_valid_response():
    body = {"choices": [{"message": {"content": json.dumps(
        {"action": {"type": "launch", "params": {"package": "com.yt"}}, "done": False})}}]}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer k"
        payload = json.loads(request.content)
        assert payload["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png")
        return httpx.Response(200, json=body)

    g = _grounded_with(handler)
    # _client is used when present
    d = g.decide("open youtube", [], UiTree([], "a"), b"\x89PNG")
    assert d.action == Action.launch("com.yt")


def test_openrouter_http_error_is_typed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    g = _grounded_with(handler)
    with pytest.raises(GrounderError):
        g.decide("g", [], UiTree([], "a"), b"\x89PNG")
