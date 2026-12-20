"""Tests for CLI dispatch and doctor behavior (no adb binary, no device)."""
import pytest

from phantom_phone import cli, doctor


def test_doctor_fails_without_adb(monkeypatch, capsys):
    """find_adb returns None when no adb binary exists — hermetic: no real adb
    calls, no real saved config reaching a live `adb connect`."""
    monkeypatch.delenv("PHONEPILOT_ADB", raising=False)

    class _WhichFail:
        returncode = 1
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):
        assert cmd[:2] == ["which", "adb"], f"unexpected real call: {cmd}"
        return _WhichFail()

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    assert doctor.find_adb() is None
    monkeypatch.setattr(doctor, "find_adb", lambda: None)
    rc = doctor.doctor()
    assert rc == 1
    assert "adb pair" in capsys.readouterr().out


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


def test_doctor_hung_connect_reports_not_crashes(monkeypatch, capsys, tmp_path):
    """Unroutable endpoint: `adb connect` hangs -> clean message, rc 1, no traceback."""
    import subprocess as sp

    monkeypatch.setattr(doctor, "find_adb", lambda: "/fake/adb")
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")

    def fake_run(cmd, **kwargs):
        if "connect" in cmd:
            raise sp.TimeoutExpired(cmd, 30)
        if "devices" in cmd:
            return _FakeProc("List of devices attached\n\n")
        return _FakeProc("")  # mdns services -> nothing advertised

    monkeypatch.setattr(doctor.subprocess, "run", fake_run)
    rc = doctor.doctor(connect="9.9.9.9:5555")
    out = capsys.readouterr().out
    assert rc == 1
    assert "timed out" in out
    assert "Traceback" not in out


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


# --- issue: doctor --connect is rejected by argparse, but the README and the
# --- tool's own pairing instructions both print it that way -----------------


def test_doctor_accepts_subcommand_connect(monkeypatch, capsys, tmp_path):
    seen = {}
    monkeypatch.setattr(cli, "run_doctor",
                        lambda connect=None, adb_path=None: seen.update(connect=connect, adb=adb_path) or 0)
    monkeypatch.setattr(doctor, "CONFIG_PATH", tmp_path / "config.json")
    rc = cli.main(["doctor", "--connect", "1.2.3.4:5555"])
    assert rc == 0
    assert seen["connect"] == "1.2.3.4:5555"


def test_global_connect_survives_subcommand(monkeypatch, tmp_path):
    """`--connect` BEFORE the subcommand must not be clobbered by the
    subparser default (a bare default=None on the subparser used to reset it)."""
    seen = {}
    monkeypatch.setattr(doctor, "setup",
                        lambda connect=None, adb_path=None: seen.update(connect=connect) or 0)
    rc = cli.main(["--connect", "9.9.9.9:5555", "setup"])
    assert rc == 0
    assert seen["connect"] == "9.9.9.9:5555"


# --- issue: local vision via PHANTOM_PHONE_VISION_BASE_URL still requires
# --- OPENROUTER_API_KEY ------------------------------------------------------


def test_goal_local_endpoint_skips_api_key(monkeypatch, capsys):
    from types import SimpleNamespace

    captured = {}

    class FakeGrounder:
        def __init__(self, model, api_key, base_url):
            captured.update(model=model, api_key=api_key, base_url=base_url)

    def fake_run_goal(provider, grounder, goal, **kw):
        captured["goal"] = goal
        return SimpleNamespace(steps=[], final_screenshot=None, ok=True, answer="done")

    monkeypatch.setenv("PHANTOM_PHONE_VISION_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(cli, "build_provider", lambda a: _StubProvider())
    monkeypatch.setattr("phantom_phone.agent.grounder.OpenRouterGrounder", FakeGrounder)
    monkeypatch.setattr("phantom_phone.agent.loop.run_goal", fake_run_goal)

    rc = cli.main(["goal", "what app is in the foreground?", "--model", "qwen2.5vl:7b"])
    out = capsys.readouterr().out
    assert rc == 0
    assert captured["api_key"] == "local"
    assert captured["base_url"] == "http://localhost:11434/v1"
    assert "OPENROUTER_API_KEY not required" in out
    assert "OK: done" in out


def test_goal_still_requires_api_key_on_openrouter(monkeypatch, capsys):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("PHANTOM_PHONE_VISION_BASE_URL", raising=False)
    monkeypatch.setattr(cli, "build_provider", lambda a: _StubProvider())
    rc = cli.main(["goal", "do a thing"])
    assert rc == 1
    assert "OPENROUTER_API_KEY" in capsys.readouterr().out
