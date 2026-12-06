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

def _list_devices(adb: str) -> list[str]:
    proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=30)
    return [ln.split()[0] for ln in proc.stdout.strip().splitlines()[1:] if ln.strip()]


def discover_mdns(adb: str) -> list[tuple[str, str]]:
    """Advertised wireless-debugging endpoints as (mDNS name, ip:port).

    The mDNS name (adb-XXXX._adb-tls-connect._tcp) is port-independent and
    survives phone reboots, which rotate the wireless-debugging port; adb
    resolves the name itself, so it is the endpoint worth saving.
    """
    try:
        proc = subprocess.run([adb, "mdns", "services"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    found: list[tuple[str, str]] = []
    for ln in (proc.stdout or "").splitlines():
        if "_adb-tls-connect" not in ln:
            continue
        parts = ln.split()
        if len(parts) >= 3:
            found.append((parts[-2].rstrip("."), parts[-1]))
    return found


def _try_connect(adb: str, endpoint: str) -> str:
    """`adb connect` and return its output; empty string means 'already connected'."""
    proc = subprocess.run([adb, "connect", endpoint], capture_output=True, text=True, timeout=30)
    return (proc.stdout or "") + (proc.stderr or "")


def setup(connect: str | None = None, adb_path: str | None = None) -> int:
    """One-command onboarding: find adb, discover the phone over mDNS,
    connect (preferring the reboot-proof mDNS name), save the endpoint,
    and self-test with a status + screenshot round-trip."""
    adb = adb_path or find_adb()
    if not adb:
        print("FAIL: adb binary not found (install android platform-tools, or set PHONEPILOT_ADB)")
        print(PAIRING_INSTRUCTIONS)
        return 1
    print(f"adb: {adb}")

    endpoint = connect
    devices = _list_devices(adb)
    services = discover_mdns(adb)

    if not devices:
        tried = False
        if services:
            print(f"mDNS: {len(services)} wireless-debugging endpoint(s) advertised")
            for name, addr in services:
                out = _try_connect(adb, name).strip()
                print(f"adb connect {name}: {out or 'already connected'}")
                if not out or "connected" in out.lower():
                    endpoint = name
                    tried = True
                    break
                out = _try_connect(adb, addr).strip()
                print(f"adb connect {addr}: {out}")
                if "connected" in out.lower():
                    endpoint = addr
                    tried = True
                    break
        if not tried and endpoint:
            out = _try_connect(adb, endpoint).strip()
            print(f"adb connect {endpoint}: {out or 'already connected'}")
            if out and "connected" not in out.lower():
                endpoint = None
        devices = _list_devices(adb)
    elif not endpoint and services:
        # already paired/connected (e.g. USB or an old saved endpoint):
        # still capture the reboot-proof mDNS name for the config
        for name, addr in services:
            out = _try_connect(adb, name).strip()
            if not out or "connected" in out.lower():
                endpoint = name
                print(f"mDNS: saved port-independent name {name}")
                break

    if not devices:
        print("FAIL: no adb device connected")
        print("Wireless debugging is on but nothing answered? Then pair first:")
        print(PAIRING_INSTRUCTIONS)
        return 1
    print(f"device(s): {', '.join(devices)}")

    cfg = load_config()
    if endpoint:
        cfg["connect"] = endpoint
        save_config(cfg)
        kind = ("port-independent mDNS name (survives phone reboots)"
                if "._adb-tls" in endpoint else "ip:port endpoint")
        print(f"saved {kind} -> {CONFIG_PATH}")

    # self-test: status + screenshot through the real provider path
    from phantom_phone.phone.adb import AdbProvider
    provider = AdbProvider(serial="", adb_path=adb, connect=endpoint)
    st = provider.status()
    if not st.get("ok", False):
        print(f"WARN: status check incomplete: {st.get('error') or st}")
    else:
        print(f"self-test: status ok (device={st.get('device')}, battery={st.get('battery_pct')}%)")
    try:
        png = provider.screenshot()
        print(f"self-test: screenshot ok ({len(png)} bytes)")
    except Exception as exc:  # noqa: BLE001 — setup reports, it doesn't crash
        print(f"WARN: screenshot self-test failed: {exc}")

    print("\nSetup complete. Next steps:")
    print("  phantom-phone snap                          # take a screenshot")
    print('  phantom-phone goal "open YouTube"            # autonomous loop (needs OPENROUTER_API_KEY)')
    print("  PHANTOM_PHONE_TOKEN=<token> phantom-phone serve --host 127.0.0.1 --port 8765")
    print("  # run the gateway as a service if you want it always-on (see docs/)")
    return 0
