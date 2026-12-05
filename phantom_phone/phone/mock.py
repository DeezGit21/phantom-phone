"""Scripted mock phone provider for tests and offline development."""
from __future__ import annotations

from phantom_phone.phone.base import PhoneProvider
from phantom_phone.protocol import Action, ActionResult, Element, PhoneEvent, UiTree


def _screen_from_spec(spec: dict) -> tuple[UiTree, str | None]:
    """Build a UiTree from a screen spec dict.

    Spec keys: "activity" (str, used as the screen's dict key), "package" (str),
    "elements" (list of dicts with Element fields; content_desc may carry
    "next:<activity>" to name the screen a tap navigates to).
    """
    elements = [Element.from_dict(e) if isinstance(e, dict) else e for e in spec.get("elements", [])]
    tree = UiTree(elements=elements, activity=spec.get("activity", ""))
    return tree, spec.get("package")


class MockProvider(PhoneProvider):
    """An in-memory phone that navigates according to a scripted map.

    script = {
      "home": {"package": "com.launcher", "elements": [
          {"id": 0, "text": "YouTube", "content_desc": "next:video",
           "cls": "TextView", "bounds": [0, 0, 100, 50], "clickable": True}]},
      "video": {...},
    }
    """

    def __init__(self, script: dict, start: str | None = None):
        self._screens = {name: _screen_from_spec(spec) for name, spec in script.items()}
        self._current = start or (next(iter(self._screens)) if self._screens else "")
        self._events: list[PhoneEvent] = []
        self.action_log: list[Action] = []

    @property
    def activity(self) -> str:
        return self._current

    @property
    def package(self) -> str:
        return self._screens.get(self._current, ({}, None))[1] or ""

    def _tree(self) -> UiTree:
        tree, _ = self._screens.get(self._current, (UiTree([], ""), None))
        return tree

    def status(self) -> dict:
        return {
            "device": "mock",
            "battery_pct": 87,
            "current_app": self.package,
            "activity": self._current,
            "protocol": "0.1",
        }

    def screenshot(self) -> bytes:
        return b"\x89PNG\r\n\x1a\nMOCK:" + self._current.encode()

    def ui_tree(self) -> UiTree:
        return self._tree()

    def execute(self, action: Action) -> ActionResult:
        self.action_log.append(action)
        tree = self._tree()
        if action.type == "launch":
            target = action.params.get("package", "")
            for name, (_, pkg) in self._screens.items():
                if pkg == target:
                    self._current = name
                    return ActionResult(ok=True, detail=f"launched {target}")
            return ActionResult(ok=False, detail=f"unknown package: {target}")
        if action.type == "tap":
            x, y = action.params["x"], action.params["y"]
            hit = next((e for e in tree.elements if e.clickable and e.contains(x, y)), None)
            if hit is None:
                return ActionResult(ok=False, detail=f"no clickable element at ({x},{y})")
            if hit.content_desc.startswith("next:"):
                dest = hit.content_desc.split(":", 1)[1]
                if dest not in self._screens:
                    return ActionResult(ok=False, detail=f"unknown target screen: {dest}")
                self._current = dest
            return ActionResult(ok=True, detail=f"tapped {hit.text or hit.id}")
        if action.type in ("swipe", "key", "text"):
            return ActionResult(ok=True, detail=f"{action.type} performed")
        return ActionResult(ok=False, detail=f"unsupported action type: {action.type}")

    def drain_events(self) -> list[PhoneEvent]:
        out, self._events = self._events, []
        return out

    def push_event(self, event: PhoneEvent) -> None:
        self._events.append(event)
