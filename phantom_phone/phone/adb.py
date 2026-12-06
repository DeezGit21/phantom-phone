"""ADB-backed PhoneProvider (the v1 dev harness).

Runs adb over a subprocess. All shell interaction funnels through ``_run``,
which tests override/monkeypatch so no adb binary or device is needed.
"""
from __future__ import annotations

import re
import shlex
import subprocess
import time
import xml.etree.ElementTree as ET
from typing import Any

from phantom_phone.phone.base import PhoneProvider
from phantom_phone.protocol import Action, ActionResult, Element, PhoneEvent, UiTree

_KEYCODES = {"BACK": 4, "HOME": 3, "ENTER": 66}
_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_FOCUS_RE = re.compile(r"mCurrentFocus=Window\{[^ ]* u0 ([^\s/]+)/([^\s}]+)")
# Segments too generic to disambiguate a package (vendor/namespace noise).
_GENERIC_SEGMENTS = {"com", "android", "google", "samsung", "sec", "org", "app", "inc", "androidx"}


class AdbProvider(PhoneProvider):
    """Drives one Android device over adb (USB serial or host:port)."""

    def __init__(self, serial: str = "", adb_path: str = "adb", connect: str | None = None):
        self.serial = serial
        self.adb_path = adb_path
        self.connect = connect
        self.connect_error: str | None = None
        if connect:
            self._try_connect()

    def _try_connect(self) -> bool:
        """Attempt `adb connect`; record the failure instead of raising so the
        gateway stays up (status surfaces offline) and a later phone reboot
        self-heals on the next poll."""
        rc, out, err = self._run(["connect", self.connect])
        text = (out + err).strip()
        if rc == 0 and "connected" in text.lower():
            self.connect_error = None
            self.serial = self.serial or self.connect
            return True
        self.connect_error = f"adb connect {self.connect} failed: {text}"
        return False

    def _ensure_connected(self) -> None:
        if self.connect and self.connect_error:
            self._try_connect()

    # -- subprocess plumbing -------------------------------------------------
    def _run(self, args: list[str], timeout: int = 20, binary: bool = False) -> tuple[int, Any, str]:
        cmd = [self.adb_path]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += args
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
            return 1, b"" if binary else "", str(exc)
        out = proc.stdout if binary else proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        return proc.returncode, out, err

    def _shell(self, command: str, timeout: int = 20) -> tuple[int, str, str]:
        return self._run(["shell", command], timeout=timeout)

    # -- screen state ---------------------------------------------------------
    def screen_is_on(self) -> bool:
        _, out, _ = self._shell("dumpsys power", timeout=10)
        return "mWakefulness=Awake" in out

    def ensure_awake(self) -> bool:
        """Wake the display if it is off so commands land on a lit screen."""
        if self.screen_is_on():
            return False
        self._shell("input keyevent 224", timeout=10)  # KEYCODE_WAKEUP
        self._shell("wm dismiss-keyguard", timeout=10)
        time.sleep(1.5)
        return True

    # -- PhoneProvider -------------------------------------------------------
    def status(self) -> dict:
        self._ensure_connected()
        rc, out, _ = self._run(["shell", "dumpsys battery"])
        battery = None
        if rc == 0:
            m = re.search(r"level:\s*(\d+)", out)
            battery = int(m.group(1)) if m else None
        rc2, dev_out, _ = self._shell('dumpsys window | grep -E "mCurrentFocus"')
        activity = ""
        package = ""
        if rc2 == 0:
            m = _FOCUS_RE.search(dev_out)
            if m:
                package, activity = m.group(1), m.group(2)
        return {
            "device": self.connect or self.serial or "adb",
            "battery_pct": battery,
            "current_app": package,
            "activity": activity,
            "protocol": "0.1",
            "ok": rc == 0 or rc2 == 0,
            "error": self.connect_error,
        }

    def screenshot(self) -> bytes:
        self._ensure_connected()
        rc, out, err = self._run(["exec-out", "screencap", "-p"], timeout=30, binary=True)
        if rc != 0 or not out:
            raise RuntimeError(f"screencap failed: {err or 'empty output'}")
        # Some OEM screencaps print warnings (e.g. Samsung "Multiple displays")
        # to stdout before the PNG bytes — strip anything before the magic.
        if not out.startswith(b"\x89PNG"):
            idx = out.find(b"\x89PNG")
            if idx == -1:
                raise RuntimeError(f"screencap output has no PNG data ({len(out)} bytes)")
            out = out[idx:]
        return out

    def ui_tree(self) -> UiTree:
        self._ensure_connected()
        # /dev/tty dump returns only the status line on Samsung; write to a
        # temp file on-device, cat it, then clean up.
        dump_path = "/data/local/tmp/phonepilot_dump.xml"
        rc, out, _ = self._shell(f"uiautomator dump {dump_path} 2>/dev/null", timeout=30)
        if rc != 0 or "dumped to" not in out.lower():
            return UiTree(elements=[], activity="")
        rc2, xml, _ = self._shell(f"cat {dump_path} 2>/dev/null", timeout=30)
        self._shell(f"rm -f {dump_path}", timeout=10)
        if rc2 != 0 or "<hierarchy" not in xml:
            return UiTree(elements=[], activity="")
        return _parse_uiautomator_xml(xml)

    def _resolve_launch_package(self, failed_pkg: str) -> str | None:
        """Best installed-package guess for a launch that failed.

        Vision models routinely guess AOSP/legacy package names that do not
        exist on OEM skins (com.android.contacts on a Samsung phone). Score
        every installed package by name similarity to the failed one — exact
        shared distinctive segments first, substring overlaps second, shorter
        names tiebreak — and return the best candidate (None if nothing
        plausible is installed).
        """
        rc, out, _ = self._shell("pm list packages", timeout=20)
        if rc != 0:
            return None
        installed = [ln.removeprefix("package:").strip() for ln in out.splitlines()
                     if ln.startswith("package:")]
        want = {s for s in failed_pkg.split(".") if s not in _GENERIC_SEGMENTS}
        if not want:
            return None

        def score(pkg: str) -> tuple[int, int]:
            segs = {s for s in pkg.split(".") if s not in _GENERIC_SEGMENTS}
            exact = len(want & segs)
            partial = sum(1 for w in want for s in segs
                          if w != s and (w in s or s in w))
            return exact, partial

        ranked = sorted(
            (pkg for pkg in installed if pkg != failed_pkg and score(pkg) > (0, 0)),
            key=lambda pkg: (-score(pkg)[0], -score(pkg)[1], len(pkg)),
        )
        return ranked[0] if ranked else None

    def execute(self, action: Action) -> ActionResult:
        p = action.params
        self._ensure_connected()
        self.ensure_awake()
        try:
            if action.type == "tap":
                rc, _, err = self._shell(f"input tap {int(p['x'])} {int(p['y'])}")
            elif action.type == "swipe":
                rc, _, err = self._shell(
                    f"input swipe {int(p['x1'])} {int(p['y1'])} {int(p['x2'])} {int(p['y2'])} {int(p.get('ms', 300))}"
                )
            elif action.type == "text":
                rc, _, err = self._shell(f"input text {shlex.quote(p['text'])}")
            elif action.type == "key":
                code = _KEYCODES.get(str(p["code"]).upper())
                if code is None:
                    return ActionResult(ok=False, detail=f"unknown key: {p['code']}")
                rc, _, err = self._shell(f"input keyevent {code}")
            elif action.type == "launch":
                pkg = p["package"]
                rc, out, err = self._shell(
                    f"monkey -p {shlex.quote(pkg)} -c android.intent.category.LAUNCHER 1"
                )
                if rc != 0 and "monkey aborted" in (out + err).lower():
                    # Mis-guessed package (AOSP names fail on OEM skins):
                    # resolve the closest installed package and retry once.
                    alt = self._resolve_launch_package(pkg)
                    if alt:
                        rc, out2, err2 = self._shell(
                            f"monkey -p {shlex.quote(alt)} -c android.intent.category.LAUNCHER 1"
                        )
                        if rc == 0 and "monkey aborted" not in (out2 + err2).lower():
                            return ActionResult(ok=True,
                                                 detail=f"launch ok (resolved {pkg} -> {alt})")
                    return ActionResult(
                        ok=False,
                        detail=(f"cannot launch {pkg}"
                                + (f" (best guess {alt} also failed)" if alt else "")))
            else:
                return ActionResult(ok=False, detail=f"unsupported action type: {action.type}")
        except (KeyError, ValueError) as exc:
            return ActionResult(ok=False, detail=f"bad params: {exc}")
        if rc != 0:
            return ActionResult(ok=False, detail=err.strip() or f"{action.type} failed (rc={rc})")
        return ActionResult(ok=True, detail=f"{action.type} ok")

    def drain_events(self) -> list[PhoneEvent]:
        # v1: no direct event stream; MacroDroid POSTs events to the server.
        return []


def _parse_uiautomator_xml(xml_text: str) -> UiTree:
    """Parse `uiautomator dump` XML; malformed/empty input -> empty tree."""
    activity = ""
    m = re.search(r'package="([^"]+)"', xml_text or "")
    if m:
        activity = m.group(1)
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return UiTree(elements=[], activity=activity)
    elements: list[Element] = []
    counter = 0
    for node in root.iter("node"):
        bm = _BOUNDS_RE.match(node.get("bounds", ""))
        if not bm:
            continue
        l, t, r, b = (int(g) for g in bm.groups())
        if r <= l or b <= t:
            continue
        clickable = node.get("clickable") == "true"
        if not (node.get("text") or node.get("content-desc") or clickable):
            continue
        elements.append(
            Element(
                id=counter,
                text=node.get("text", ""),
                content_desc=node.get("content-desc", ""),
                cls=node.get("class", ""),
                bounds=(l, t, r, b),
                clickable=clickable,
            )
        )
        counter += 1
    return UiTree(elements=elements, activity=activity)
