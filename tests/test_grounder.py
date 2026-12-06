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


def test_parse_decision_duplicate_objects():
    """Qwen sometimes emits the decision twice — take the first valid object."""
    one = json.dumps({"action": {"type": "tap", "params": {"x": 1, "y": 2}},
                      "done": False, "answer": "", "thought": "a"})
    two = json.dumps({"action": {"type": "tap", "params": {"x": 3, "y": 4}},
                      "done": True, "answer": "done", "thought": "b"})
    d = _parse_decision(one + "\n" + two)
    assert d.action == Action.tap(1, 2) and not d.done


def test_parse_decision_trailing_prose():
    raw = (json.dumps({"action": None, "done": True, "answer": "his card has no email",
                       "thought": "checked the whole card"})
           + "\nNote: I scrolled the contact card fully before concluding.")
    d = _parse_decision(raw)
    assert d.done and d.answer == "his card has no email"


def test_parse_decision_reasoning_object_first():
    """A leading stray JSON object must not shadow the real decision."""
    raw = (json.dumps({"analysis": "home screen visible, contacts not yet open"})
            + json.dumps({"action": {"type": "launch", "params": {"package": "com.yt"}},
                          "done": False, "thought": "go"}))
    d = _parse_decision(raw)
    assert d.action == Action.launch("com.yt") and not d.done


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


def test_openrouter_retries_then_parses():
    """A prose reply is corrected and re-asked; the goal still succeeds."""
    good = json.dumps({"action": {"type": "tap", "params": {"x": 5, "y": 6}},
                       "done": False, "thought": "tap"})
    replies = ["I will press the delete key to remove digits.", good]
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        return httpx.Response(200, json={"choices": [{"message": {"content": replies.pop(0)}}]})

    g = _grounded_with(handler)
    d = g.decide("g", [], UiTree([], "a"), b"\x89PNG")
    assert d.action == Action.tap(5, 6)
    assert len(calls) == 2
    # the retry shows the model its bad reply and demands strict JSON
    assert calls[1]["messages"][2]["role"] == "assistant"
    assert "delete key" in calls[1]["messages"][2]["content"]
    assert calls[1]["messages"][3]["content"].startswith("Your last reply was NOT valid JSON")


def test_openrouter_retry_exhaustion_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "no json here"}}]})

    g = _grounded_with(handler)
    calls = []
    orig_post = g._post
    def counting_post(url, headers, payload):
        calls.append(1)
        return orig_post(url, headers, payload)
    g._post = counting_post  # type: ignore[method-assign]
    with pytest.raises(GrounderError, match="unparseable"):
        g.decide("g", [], UiTree([], "a"), b"\x89PNG")
    assert len(calls) == 3  # initial ask + 2 corrective retries
