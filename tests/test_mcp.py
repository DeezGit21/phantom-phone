"""Tests for the stdio MCP server (tools/list, tools/call, handshake)."""
import base64
import io
import json

from PIL import Image

from phantom_phone.mcp import TOOL_SPECS, handle_message, serve
from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import Action


class _PngMock(MockProvider):
    """Mock whose screenshot is a real PNG (MockProvider ships fake bytes)."""

    def screenshot(self) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (1080, 2520), "steelblue").save(buf, format="PNG")
        return buf.getvalue()


def _provider():
    return MockProvider(
        {
            "home": {
                "package": "com.launcher",
                "elements": [
                    {"id": 0, "text": "YouTube", "content_desc": "next:video",
                     "cls": "TextView", "bounds": [0, 0, 100, 50], "clickable": True},
                ],
            },
            "video": {"activity": "video", "package": "com.youtube", "elements": []},
        },
        start="home",
    )


def _png_provider():
    return _PngMock(
        {
            "home": {
                "package": "com.launcher",
                "elements": [
                    {"id": 0, "text": "YouTube", "content_desc": "next:video",
                     "cls": "TextView", "bounds": [0, 0, 100, 50], "clickable": True},
                ],
            },
        },
        start="home",
    )


def _call(provider, name, args=None):
    resp = handle_message(
        provider,
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
         "params": {"name": name, "arguments": args or {}}},
    )
    assert resp is not None and resp["id"] == 7 and "error" not in resp
    return resp["result"]


def test_initialize_handshake():
    resp = handle_message(
        _provider(),
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "0"}}},
    )
    assert resp["id"] == 1
    result = resp["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert "tools" in result["capabilities"]
    assert result["serverInfo"]["name"] == "phantom-phone"


def test_initialized_notification_gets_no_response():
    assert handle_message(_provider(), {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_ping():
    resp = handle_message(_provider(), {"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert resp["result"] == {}


def test_tools_list_matches_specs():
    resp = handle_message(_provider(), {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = resp["result"]["tools"]
    assert len(tools) == len(TOOL_SPECS)
    names = {t["name"] for t in tools}
    assert {"status", "screenshot", "ui_tree", "tap", "swipe",
            "text", "key", "launch", "events", "wake"} == names
    for t in tools:
        assert t["description"] and isinstance(t["inputSchema"], dict)


def test_tap_executes_on_provider():
    p = _provider()
    result = _call(p, "tap", {"x": 50, "y": 25})
    assert result["isError"] is False
    assert result["content"][0]["text"].startswith("OK:")
    assert p.action_log == [Action.tap(50, 25)]


def test_tap_missing_argument_is_tool_error():
    result = _call(_provider(), "tap", {"x": 1})
    assert result["isError"] is True
    assert "y" in result["content"][0]["text"]


def test_screenshot_returns_image_content():
    result = _call(_png_provider(), "screenshot")
    img = result["content"][0]
    assert img["type"] == "image" and img["mimeType"] == "image/jpeg"
    data = base64.b64decode(img["data"])
    assert data[:3] == b"\xff\xd8\xff"  # JPEG magic
    assert Image.open(io.BytesIO(data)).width == 480


def test_ui_tree_lists_elements():
    result = _call(_provider(), "ui_tree")
    text = result["content"][0]["text"]
    assert "YouTube" in text and "clickable=True" in text


def test_swipe_text_key_launch_all_execute():
    p = _provider()
    for name, args, act in [
        ("swipe", {"x1": 1, "y1": 2, "x2": 3, "y2": 4}, Action.swipe(1, 2, 3, 4, 300)),
        ("text", {"text": "hello"}, Action.text("hello")),
        ("key", {"key": "BACK"}, Action.key("BACK")),
        ("launch", {"package": "com.youtube"}, Action.launch("com.youtube")),
    ]:
        result = _call(p, name, args)
        assert result["isError"] is False, name
        assert act in p.action_log


def test_unknown_tool_is_jsonrpc_error():
    resp = handle_message(
        _provider(),
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
         "params": {"name": "nope", "arguments": {}}},
    )
    assert resp["error"]["code"] == -32602


def test_unknown_method_is_method_not_found():
    resp = handle_message(_provider(), {"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
    assert resp["error"]["code"] == -32601


def test_serve_stdio_roundtrip():
    provider = _provider()
    stream_in = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18"}})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                      "params": {"name": "ui_tree", "arguments": {}}})
        + "\n"
        + "this is not json\n"
    )
    stream_out = io.StringIO()
    serve(provider, stream_in, stream_out)
    lines = [json.loads(l) for l in stream_out.getvalue().strip().splitlines()]
    assert len(lines) == 2  # notification and garbage get no response
    assert lines[0]["result"]["serverInfo"]["name"] == "phantom-phone"
    assert "YouTube" in lines[1]["result"]["content"][0]["text"]
