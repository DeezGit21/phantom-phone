"""Phone gateway provider interface.

Implementations: AdbProvider (v1 dev harness), MockProvider (tests), and the
future KMP app client (v2). The agent runtime consumes ONLY this interface.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from phantom_phone.protocol import Action, ActionResult, PhoneEvent, UiTree


class PhoneProvider(ABC):
    """The "hands and eyes" of the phone, behind a stable interface."""

    @abstractmethod
    def status(self) -> dict:
        """Return device status: device name, battery, current app/activity."""

    @abstractmethod
    def screenshot(self) -> bytes:
        """Capture the current screen as PNG bytes."""

    @abstractmethod
    def ui_tree(self) -> UiTree:
        """Snapshot the current screen's UI hierarchy."""

    @abstractmethod
    def execute(self, action: Action) -> ActionResult:
        """Perform one action on the phone."""

    @abstractmethod
    def drain_events(self) -> list[PhoneEvent]:
        """Return and clear queued phone events (notifications etc.)."""

    def ensure_awake(self) -> bool:  # noqa: B027 - optional capability
        """Wake the display if it is asleep. Returns True if a wake was issued."""
        return False

    def close(self) -> None:  # noqa: B027 - optional cleanup
        pass
