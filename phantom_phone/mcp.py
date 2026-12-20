"""MCP server mode: drive the phone from any MCP client over stdio.

Speaks newline-delimited JSON-RPC (Model Context Protocol) on stdin/stdout,
wrapping a PhoneProvider directly — no gateway hop, no extra dependencies.
Run with `phantom-phone mcp` (or the `phantom-phone-mcp` console script) and
point Claude Desktop, Hermes, Cursor, or any MCP client at it as a stdio
command. Tools mirror the CLI: status, screenshot, ui_tree, tap, swipe, text,
key, launch, plus events and wake.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys

from phantom_phone.doctor import load_config, _list_devices
from phantom_phone.phone.base import PhoneProvider
from phantom_phone.protocol import Action, UiTree

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "phantom-phone"

try:
    from phantom_phone import __version__ as SERVER_VERSION  # type: ignore
except ImportError:  # pragma: no cover
    SERVER_VERSION = "0.0.0"


class ToolError(Exception):
    """Bad tool arguments — surfaced as a JSON-RPC error, not a crash."""


def _text(body: str) -> dict:
    return {"type": "text", "text": body}


def _image(jpeg: bytes) -> dict:
    return {
        "type": "image",
        "data": base64.b64encode(jpeg).decode(),
        "mimeType": "image/jpeg",
    }


def _fmt_tree(tree: UiTree) -> str:
    lines = [f"activity: {tree.activity}"]
    for e in tree.elements:
        left, top, right, bottom = e.bounds
        label = e.text or e.content_desc or e.cls
        lines.append(
            f"  id={e.id} '{label}' clickable={e.clickable} "
            f"bounds=[{left},{top}][{right},{bottom}]"
        )
    if len(lines) == 1:
        lines.append("  (no elements)")
    return "\n".join(lines)


def _need_int(args: dict, name: str) -> int:
    if name not in args:
        raise ToolError(f"missing required argument '{name}'")
    try:
        return int(args[name])
    except (TypeError, ValueError):
        raise ToolError(f"argument '{name}' must be an integer")


def _need_str(args: dict, name: str) -> str:
    if not isinstance(args.get(name), str) or not args[name]:
        raise ToolError(f"missing required string argument '{name}'")
    return args[name]


# --- tool handlers: (provider, args) -> list of content blocks ------------


def _tool_status(provider: PhoneProvider, args: dict) -> list[dict]:
    st = provider.status()
    # Never report an unreachable phone as a clean result (issue: with the
    # device unresolved, `adb` fails with "more than one device/emulator" and
    # the ok:false was swallowed into isError:false — an LLM reads that as
    # "the screen is empty" and acts on a wrong picture of the phone).
    if st.get("ok") is False:
        raise RuntimeError(f"phone not reachable: {json.dumps(st, default=str)}")
    return [_text(json.dumps(st, default=str))]


def _tool_screenshot(provider: PhoneProvider, args: dict) -> list[dict]:
    from phantom_phone.agent.loop import _shrink_for_vlm

    jpeg = _shrink_for_vlm(provider.screenshot())
    activity = provider.ui_tree().activity
    return [_image(jpeg), _text(f"current screen (activity: {activity})")]


def _tool_ui_tree(provider: PhoneProvider, args: dict) -> list[dict]:
    tree = provider.ui_tree()
    if not tree.elements:
        # An empty tree is either a genuinely empty screen OR a failed dump on
        # an unresolved device — distinguish the two before answering.
        st = provider.status()
        if st.get("ok") is False:
            raise RuntimeError(
                "ui dump produced nothing because the device is unreachable: "
                + (st.get("error") or json.dumps(st, default=str))
            )
        return [_text(_fmt_tree(tree)
                      + "\n  (no elements — if the screen is not actually empty, retry or use the screenshot tool)")]
    return [_text(_fmt_tree(tree))]


def _run_action(provider: PhoneProvider, act: Action) -> list[dict]:
    result = provider.execute(act)
    return [_text(("OK: " if result.ok else "FAIL: ") + result.detail)]


def _tool_tap(provider: PhoneProvider, args: dict) -> list[dict]:
    return _run_action(provider, Action.tap(_need_int(args, "x"), _need_int(args, "y")))


def _tool_swipe(provider: PhoneProvider, args: dict) -> list[dict]:
    ms = int(args.get("ms", 300))
    return _run_action(
        provider,
        Action.swipe(
            _need_int(args, "x1"),
            _need_int(args, "y1"),
            _need_int(args, "x2"),
            _need_int(args, "y2"),
            ms,
        ),
    )


def _tool_text(provider: PhoneProvider, args: dict) -> list[dict]:
    return _run_action(provider, Action.text(_need_str(args, "text")))


def _tool_key(provider: PhoneProvider, args: dict) -> list[dict]:
    return _run_action(provider, Action.key(_need_str(args, "key")))


def _tool_launch(provider: PhoneProvider, args: dict) -> list[dict]:
    return _run_action(provider, Action.launch(_need_str(args, "package")))


def _tool_events(provider: PhoneProvider, args: dict) -> list[dict]:
    events = provider.drain_events()
    if not events:
        return [_text("(no events)")]
    return [_text("\n".join(json.dumps(e.to_dict()) for e in events))]


def _tool_wake(provider: PhoneProvider, args: dict) -> list[dict]:
    woke = provider.ensure_awake()
    return [_text("wake issued" if woke else "screen already awake (or wake unsupported)")]


_O = {"type": "object", "properties": {}}

TOOL_SPECS = [
    {
        "name": "status",
        "description": "Phone status: connection, battery, current app/activity. Errors when the phone is unreachable.",
        "inputSchema": _O,
        "handler": _tool_status,
    },
    {
        "name": "screenshot",
        "description": "Capture the phone screen as a JPEG image (480px wide) to see what's on it.",
        "inputSchema": _O,
        "handler": _tool_screenshot,
    },
    {
        "name": "ui_tree",
        "description": (
            "List the current screen's UI elements with ids, labels, and tap-target "
            "bounds. Prefer this over screenshots for precise taps."
        ),
        "inputSchema": _O,
        "handler": _tool_ui_tree,
    },
    {
        "name": "tap",
        "description": "Tap the screen at absolute pixel coordinates.",
        "inputSchema": {
            "type": "object",
            "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
            "required": ["x", "y"],
        },
        "handler": _tool_tap,
    },
    {
        "name": "swipe",
        "description": "Swipe from (x1,y1) to (x2,y2).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x1": {"type": "integer"}, "y1": {"type": "integer"},
                "x2": {"type": "integer"}, "y2": {"type": "integer"},
                "ms": {"type": "integer", "description": "duration, default 300"},
            },
            "required": ["x1", "y1", "x2", "y2"],
        },
        "handler": _tool_swipe,
    },
    {
        "name": "text",
        "description": "Type a string into the currently focused input field.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        "handler": _tool_text,
    },
    {
        "name": "key",
        "description": "Press a key, e.g. BACK, HOME, ENTER, DEL, POWER.",
        "inputSchema": {
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
        },
        "handler": _tool_key,
    },
    {
        "name": "launch",
        "description": "Launch an app by package name, e.g. com.android.chrome.",
        "inputSchema": {
            "type": "object",
            "properties": {"package": {"type": "string"}},
            "required": ["package"],
        },
        "handler": _tool_launch,
    },
    {
        "name": "events",
        "description": "Return queued phone events (notifications) and clear the queue.",
        "inputSchema": _O,
        "handler": _tool_events,
    },
    {
        "name": "wake",
        "description": "Wake the display if it is asleep.",
        "inputSchema": _O,
        "handler": _tool_wake,
    },
]

TOOLS = {spec["name"]: spec for spec in TOOL_SPECS}


def _err(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle_message(provider: PhoneProvider, msg: object) -> dict | None:
    """Answer one JSON-RPC message. Notifications (no id) return None."""
    if not isinstance(msg, dict):
        return None
    method = msg.get("method")
    has_id = "id" in msg
    if not has_id:
        return None
    msg_id = msg.get("id")
    try:
        if method == "initialize":
            requested = (msg.get("params") or {}).get("protocolVersion")
            result = {
                "protocolVersion": requested or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": s["name"],
                        "description": s["description"],
                        "inputSchema": s["inputSchema"],
                    }
                    for s in TOOL_SPECS
                ]
            }
        elif method == "tools/call":
            params = msg.get("params") or {}
            name = params.get("name")
            if name not in TOOLS:
                return _err(msg_id, -32602, f"unknown tool: {name}")
            args = params.get("arguments") or {}
            try:
                content = TOOLS[name]["handler"](provider, args)
                result = {"content": content, "isError": False}
            except ToolError as exc:
                result = {"content": [_text(str(exc))], "isError": True}
        else:
            return _err(msg_id, -32601, f"method not found: {method}")
    except Exception as exc:  # noqa: BLE001 — tool failures surface as isError
        result = {"content": [_text(f"error: {exc}")], "isError": True}
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve(provider: PhoneProvider, stream_in=None, stream_out=None) -> None:
    """Run the stdio loop: newline-delimited JSON-RPC in, responses out."""
    stream_in = stream_in if stream_in is not None else sys.stdin
    stream_out = stream_out if stream_out is not None else sys.stdout
    for line in stream_in:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        resp = handle_message(provider, msg)
        if resp is not None:
            stream_out.write(json.dumps(resp) + "\n")
            stream_out.flush()


def build_mcp_provider() -> PhoneProvider:
    """Same provider resolution as the CLI (env vars, then saved config).

    The MCP consumer is an LLM, so ambiguity must be refused at startup with a
    clear error — never resolved silently by adb's arbitrary device pick.
    """
    if os.environ.get("PHANTOM_PHONE_MOCK"):
        from phantom_phone.phone.mock import MockProvider

        return MockProvider(
            {
                "home": {
                    "package": "com.launcher",
                    "elements": [
                        {"id": 0, "text": "OK", "cls": "Button",
                         "bounds": [0, 0, 100, 50], "clickable": True},
                    ],
                }
            }
        )

    from phantom_phone.phone.adb import AdbProvider

    serial = os.environ.get("PHANTOM_PHONE_SERIAL") or os.environ.get("ANDROID_SERIAL") or ""
    connect = os.environ.get("PHANTOM_PHONE_CONNECT") or load_config().get("connect")
    adb_path = os.environ.get("PHANTOM_PHONE_ADB", "adb")
    if not serial and not connect:
        try:
            devices = _list_devices(adb_path)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"FAIL: cannot list adb devices ({exc})", file=sys.stderr)
            raise SystemExit(2) from exc
        if len(devices) > 1:
            print(f"FAIL: multiple adb devices attached ({', '.join(devices)});", file=sys.stderr)
            print("  pick one and restart the server with PHANTOM_PHONE_SERIAL (or", file=sys.stderr)
            print("  ANDROID_SERIAL, or PHANTOM_PHONE_CONNECT=<ip:port>) set.", file=sys.stderr)
            raise SystemExit(2)
        if len(devices) == 1:
            serial = devices[0]
        else:
            print("FAIL: no adb device attached — enable Wireless debugging on the phone,", file=sys.stderr)
            print("  pair if needed, or set PHANTOM_PHONE_CONNECT=<ip:port>.", file=sys.stderr)
            raise SystemExit(2)
    return AdbProvider(serial=serial, adb_path=adb_path, connect=connect)


def main(argv: list[str] | None = None) -> int:
    provider = build_mcp_provider()
    try:
        serve(provider)
    finally:
        provider.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
