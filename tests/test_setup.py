"""Tests for `phantom-phone setup` (hermetic: fake adb, tmp config)."""
import json

from phantom_phone import doctor


class _Proc:
    def __init__(self, stdout=""):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = 0


MDNS_OUT = (
    "_adb-tls-connect._tcp.\tadb-RFGL70XDCVR-Nei4SZ._adb-tls-connect._tcp.\t192.168.0.5:39405\n"
)
DEV_EMPTY = "List of devices attached\n\n"
DEV_CONNECTED = "List of devices attached\nadb-RFGL70XDCVR-Nei4SZ._adb-tls-connect._tcp\tdevice\n"


def _adb_fake(devices_seq, mdns_stdout="", connect_out="connected to 'x:39405'"):
    """devices_seq: stdout for successive `adb devices` calls; last one repeats."""
    state = {"n": 0}

    def fake_run(cmd, **kwargs):
        if cmd[1:3] == ["mdns", "services"]:
            return _Proc(mdns_stdout)
        if cmd[1] == "connect":
            return _Proc(connect_out)
        if cmd[1] == "devices":
            i = min(state["n"], len(devices_seq) - 1)
            state["n"] += 1
            return _Proc(devices_seq[i])
        return _Proc("")

    return fake_run


def _stub_provider(monkeypatch):
    from phantom_phone.phone import adb as adb_mod
    # neutralize the real _run (its __init__/_try_connect path hits subprocess too)
    monkeypatch.setattr(adb_mod.AdbProvider, "_run", lambda self, cmd, *a, **k: (0, "", ""))
    monkeypatch.setattr(adb_mod.AdbProvider, "status", lambda self: {
        "ok": True, "device": "adb-RFGL70XDCVR", "battery_pct": 50})
    monkeypatch.setattr(adb_mod.AdbProvider, "screenshot", lambda self: b"\x89PNG" + b"x" * 200)


def test_setup_discovers_and_saves_mdns_name(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(
        devices_seq=[DEV_EMPTY, DEV_CONNECTED], mdns_stdout=MDNS_OUT))
    _stub_provider(monkeypatch)

    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 0
    assert "port-independent mDNS name (survives phone reboots)" in out
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["connect"] == "adb-RFGL70XDCVR-Nei4SZ._adb-tls-connect._tcp"
    assert "self-test: status ok" in out
    assert "self-test: screenshot ok" in out


def test_setup_no_phone_prints_pairing(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(
        devices_seq=[DEV_EMPTY], mdns_stdout=""))
    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 1
    assert "adb pair" in out


def test_setup_explicit_connect_attempted_when_no_device(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(
        devices_seq=[DEV_EMPTY, DEV_CONNECTED], mdns_stdout="",
        connect_out="connected to '1.2.3.4:5555'"))
    _stub_provider(monkeypatch)

    rc = doctor.setup(connect="1.2.3.4:5555")
    assert rc == 0
    assert "adb connect 1.2.3.4:5555" in capsys.readouterr().out
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["connect"] == "1.2.3.4:5555"


def test_setup_already_connected_captures_mdns_name(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(
        devices_seq=[DEV_CONNECTED], mdns_stdout=MDNS_OUT))
    _stub_provider(monkeypatch)

    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 0
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["connect"] == "adb-RFGL70XDCVR-Nei4SZ._adb-tls-connect._tcp"
    assert "saved port-independent name" in out


def test_setup_bad_endpoint_clears_and_fails(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(
        devices_seq=[DEV_EMPTY], mdns_stdout="", connect_out="failed to connect: refused"))
    rc = doctor.setup(connect="1.2.3.4:5555")
    out = capsys.readouterr().out
    assert rc == 1
    assert "adb pair" in out
    assert not (tmp_path / "config.json").exists()


def test_discover_mdns_parses(monkeypatch):
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: _Proc(MDNS_OUT))
    found = doctor.discover_mdns("/fake/adb")
    assert found == [("adb-RFGL70XDCVR-Nei4SZ._adb-tls-connect._tcp", "192.168.0.5:39405")]


