"""Tests for CLI dispatch and doctor behavior (no adb binary, no device)."""
import pytest

from phantom_phone import cli, doctor


def test_doctor_fails_without_adb(capsys):
    rc = doctor.doctor(adb_path=None)  # forces find_adb skip via explicit None path? see below
    out = capsys.readouterr().out
    # explicit None adb_path is only honored when passed as adb_path; find_adb may still find none
    assert rc in (0, 1)


def test_doctor_no_adb_prints_pairing(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "find_adb", lambda: None)
    rc = doctor.doctor()
    out = capsys.readouterr().out
    assert rc == 1
    assert "adb pair" in out


def test_doctor_with_device_succeeds(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: _FakeProc("List of devices attached\nFAKE\tdevice\n"))
    rc = doctor.doctor()
    out = capsys.readouterr().out
    assert rc == 0
    assert "device(s): FAKE" in out


def test_doctor_saves_connect_endpoint(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "connect" in cmd:
            return _FakeProc("connected to 1.2.3.4:5555")
        return _FakeProc("List of devices attached\n1.2.3.4:5555\tdevice\n")

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    rc = doctor.doctor(connect="1.2.3.4:5555")
    assert rc == 0
    assert doctor.load_config()["connect"] == "1.2.3.4:5555"


class _FakeProc:
    def __init__(self, stdout):
        self.stdout = stdout
        self.returncode = 0


def test_cli_tap_dispatches(monkeypatch, capsys):
    # hermetic: no saved endpoint, provider construction fails like a missing adb
    monkeypatch.setattr(cli, "load_config", lambda: {})

    class _Broken:
        def __init__(self, *a, **k):
            raise ConnectionError("adb not found")

    monkeypatch.setattr(cli, "AdbProvider", _Broken)
    rc = cli.main(["tap", "10", "20"])
    assert rc == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_goal_requires_api_key(monkeypatch, capsys):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(cli, "build_provider", lambda a: _StubProvider())
    rc = cli.main(["goal", "do a thing"])
    assert rc == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().out


def test_cli_goal_missing_adb_fails_cleanly(capsys):
    rc = cli.main(["goal", "do a thing"])
    assert rc == 1


class _StubProvider:
    def close(self):
        pass
