"""Perceive-act agent loop.

Consumes only the PhoneProvider interface (never adb directly) and a Grounder.
Every action is followed by a verification observation; repeated failures and
grounder outages end the goal with ok=False instead of crashing.
"""
from __future__ import annotations

import os

from dataclasses import dataclass, field

from phantom_phone.agent.grounder import Decision, Grounder, GrounderError
from phantom_phone.phone.base import PhoneProvider
from phantom_phone.protocol import Action, ActionResult

MAX_CONSECUTIVE_FAILURES = 3

# Forced final prompt when the step budget runs out: the goal must end with
# the model's own account of what happened — including what turned out to be
# absent on the phone — instead of a bare "budget exhausted" line.
WRAPUP_PROMPT = (
    "The step budget is now exhausted. Do NOT propose another action. "
    "Return done=true and put an honest summary in 'answer': what you "
    "accomplished, what state the phone is in, and — stated explicitly — "
    "what the requested information turned out to be if it does not exist "
    "on this phone (e.g. 'no email field is present on this contact card')."
)

def _shrink_for_vlm(png: bytes) -> bytes:
    """Re-encode the screenshot as a compact JPEG before the VLM call.

    Tap coordinates come from the UI dump, not the image, so a 480px-wide
    JPEG grounds just as well while being ~40x smaller than the raw PNG
    (measured ~0.6s faster per call on flash-tier models). Set
    PHANTOM_PHONE_IMAGE_MAX_W=0 to send full-resolution PNG. Never raises —
    on any decode failure the original bytes pass through unchanged.
    """
    try:
        max_w = int(os.environ.get("PHANTOM_PHONE_IMAGE_MAX_W", "480"))
    except ValueError:
        max_w = 0
    if max_w <= 0:
        return png
    try:
        import io

        from PIL import Image
        img = Image.open(io.BytesIO(png))
        if img.width > max_w:
            ratio = max_w / img.width
            img = img.resize((max_w, int(img.height * ratio)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=80)
        return buf.getvalue()
    except Exception:
        return png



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
    history: list[str] = field(default_factory=list)
    paused: bool = False


class AgentLoop:
    def __init__(self, provider: PhoneProvider, grounder: Grounder):
        self.provider = provider
        self.grounder = grounder

    def run(self, goal: str, max_steps: int = 40, autonomy: str = "autonomous",
            on_step=None, history: list[str] | None = None, steps_done: int = 0,
            control=None) -> GoalResult:
        """Run the perceive-act loop.

        ``history``/``steps_done`` let a paused goal resume where it left off.
        ``control`` is an optional callable polled at each step boundary,
        returning None to continue, "pause" to suspend, or "cancel" to abort.
        """
        history = list(history or [])
        steps: list[StepLog] = []
        consecutive_failures = 0
        final_screenshot = b""

        for step in range(steps_done + 1, max_steps + 1):
            if control is not None:
                cmd = control()
                if cmd == "cancel":
                    return GoalResult(ok=False, answer=f"cancelled by user after step {step - 1}",
                                      steps=steps, history=history,
                                      final_screenshot=self.provider.screenshot())
                if cmd == "pause":
                    return GoalResult(ok=False, answer=f"paused after step {step - 1}",
                                      steps=steps, history=history, paused=True,
                                      final_screenshot=self.provider.screenshot())
            if self.provider.ensure_awake():
                history.append("step 0: screen was off; device woken before observing")
            tree = self.provider.ui_tree()
            screenshot = self.provider.screenshot()
            activity_before = tree.activity or self.provider.status().get("activity", "")
            try:
                decision = self.grounder.decide(goal, history, tree, _shrink_for_vlm(screenshot))
            except GrounderError as exc:
                return GoalResult(ok=False, answer=f"grounder failure: {exc}",
                                  steps=steps, history=history,
                                  final_screenshot=self.provider.screenshot())

            if decision.done:
                return GoalResult(ok=True, answer=decision.answer or "goal achieved",
                                  steps=steps, history=history,
                                  final_screenshot=screenshot)

            if decision.action is None:
                return GoalResult(ok=False, answer="model produced no action",
                                  steps=steps, history=history,
                                  final_screenshot=screenshot)

            if autonomy == "supervised":
                steps.append(StepLog(step=step, action=decision.action, ok=False,
                                     thought="awaiting-approval",
                                     activity_before=activity_before, activity_after=activity_before))
                return GoalResult(ok=False, answer=f"supervised: approval needed for {decision.action.to_dict()}",
                                  steps=steps, history=history,
                                  final_screenshot=screenshot)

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
                        steps=steps, history=history,
                        final_screenshot=self.provider.screenshot(),
                    )
            else:
                consecutive_failures = 0

        # Budget exhausted: one forced wrap-up decision so the goal ends with
        # the model's own summary (including explicit absence findings) rather
        # than a bare "budget exhausted" line. Best-effort — a grounder failure
        # here falls back to the generic answer.
        wrap_history = history + [f"system: {WRAPUP_PROMPT}"]
        try:
            wrap_tree = self.provider.ui_tree()
            wrap_decision = self.grounder.decide(
                goal, wrap_history, wrap_tree, _shrink_for_vlm(self.provider.screenshot()))
            if wrap_decision.answer:
                return GoalResult(
                    ok=False,
                    answer=(f"step budget exhausted after {max_steps} steps — "
                            f"model summary: {wrap_decision.answer}"),
                    steps=steps, history=wrap_history,
                    final_screenshot=self.provider.screenshot(),
                )
        except GrounderError:
            pass
        return GoalResult(ok=False, answer=f"step budget exhausted after {max_steps} steps",
                          steps=steps, history=history,
                          final_screenshot=self.provider.screenshot())


def run_goal(provider: PhoneProvider, grounder: Grounder, goal: str,
             max_steps: int = 40, autonomy: str = "autonomous", on_step=None) -> GoalResult:
    """Convenience one-shot entry point."""
    loop = AgentLoop(provider, grounder)
    try:
        return loop.run(goal, max_steps=max_steps, autonomy=autonomy, on_step=on_step)
    finally:
        provider.close()