TWO_DEVICES = (
    "List of devices attached\n"
    "192.168.1.177:5555\tdevice\n"
    "192.168.1.25:35013\tdevice\n"
)


# --- issue: setup prints "Setup complete" and exits 0 with no endpoint saved
# --- and both self-tests failed (multi-device hosts) ------------------------


def test_setup_multi_device_no_responder_fails_loudly(monkeypatch, capsys, tmp_path):
    from phantom_phone.phone import adb as adb_mod
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(devices_seq=[TWO_DEVICES], mdns_stdout=""))
    _stub_provider(monkeypatch)
    monkeypatch.setattr(adb_mod.AdbProvider, "status",
                        lambda self: {"ok": False, "error": "error: more than one device/emulator"})

    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 1
    assert "Setup complete" not in out
    assert "--connect" in out
    assert not (tmp_path / "config.json").exists()


def test_setup_multi_device_probes_and_picks_the_phone(monkeypatch, capsys, tmp_path):
    from phantom_phone.phone import adb as adb_mod
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(devices_seq=[TWO_DEVICES], mdns_stdout=""))
    _stub_provider(monkeypatch)
    monkeypatch.setattr(adb_mod.AdbProvider, "status",
                        lambda self: {"ok": self.serial == "192.168.1.25:35013",
                                      "device": self.serial, "battery_pct": 50})

    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 0
    assert "Setup complete" in out
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["serial"] == "192.168.1.25:35013"


def test_setup_self_test_failure_is_not_success(monkeypatch, capsys, tmp_path):
    from phantom_phone.phone import adb as adb_mod
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(devices_seq=[DEV_CONNECTED], mdns_stdout=""))
    _stub_provider(monkeypatch)

    def boom(self):
        raise RuntimeError("screencap failed: error: more than one device/emulator")

    monkeypatch.setattr(adb_mod.AdbProvider, "screenshot", boom)

    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 1
    assert "Setup complete" not in out
    assert "screencap failed" in out
    assert not (tmp_path / "config.json").exists()


def test_setup_only_device_state_counts(monkeypatch, capsys, tmp_path):
    """An offline/unauthorized entry must not be treated as a connected device."""
    noisy = ("List of devices attached\n"
             "192.168.1.177:5555\tunauthorized\n"
             "192.168.1.25:35013\tdevice\n")
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(devices_seq=[noisy], mdns_stdout=""))
    _stub_provider(monkeypatch)

    rc = doctor.setup()
    out = capsys.readouterr().out
    assert rc == 0
    assert "192.168.1.177:5555" not in out  # never probed / never listed as usable
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert cfg["serial"] == "192.168.1.25:35013"


def test_doctor_prints_mdns_zero_diagnostic(monkeypatch, capsys, tmp_path):
    """Issue: mDNS discovery returning zero services must never be silent."""
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(devices_seq=[DEV_CONNECTED], mdns_stdout=""))

    rc = doctor.doctor()
    out = capsys.readouterr().out
    assert rc == 0
    assert "mDNS: 0 services advertised" in out


def test_setup_connect_timeout_fails_cleanly(monkeypatch, capsys, tmp_path):
    """A hung `adb connect` must end as a clean FAIL, not a traceback."""
    import subprocess as sp

    def fake_run(cmd, **kwargs):
        if cmd[1] == "connect":
            raise sp.TimeoutExpired(cmd, 30)
        if cmd[1:3] == ["mdns", "services"]:
            return _Proc("")
        if cmd[1] == "devices":
            return _Proc(DEV_EMPTY)
        return _Proc("")

    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    _stub_provider(monkeypatch)

    rc = doctor.setup(connect="9.9.9.9:5555")
    out = capsys.readouterr().out
    assert rc == 1
    assert "timed out" in out
    assert "Traceback" not in out


def test_doctor_prints_mdns_count(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", _adb_fake(devices_seq=[DEV_CONNECTED], mdns_stdout=MDNS_OUT))

    rc = doctor.doctor()
    out = capsys.readouterr().out
    assert rc == 0
    assert "mDNS: 1 wireless-debugging endpoint(s) advertised" in out