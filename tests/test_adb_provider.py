"""Tests for AdbProvider, using a fake _run so no adb binary is required."""
import pytest

from phantom_phone.phone.adb import AdbProvider, _parse_uiautomator_xml
from phantom_phone.protocol import Action

SAMPLE_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
    '<hierarchy rotation="0"><node index="0" text="" class="android.widget.FrameLayout" '
    'package="com.example" content-desc="" checkable="false" clickable="false" bounds="[0,0][1080,2400]">'
    '<node index="1" text="Search" class="android.widget.EditText" package="com.example" '
    'content-desc="Search box" clickable="true" bounds="[100,200][400,260]"/>'
    '<node index="2" text="" class="android.widget.Button" package="com.example" '
    'content-desc="Go" clickable="true" bounds="[100,300][400,360]"/>'
    "</node></hierarchy>"
)


def make(responses: dict | None = None) -> AdbProvider:
    p = AdbProvider(serial="FAKE", adb_path="/bin/false")
    table = responses or {}
    table.setdefault("exec-out screencap -p", (0, b"\x89PNGfake", ""))
    table.setdefault("shell uiautomator dump /data/local/tmp/phonepilot_dump.xml 2>/dev/null", (0, "UI hierchary dumped to: /data/local/tmp/phonepilot_dump.xml", ""))
    table.setdefault("shell cat /data/local/tmp/phonepilot_dump.xml 2>/dev/null", (0, SAMPLE_XML, ""))
    table.setdefault("shell rm -f /data/local/tmp/phonepilot_dump.xml", (0, "", ""))

    def fake_run(args, timeout=20, binary=False):
        key = " ".join(args)
        if key.startswith("shell dumpsys battery"):
            return (0, "level: 66", "")
        if key.startswith("shell dumpsys window"):
            return (0, "  mCurrentFocus=Window{abcdef u0 com.example/com.example.MainActivity}", "")
        for prefix, resp in table.items():
            if key.startswith(prefix):
                return resp
        return (1, "", f"unstubbed: {key}")

    p._run = fake_run  # type: ignore[method-assign]
    return p


def test_status_parses_battery_and_focus():
    s = make().status()
    assert s["battery_pct"] == 66
    assert s["current_app"] == "com.example"
    assert s["activity"] == "com.example.MainActivity"


def test_ui_tree_parses_elements():
    tree = make().ui_tree()
    assert tree.activity == "com.example"
    texts = [e.text or e.content_desc for e in tree.elements]
    assert "Search" in texts and "Go" in texts
    search = tree.find_text("Search")
    assert search is not None
    assert search.bounds == (100, 200, 400, 260)
    assert search.clickable


def test_malformed_xml_returns_empty_tree():
    p = make({"shell uiautomator dump /data/local/tmp/phonepilot_dump.xml 2>/dev/null": (0, "ERROR: could not get idle state", "")})
    tree = p.ui_tree()
    assert tree.elements == []


def test_screenshot_returns_bytes():
    assert make().screenshot().startswith(b"\x89PNG")


def test_action_failure_reports_ok_false():
    p = make({"shell input tap 1 2": (1, "", "Error: injection failed")})
    result = p.execute(Action.tap(1, 2))
    assert not result.ok
    assert "injection failed" in result.detail


def test_text_is_shell_escaped():
    seen = {}

    def fake_run(args, timeout=20, binary=False):
        if args[0] == "shell" and args[1].startswith("input text"):
            seen["cmd"] = args[1]
            return (0, "", "")
        return (1, "", "unstubbed")

    p = make()
    p._run = fake_run  # type: ignore[method-assign]
    result = p.execute(Action.text("hi; there"))
    assert result.ok
    assert "'hi; there'" in seen["cmd"]  # semicolon must be inside shell quotes


def test_unknown_key_fails_cleanly():
    p = make()
    result = p.execute(Action.key("WARP"))
    assert not result.ok


def test_bad_params_fail_cleanly():
    p = make()
    result = p.execute(Action("tap", {"x": "NaN"}))
    assert not result.ok


def test_parse_helper_rejects_zero_size_nodes():
    xml = '<hierarchy><node text="x" clickable="true" bounds="[5,5][5,5]"/></hierarchy>'
    assert _parse_uiautomator_xml(xml).elements == []
