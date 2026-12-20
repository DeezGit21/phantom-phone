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
    _print_mdns(adb)
    devices = _list_devices(adb)
    cfg = load_config()
    endpoint = connect or cfg.get("connect")

    if not devices and endpoint:
        print(f"trying adb connect {endpoint} ...")
        print(_adb_connect(adb, endpoint))
        devices = _list_devices(adb)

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

def _adb_connect(adb: str, endpoint: str) -> str:
    """`adb connect` output, with a hung connect (unroutable host) reported
    as a message instead of a traceback."""
    try:
        proc = subprocess.run([adb, "connect", endpoint], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return f"adb connect {endpoint}: timed out after 30s (host unreachable?)"
    return proc.stdout.strip() or proc.stderr.strip() or "done"


def _list_devices(adb: str) -> list[str]:
    """Serials of devices in the connected ``device`` state.

    offline/unauthorized/recovery entries are ignored — they cannot answer a
    self-test, and counting them made setup "succeed" against a dead device.
    """
    try:
        proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for ln in proc.stdout.strip().splitlines()[1:]:
        parts = ln.split()
        if len(parts) >= 2 and parts[1] == "device":
            out.append(parts[0])
    return out


def _print_mdns(adb: str) -> None:
    """Never let 'zero mDNS services' be silent: a doctor/setup run must
    distinguish 'mDNS found nothing' (network/OS problem) from 'mDNS is fine
    and the phone simply is not advertising' (wrong network, debugging off)."""
    services = discover_mdns(adb)
    if services:
        print(f"mDNS: {len(services)} wireless-debugging endpoint(s) advertised")
    else:
        print("mDNS: 0 services advertised (wireless debugging off, or phone not on this network)")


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
    try:
        proc = subprocess.run([adb, "connect", endpoint], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return f"timed out after 30s (host unreachable?)"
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
    if services:
        print(f"mDNS: {len(services)} wireless-debugging endpoint(s) advertised")
    else:
        print("mDNS: 0 services advertised (wireless debugging off, or phone not on this network)")

    if not devices:
        tried = False
        if services:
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

    from phantom_phone.phone.adb import AdbProvider

    # Resolve the ONE device setup targets. On multi-device hosts adb without
    # -s dies with "more than one device/emulator", which used to be swallowed
    # and reported as "Setup complete" (issue: silent success on TV-box hosts).
    serial: str | None = None
    if endpoint and endpoint in devices:
        serial = endpoint
    elif len(devices) == 1:
        serial = devices[0]
    elif len(devices) > 1:
        print("multiple adb devices attached — probing each for the phone ...")
        for cand in devices:
            st = AdbProvider(serial=cand, adb_path=adb, connect=None).status()
            if st.get("ok") is not False:
                serial = cand
                print(f"  {cand}: answered — using it")
                break
            print(f"  {cand}: no answer ({st.get('error') or 'status not ok'})")
        if serial is None:
            print("FAIL: multiple adb devices are attached and none passed the status probe.")
            print("Pick the phone explicitly and run setup again:")
            print("  phantom-phone setup --connect <phone-ip>:<port>")
            print("  (or --serial <serial>; devices seen: " + ", ".join(devices) + ")")
            return 1

    # self-test: status + screenshot through the real provider path, always
    # pinned with -s so a second attached device cannot poison the run
    provider = AdbProvider(serial=serial or "", adb_path=adb, connect=None)
    st = provider.status()
    status_ok = st.get("ok") is not False
    if status_ok:
        print(f"self-test: status ok (device={st.get('device')}, battery={st.get('battery_pct')}%)")
    else:
        print(f"FAIL: status self-test failed: {st.get('error') or st}")
    screenshot_ok = False
    try:
        png = provider.screenshot()
        screenshot_ok = True
        print(f"self-test: screenshot ok ({len(png)} bytes)")
    except Exception as exc:  # noqa: BLE001 — setup reports, it doesn't crash
        print(f"FAIL: screenshot self-test failed: {exc}")

    if not (status_ok and screenshot_ok):
        # Nothing is saved and the exit code is non-zero: a script or agent
        # must be able to tell setup failed (issue: exit 0 + "Setup complete"
        # with no endpoint saved).
        print("\nSetup FAILED — the self-test did not pass, so nothing was saved.")
        print("  1. On the phone check Settings > Developer options > Wireless debugging is on")
        print("  2. Then run:  phantom-phone setup --connect <phone-ip>:<port>")
        print("     (the 'IP address & Port' line is on that same Wireless debugging screen)")
        return 1

    cfg = load_config()
    if endpoint:
        cfg["connect"] = endpoint
        save_config(cfg)
        kind = ("port-independent mDNS name (survives phone reboots)"
                if "._adb-tls" in endpoint else "ip:port endpoint")
        print(f"saved {kind} -> {CONFIG_PATH}")
    elif serial:
        cfg["serial"] = serial
        save_config(cfg)
        print(f"saved device serial '{serial}' -> {CONFIG_PATH} (pins snap/dump/goal to it)")

    print("\nSetup complete. Next steps:")
    print("  phantom-phone snap                          # take a screenshot")
    print('  phantom-phone goal "open YouTube"            # autonomous loop (needs OPENROUTER_API_KEY)')
    print("  PHANTOM_PHONE_TOKEN=<token> phantom-phone serve --host 127.0.0.1 --port 8765")
    print("  # run the gateway as a service if you want it always-on (see docs/)")
    return 0
