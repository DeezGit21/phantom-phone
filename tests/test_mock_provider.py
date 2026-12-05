"""Tests for the scripted MockProvider."""
from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import Action, PhoneEvent

SCRIPT = {
    "home": {
        "package": "com.launcher",
        "elements": [
            {"id": 0, "text": "YouTube", "content_desc": "next:video",
             "cls": "TextView", "bounds": [0, 0, 100, 50], "clickable": True},
            {"id": 1, "text": "Settings", "cls": "TextView",
             "bounds": [0, 60, 100, 110], "clickable": False},
        ],
    },
    "video": {
        "package": "com.google.android.youtube",
        "elements": [
            {"id": 2, "text": "Now playing", "cls": "TextView",
             "bounds": [0, 0, 200, 40], "clickable": False},
        ],
    },
    "maps": {"package": "com.google.android.maps", "elements": []},
}


def make() -> MockProvider:
    return MockProvider(SCRIPT, start="home")


def test_launch_switches_activity():
    p = make()
    result = p.execute(Action.launch("com.google.android.youtube"))
    assert result.ok
    assert p.activity == "video"
    assert p.status()["current_app"] == "com.google.android.youtube"


def test_launch_unknown_package_fails():
    p = make()
    result = p.execute(Action.launch("com.nope"))
    assert not result.ok


def test_tap_follows_next_hint():
    p = make()
    result = p.execute(Action.tap(50, 25))  # center of the YouTube tile
    assert result.ok
    assert p.activity == "video"


def test_tap_on_dead_area_fails():
    p = make()
    result = p.execute(Action.tap(500, 500))
    assert not result.ok
    assert "no clickable element" in result.detail


def test_drain_events_empties_queue():
    p = make()
    p.push_event(PhoneEvent(type="notification", package="com.a", text="hi"))
    p.push_event(PhoneEvent(type="notification", package="com.b", text="yo"))
    events = p.drain_events()
    assert len(events) == 2
    assert p.drain_events() == []


def test_screenshot_nonempty():
    p = make()
    shot = p.screenshot()
    assert isinstance(shot, bytes) and shot
    assert shot.startswith(b"\x89PNG")


def test_action_log_records_everything():
    p = make()
    p.execute(Action.tap(50, 25))
    assert len(p.action_log) == 1
