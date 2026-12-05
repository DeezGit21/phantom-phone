#!/usr/bin/env python3
"""Live smoke test against a real device.

Skips (exit 0, with a message) when no device is connected, so it is safe to
run anywhere. Run after pairing:  python scripts/live_smoke.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from phantom_phone.doctor import load_config  # noqa: E402
from phantom_phone.phone.adb import AdbProvider  # noqa: E402


def device_connected(adb: str = "adb") -> bool:
    proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=30)
    lines = [ln for ln in proc.stdout.strip().splitlines()[1:] if ln.strip()]
    return bool(lines)


def main() -> int:
    if not device_connected():
        print("SKIP: no adb device connected (pair first — see docs/PAIRING.md)")
        return 0
    connect = load_config().get("connect")
    provider = AdbProvider(connect=connect)
    status = provider.status()
    print(f"status: {status}")
    shot = provider.screenshot()
    assert shot.startswith(b"\x89PNG"), "screenshot is not a PNG"
    print(f"screenshot: {len(shot)} bytes, PNG ok")
    tree = provider.ui_tree()
    print(f"ui_tree: {len(tree.elements)} elements, activity={tree.activity}")
    result = provider.execute(__import__("phantom_phone.protocol", fromlist=["Action"]).Action.key("HOME"))
    assert result.ok, f"key HOME failed: {result.detail}"
    print("key HOME: ok")
    provider.close()
    print("LIVE SMOKE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
