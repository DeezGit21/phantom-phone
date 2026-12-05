"""Perceive-act agent loop.

Consumes only the PhoneProvider interface (never adb directly) and a Grounder.
Every action is followed by a verification observation; repeated failures and
grounder outages end the goal with ok=False instead of crashing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from phantom_phone.agent.grounder import Decision, Grounder, GrounderError
from phantom_phone.phone.base import PhoneProvider
from phantom_phone.protocol import Action, ActionResult

MAX_CONSECUTIVE_FAILURES = 3


@dataclass
class StepLog:
    step: int
    action: Action | None
    ok: bool
    thought: str
    activity_before: str
    activity_after: str


@dataclass
class GoalResult:
    ok: bool
    answer: str
    steps: list[StepLog] = field(default_factory=list)
    final_screenshot: bytes = b""


class AgentLoop:
    def __init__(self, provider: PhoneProvider, grounder: Grounder):
        self.provider = provider
        self.grounder = grounder

    def run(self, goal: str, max_steps: int = 15, autonomy: str = "autonomous",
            on_step=None) -> GoalResult:
        history: list[str] = []
        steps: list[StepLog] = []
        consecutive_failures = 0
        final_screenshot = b""

        for step in range(1, max_steps + 1):
            if self.provider.ensure_awake():
                history.append("step 0: screen was off; device woken before observing")
            tree = self.provider.ui_tree()
            screenshot = self.provider.screenshot()
            activity_before = tree.activity or self.provider.status().get("activity", "")
            try:
                decision = self.grounder.decide(goal, history, tree, screenshot)
            except GrounderError as exc:
                return GoalResult(ok=False, answer=f"grounder failure: {exc}",
                                  steps=steps, final_screenshot=self.provider.screenshot())

            if decision.done:
                return GoalResult(ok=True, answer=decision.answer or "goal achieved",
                                  steps=steps, final_screenshot=screenshot)

            if decision.action is None:
                return GoalResult(ok=False, answer="model produced no action",
                                  steps=steps, final_screenshot=screenshot)

            if autonomy == "supervised":
                steps.append(StepLog(step=step, action=decision.action, ok=False,
                                     thought="awaiting-approval",
                                     activity_before=activity_before, activity_after=activity_before))
                return GoalResult(ok=False, answer=f"supervised: approval needed for {decision.action.to_dict()}",
                                  steps=steps, final_screenshot=screenshot)

            result = self.provider.execute(decision.action)
            activity_after = self.provider.status().get("activity", "")
            steps.append(StepLog(step=step, action=decision.action, ok=result.ok,
                                 thought=decision.thought,
                                 activity_before=activity_before, activity_after=activity_after))
            if on_step:
                on_step(steps[-1])
            history.append(f"step {step}: {decision.action.to_dict()} -> "
                           f"{'ok' if result.ok else 'FAILED: ' + result.detail}")

            if not result.ok:
                consecutive_failures += 1
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    return GoalResult(
                        ok=False,
                        answer=f"stuck after {consecutive_failures} consecutive failed actions; "
                               f"last failure: {result.detail}",
                        steps=steps, final_screenshot=self.provider.screenshot(),
                    )
            else:
                consecutive_failures = 0

        return GoalResult(ok=False, answer=f"step budget exhausted after {max_steps} steps",
                          steps=steps, final_screenshot=self.provider.screenshot())


def run_goal(provider: PhoneProvider, grounder: Grounder, goal: str,
             max_steps: int = 15, autonomy: str = "autonomous", on_step=None) -> GoalResult:
    """Convenience one-shot entry point."""
    loop = AgentLoop(provider, grounder)
    try:
        return loop.run(goal, max_steps=max_steps, autonomy=autonomy, on_step=on_step)
    finally:
        provider.close()
