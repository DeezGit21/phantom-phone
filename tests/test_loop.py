"""Tests for the perceive-act agent loop (FakeGrounder + MockProvider, no device/API)."""
import pytest

from phantom_phone.agent.grounder import Decision, FakeGrounder, GrounderError
from phantom_phone.agent.loop import AgentLoop
from phantom_phone.phone.mock import MockProvider
from phantom_phone.protocol import Action

SCRIPT = {
    "home": {
        "package": "com.launcher",
        "elements": [
            {"id": 0, "text": "YouTube", "content_desc": "next:video",
             "bounds": [0, 0, 100, 50], "clickable": True},
        ],
    },
    "video": {"package": "com.google.android.youtube", "elements": []},
    "settings": {"package": "com.android.settings", "elements": []},
}


def make(decisions):
    return MockProvider(SCRIPT, start="home"), FakeGrounder(decisions)


def test_happy_path_reaches_done():
    provider, grounder = make([
        Decision(action=Action.launch("com.google.android.youtube"), done=False, thought="open yt"),
        Decision(action=Action.tap(50, 25), done=False, thought="engage"),
        Decision(action=None, done=True, answer="video playing", thought="done"),
    ])
    result = AgentLoop(provider, grounder).run("open youtube")
    assert result.ok
    assert result.answer == "video playing"
    assert [s.action for s in result.steps] == [Action.launch("com.google.android.youtube"), Action.tap(50, 25)]
    assert result.final_screenshot.startswith(b"\x89PNG")
    assert provider.action_log[-1] == Action.tap(50, 25)


def test_three_consecutive_failures_abort():
    provider, grounder = make([Decision(action=Action.tap(999, 999), done=False) for _ in range(3)])
    result = AgentLoop(provider, grounder).run("do the impossible")
    assert not result.ok
    assert "stuck after 3 consecutive failed actions" in result.answer
    assert len(result.steps) == 3


def test_failure_counter_resets_on_success():
    provider, grounder = make([
        Decision(action=Action.tap(999, 999), done=False),   # fail 1
        Decision(action=Action.launch("com.google.android.youtube"), done=False),  # ok, resets
        Decision(action=Action.tap(999, 999), done=False),   # fail 1 again
        Decision(action=Action.launch("com.google.android.youtube"), done=False),
        Decision(action=None, done=True, answer="survived"),
    ])
    result = AgentLoop(provider, grounder).run("try things")
    assert result.ok and result.answer == "survived"
    assert len(result.steps) == 4


def test_supervised_mode_executes_nothing():
    provider, grounder = make([Decision(action=Action.launch("com.google.android.youtube"), done=False)])
    result = AgentLoop(provider, grounder).run("open youtube", autonomy="supervised")
    assert not result.ok
    assert "supervised" in result.answer
    assert provider.action_log == []  # nothing executed
    assert result.steps[0].thought == "awaiting-approval"


def test_grounder_error_ends_goal_cleanly():
    provider, grounder = make([])
    grounder.decide = lambda *a, **k: (_ for _ in ()).throw(GrounderError("network down"))
    result = AgentLoop(provider, grounder).run("anything")
    assert not result.ok
    assert "grounder failure" in result.answer


def test_model_without_action_ends_goal():
    provider, grounder = make([Decision(action=None, done=False, thought="lost")])
    result = AgentLoop(provider, grounder).run("goal")
    assert not result.ok
    assert "no action" in result.answer


def test_step_budget_exhaustion():
    provider, grounder = make([Decision(action=Action.launch("com.android.settings"), done=False)] * 20)
    result = AgentLoop(provider, grounder).run("loop forever", max_steps=5)
    assert not result.ok
    assert "step budget exhausted" in result.answer
    assert len(result.steps) == 5


def test_budget_exhaustion_forces_wrapup_summary():
    """Exhausted budget ends with the model's own account, not a bare line."""
    provider, grounder = make([
        Decision(action=Action.launch("com.android.settings"), done=False),
        Decision(action=Action.launch("com.android.settings"), done=False),
        Decision(action=None, done=True, thought="wrapup",
                 answer="contact card opened; no email field is stored on it"),
    ])
    result = AgentLoop(provider, grounder).run("find his email", max_steps=2)
    assert not result.ok
    assert "step budget exhausted after 2 steps" in result.answer
    assert "no email field is stored" in result.answer
    # the wrap-up call was explicitly told the budget ran out
    assert any("step budget is now exhausted" in h for h in grounder.calls[-1]["history"])


def test_wrapup_grounder_failure_falls_back_to_generic():
    provider, grounder = make([])
    calls = {"n": 0}

    def decide(goal, history, tree, png):
        calls["n"] += 1
        if calls["n"] <= 2:
            return Decision(action=Action.launch("com.android.settings"), done=False)
        raise GrounderError("wrap-up call failed")

    grounder.decide = decide
    result = AgentLoop(provider, grounder).run("g", max_steps=2)
    assert not result.ok
    assert result.answer == "step budget exhausted after 2 steps"
    assert calls["n"] == 3  # 2 loop steps + 1 failed wrap-up
