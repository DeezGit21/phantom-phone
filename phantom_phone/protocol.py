"""Shared protocol models for Phantom Phone.

These dataclasses are the core vocabulary exchanged between phone gateways,
gateway servers, and agent runtimes. They mirror docs/PROTOCOL.md.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Element:
    """One node of the phone's UI tree with absolute-pixel bounds."""

    id: int
    text: str = ""
    content_desc: str = ""
    cls: str = ""
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)  # left, top, right, bottom
    clickable: bool = False

    def contains(self, x: int, y: int) -> bool:
        l, t, r, b = self.bounds
        return l <= x <= r and t <= y <= b

    def center(self) -> tuple[int, int]:
        l, t, r, b = self.bounds
        return ((l + r) // 2, (t + b) // 2)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "content_desc": self.content_desc,
            "cls": self.cls,
            "bounds": list(self.bounds),
            "clickable": self.clickable,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Element":
        return cls(
            id=int(d["id"]),
            text=d.get("text", ""),
            content_desc=d.get("content_desc", ""),
            cls=d.get("cls", ""),
            bounds=tuple(d.get("bounds", (0, 0, 0, 0))),
            clickable=bool(d.get("clickable", False)),
        )


@dataclass
class UiTree:
    """A snapshot of the current screen's UI hierarchy."""

    elements: list[Element] = field(default_factory=list)
    activity: str = ""

    def clickable_elements(self) -> list[Element]:
        return [e for e in self.elements if e.clickable]

    def find_text(self, needle: str) -> Element | None:
        needle = needle.lower()
        for e in self.elements:
            if needle in e.text.lower() or needle in e.content_desc.lower():
                return e
        return None

    def to_dict(self) -> dict:
        return {
            "activity": self.activity,
            "elements": [e.to_dict() for e in self.elements],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "UiTree":
        return cls(
            activity=d.get("activity", ""),
            elements=[Element.from_dict(e) for e in d.get("elements", [])],
        )


@dataclass
class Action:
    """A single imperative action for the phone gateway."""

    type: str
    params: dict = field(default_factory=dict)

    @classmethod
    def tap(cls, x: int, y: int) -> "Action":
        return cls("tap", {"x": int(x), "y": int(y)})

    @classmethod
    def swipe(cls, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> "Action":
        return cls("swipe", {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "ms": ms})

    @classmethod
    def text(cls, s: str) -> "Action":
        return cls("text", {"text": s})

    @classmethod
    def key(cls, code: str) -> "Action":
        return cls("key", {"code": code})

    @classmethod
    def launch(cls, package: str) -> "Action":
        return cls("launch", {"package": package})

    def to_dict(self) -> dict:
        return {"type": self.type, "params": self.params}

    @classmethod
    def from_dict(cls, d: dict) -> "Action":
        return cls(type=d["type"], params=dict(d.get("params", {})))


@dataclass
class ActionResult:
    ok: bool
    detail: str = ""


@dataclass
class PhoneEvent:
    type: str
    package: str = ""
    text: str = ""
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {"type": self.type, "package": self.package, "text": self.text, "ts": self.ts}

    @classmethod
    def from_dict(cls, d: dict) -> "PhoneEvent":
        return cls(
            type=d["type"],
            package=d.get("package", ""),
            text=d.get("text", ""),
            ts=float(d.get("ts", time.time())),
        )
