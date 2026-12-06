"""Grounder: turns observations into the next action decision.

Two implementations: FakeGrounder (scripted, for tests/offline) and
OpenRouterGrounder (vision model via the OpenRouter chat API).
"""
from __future__ import annotations

import base64
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from phantom_phone.protocol import Action, UiTree

SYSTEM_PROMPT = """You are the decision core of a phone-automation agent.
You see the phone's current screen (a UI element dump and a screenshot).
Available actions and params:
  tap {x, y}                       - tap absolute pixel coordinates
  swipe {x1, y1, x2, y2, ms}       - swipe gesture
  text {text}                      - type text into the focused field
  key {code}                       - code is BACK, HOME, or ENTER
  launch {package}                 - launch an app by package name
Respond with ONLY minified JSON, no markdown:
{"action": {"type": "...", "params": {...}}, "done": false, "answer": "", "thought": "..."}
Rules:
- If the goal names an app, start with a launch action.
- Prefer tapping elements you can see in the UI dump (use their bounds' center).
- When the goal is achieved, set done=true and put a short summary in answer.
- If after searching the current screen (and scrolling where the list or card continues) the requested information is NOT present, do not keep searching: set done=true and answer with exactly what you DID find, stating explicitly that the requested item is absent (e.g. 'no email field exists on this contact; only mobile ... and company ... are stored').
- launch actions may fail with a wrong package name on OEM skins; if a launch fails, retry with a vendor-specific package (e.g. com.samsung.android.app.*) or fall back to HOME and the app drawer.
- One action per response."""

# Appended when the model's reply fails to parse as a decision object.
CORRECTION_PROMPT = (
    "Your last reply was NOT valid JSON for the decision schema "
    '({"action": {...}, "done": bool, "answer": str, "thought": str}). '
    "Reply again now with ONLY the JSON decision object, no markdown, no prose."
)


@dataclass
class Decision:
    action: Action | None
    done: bool
    answer: str = ""
    thought: str = ""


class GrounderError(RuntimeError):
    """Raised when the vision model is unreachable or returns unusable output."""


class Grounder(ABC):
    @abstractmethod
    def decide(self, goal: str, history: list[dict], tree: UiTree, screenshot_png: bytes) -> Decision:
        """Decide the next action given the goal, prior steps, and observation."""


class FakeGrounder(Grounder):
    """Returns scripted decisions in order; raises IndexError when exhausted."""

    def __init__(self, decisions: list[Decision]):
        self.decisions = list(decisions)
        self.calls: list[dict] = []

    def decide(self, goal, history, tree, screenshot_png):
        self.calls.append({"goal": goal, "history": list(history), "activity": tree.activity})
        return self.decisions.pop(0)


class OpenRouterGrounder(Grounder):
    def __init__(self, model: str, api_key: str, base_url: str = "https://openrouter.ai/api/v1"):
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    def _post(self, url: str, headers: dict, payload: dict) -> httpx.Response:
        """POST helper; `_client` injection point for tests (MockTransport)."""
        client = getattr(self, "_client", None)
        if client is not None:
            return client.post(url, headers=headers, json=payload)
        return httpx.post(url, headers=headers, json=payload, timeout=60)

    def decide(self, goal, history, tree, screenshot_png):
        b64 = base64.b64encode(screenshot_png).decode()
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _context_text(goal, history, tree)},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64}"},
                    },
                ],
            },
        ]
        # JSON-discipline retries: some models occasionally reply with prose
        # (or truncated JSON) instead of the decision object. Re-ask with the
        # bad reply visible before giving up. HTTP errors still fail fast.
        last_exc: GrounderError | None = None
        for attempt in range(1, 4):
            try:
                resp = self._post(
                    f"{self.base_url}/chat/completions",
                    {"Authorization": f"Bearer {self.api_key}"},
                    {"model": self.model, "messages": messages, "max_tokens": 3000},
                )
                resp.raise_for_status()
            except httpx.HTTPError as exc:
                raise GrounderError(f"vision model unreachable: {exc}") from exc
            try:
                content = resp.json()["choices"][0]["message"]["content"]
            except (KeyError, IndexError, ValueError) as exc:
                raise GrounderError(f"unexpected model response shape: {exc}") from exc
            try:
                return _parse_decision(content)
            except GrounderError as exc:
                last_exc = exc
                messages = messages + [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": CORRECTION_PROMPT},
                ]
        raise last_exc


def _context_text(goal: str, history: list[dict], tree: UiTree) -> str:
    lines = [f"GOAL: {goal}", "", "PRIOR STEPS:"]
    if history:
        for h in history:
            lines.append(f"- {h}")
    else:
        lines.append("- (none yet)")
    lines += ["", "CURRENT SCREEN UI ELEMENTS:"]
    for e in tree.elements:
        l, t, r, b = e.bounds
        label = e.text or e.content_desc or e.cls
        lines.append(f"- id={e.id} '{label}' clickable={e.clickable} bounds=[{l},{t}][{r},{b}]")
    if tree.activity:
        lines.append(f"Activity: {tree.activity}")
    return "\n".join(lines)


def _first_json_object(text: str) -> dict:
    """Decode the first usable JSON object in the text.

    Models occasionally emit the decision twice, wrap it in fences, or trail
    prose after it — spanning from the first '{' to the last '}' only works
    when there is exactly one object. Scan every '{' and raw-decode from there;
    prefer the first object that looks like a decision.
    """
    decoder = json.JSONDecoder()
    fallback: dict | None = None
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if "action" in obj or "done" in obj:
            return obj
        fallback = fallback or obj
    if fallback is not None:
        return fallback
    raise GrounderError(f"unparseable model output: {text[:600]!r}")


def _parse_decision(content: str) -> Decision:
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        payload = _first_json_object(text)
    except GrounderError:
        raise GrounderError(f"unparseable model output: {(content or '')[:600]!r}") from None
    action = None
    if isinstance(payload.get("action"), dict) and payload["action"].get("type"):
        action = Action.from_dict(payload["action"])
    return Decision(
        action=action,
        done=bool(payload.get("done")),
        answer=str(payload.get("answer", "")),
        thought=str(payload.get("thought", "")),
    )
