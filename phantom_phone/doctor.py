"""Doctor: check adb, pairing state, and device reachability."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "phantom-phone" / "config.json"
_LEGACY_CONFIG_PATH = Path.home() / ".config" / "phonepilot" / "config.json"


def load_config() -> dict:
    # read the renamed phantom-phone config first, fall back to the
    # pre-rename phonepilot location so old installs keep working
    for path in (CONFIG_PATH, _LEGACY_CONFIG_PATH):
        try:
            return json.loads(path.read_text())
        except ValueError:
            return {}
        except OSError:
            continue
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))


PAIRING_INSTRUCTIONS = """
No paired device found. One-time setup:
  1. On the phone: Settings > Developer options > Wireless debugging > Enable
  2. On the phone: tap "Pair device with pairing code" (note the code + port)
  3. From this machine:  adb pair <phone-ip>:<pairing-port>   (enter the code)
  4. On the phone: back on the Wireless debugging screen (note the main port)
  5. Run:  phantom-phone doctor --connect <phone-ip>:<main-port>
     (it saves the endpoint to ~/.config/phantom-phone/config.json)
"""


def find_adb() -> str | None:
    candidate = os.environ.get("PHONEPILOT_ADB")
    if candidate and Path(candidate).exists():
        return candidate
    which = subprocess.run(["which", "adb"], capture_output=True, text=True)
    if which.returncode == 0:
        return which.stdout.strip()
    return None


def doctor(connect: str | None = None, adb_path: str | None = None) -> int:
    """Run connectivity checks; returns shell exit code (0 = device ready)."""
    adb = adb_path or find_adb()
    if not adb:
        print("FAIL: adb binary not found (install android platform-tools, or set PHONEPILOT_ADB)")
        print(PAIRING_INSTRUCTIONS)
        return 1

    print(f"adb: {adb}")
    proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=30)
    devices = [ln.split()[0] for ln in proc.stdout.strip().splitlines()[1:] if ln.strip()]
    cfg = load_config()
    endpoint = connect or cfg.get("connect")

    if not devices and endpoint:
        print(f"trying adb connect {endpoint} ...")
        proc2 = subprocess.run([adb, "connect", endpoint], capture_output=True, text=True, timeout=30)
        print(proc2.stdout.strip() or proc2.stderr.strip())
        proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=30)
        devices = [ln.split()[0] for ln in proc.stdout.strip().splitlines()[1:] if ln.strip()]

    if devices:
        print(f"device(s): {', '.join(devices)}")
        if connect:
            cfg["connect"] = connect
            save_config(cfg)
            print(f"saved endpoint to {CONFIG_PATH}")
        return 0

    print("FAIL: no adb device connected")
    print(PAIRING_INSTRUCTIONS)
    return 1
