"""Gateway server: HTTP surface over a PhoneProvider.

The v1 server runs in-process with the provider (ADB harness on the same host);
the wire format is identical to what a v2 remote phone gateway will serve.
Auth is bearer-token based and FAILS CLOSED: if PHANTOM_PHONE_TOKEN is unset, every
authed route returns 403.
"""
from __future__ import annotations

import os
import threading
import time

import fastapi
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response

from phantom_phone.phone.base import PhoneProvider
from phantom_phone.models import MODELS, default_model, default_base_url, acceptable_model
from phantom_phone.protocol import Action, ActionResult, PhoneEvent, UiTree

PROTOCOL_VERSION = "0.1"


def default_max_steps() -> int:
    """Server-wide step budget: 40 by default (multi-step phone goals burn
    10-15 steps easily), tunable via PHANTOM_PHONE_MAX_STEPS."""
    try:
        return max(1, int(os.environ.get("PHANTOM_PHONE_MAX_STEPS", "40")))
    except ValueError:
        return 40


def create_app(provider: PhoneProvider, token: str | None) -> FastAPI:
    app = FastAPI(title="Phantom Phone Gateway Server", version=PROTOCOL_VERSION)
    # browser clients (e.g. desktop-app panes) fetch cross-origin; bearer auth still gates every authed route
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def require_token(request: Request) -> None:
        if not token:
            raise HTTPException(status_code=403, detail="server token not configured")
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {token}":
            raise HTTPException(status_code=403, detail="invalid token")

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "protocol": PROTOCOL_VERSION}

    @app.get("/status", dependencies=[Depends(require_token)])
    def status() -> dict:
        return provider.status()

    @app.get("/screenshot", dependencies=[Depends(require_token)])
    def screenshot(max_w: int | None = None) -> Response:
        try:
            png = provider.screenshot()
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if max_w and max_w > 0:
            try:
                import io

                from PIL import Image
                img = Image.open(io.BytesIO(png))
                if img.width > max_w:
                    ratio = max_w / img.width
                    img = img.resize((max_w, int(img.height * ratio)), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    img.convert("RGB").save(buf, format="JPEG", quality=80)
                    return Response(content=buf.getvalue(), media_type="image/jpeg")
            except Exception:
                pass  # fall back to the raw PNG rather than failing the pane
        return Response(content=png, media_type="image/png")

    @app.get("/ui-tree", dependencies=[Depends(require_token)])
    def ui_tree() -> dict:
        tree: UiTree = provider.ui_tree()
        return tree.to_dict()

    @app.get("/models", dependencies=[Depends(require_token)])
    def models() -> dict:
        return {"default": default_model(), "models": MODELS}

    @app.post("/action", dependencies=[Depends(require_token)])
    def action(body: dict) -> dict:
        try:
            act = Action.from_dict(body)
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"bad action: {exc}") from exc
        result: ActionResult = provider.execute(act)
        return {"ok": result.ok, "detail": result.detail}

    goal_state: dict = {
        "running": False, "paused": False, "goal": None, "steps": [], "ok": None,
        "answer": None, "started": None, "finished": None,
        "cancel_requested": False, "pause_requested": False,
        "history": [], "steps_done": 0, "autonomy": "autonomous",
        "max_steps": default_max_steps(),
        "model": None,
    }

    def _spawn_goal_worker() -> None:
        def worker() -> None:
            try:
                from phantom_phone.agent.grounder import OpenRouterGrounder
                from phantom_phone.agent.loop import AgentLoop

                model = goal_state.get("model") or default_model()
                grounder = OpenRouterGrounder(model=model, api_key=os.environ["OPENROUTER_API_KEY"],
                                               base_url=default_base_url())

                def record(step_log) -> None:
                    act_dict = step_log.action.to_dict() if step_log.action is not None else None
                    goal_state["steps"].append({
                        "step": step_log.step, "ok": step_log.ok,
                        "thought": step_log.thought, "action": act_dict,
                    })

                def control() -> str | None:
                    if goal_state["cancel_requested"]:
                        return "cancel"
                    if goal_state["pause_requested"]:
                        return "pause"
                    return None

                loop = AgentLoop(provider, grounder)
                result = loop.run(goal_state["goal"], max_steps=goal_state["max_steps"],
                                  autonomy=goal_state["autonomy"], on_step=record,
                                  history=goal_state["history"],
                                  steps_done=goal_state["steps_done"],
                                  control=control)
                goal_state["history"] = result.history
                goal_state["steps_done"] += len([s for s in result.steps if s.action is not None])
                if result.paused:
                    goal_state["paused"] = True
                    goal_state["answer"] = result.answer
                    next_step = goal_state["steps"][-1]["step"] + 1 if goal_state["steps"] else 1
                    goal_state["steps"].append({
                        "step": next_step, "ok": None, "thought": "paused",
                        "action": None, "answer": result.answer,
                    })
                else:
                    goal_state["ok"] = result.ok
                    goal_state["answer"] = result.answer
                    # the loop only records executed actions; surface the terminal decision too
                    next_step = goal_state["steps"][-1]["step"] + 1 if goal_state["steps"] else 1
                    goal_state["steps"].append({
                        "step": next_step, "ok": result.ok, "thought": "done",
                        "action": None, "answer": result.answer,
                    })
            except Exception as exc:  # noqa: BLE001 — worker must never die silently
                goal_state["ok"] = False
                goal_state["answer"] = f"server error: {exc}"
            finally:
                goal_state["running"] = False
                goal_state["finished"] = time.time()

        threading.Thread(target=worker, daemon=True).start()

    @app.post("/goal", dependencies=[Depends(require_token)])
    def start_goal(body: dict) -> dict:
        goal = (body or {}).get("goal")
        if not goal or not isinstance(goal, str):
            raise HTTPException(status_code=400, detail="goal (string) required")
        if goal_state["running"]:
            raise HTTPException(status_code=409, detail="a goal is already running")
        if goal_state["paused"]:
            raise HTTPException(status_code=409,
                                detail="a goal is paused; resume or cancel it first")
        if not os.environ.get("OPENROUTER_API_KEY"):
            raise HTTPException(status_code=503, detail="OPENROUTER_API_KEY not configured on gateway")
        autonomy = (body or {}).get("autonomy", "autonomous")
        if autonomy not in ("autonomous", "supervised"):
            raise HTTPException(status_code=422, detail="autonomy must be autonomous|supervised")
        try:
            max_steps = int((body or {}).get("max_steps", default_max_steps()))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="max_steps must be an int")
        model = (body or {}).get("model") or default_model()
        if not acceptable_model(model):
            raise HTTPException(status_code=422, detail="model must be a vendor/model slug (or, with PHANTOM_PHONE_VISION_BASE_URL set, the local server name)")

        goal_state.update(running=True, paused=False, goal=goal, steps=[], ok=None, answer=None,
                          started=time.time(), finished=None,
                          cancel_requested=False, pause_requested=False,
                          history=[], steps_done=0, autonomy=autonomy, max_steps=max_steps,
                          model=model)
        _spawn_goal_worker()
        return {"started": True, "goal": goal, "autonomy": autonomy, "model": model}

    @app.get("/goal/status", dependencies=[Depends(require_token)])
    def goal_status() -> dict:
        return dict(goal_state)

    @app.post("/goal/pause", dependencies=[Depends(require_token)])
    def pause_goal() -> dict:
        if not goal_state["running"]:
            raise HTTPException(status_code=409, detail="no goal is running")
        goal_state["pause_requested"] = True
        # cooperative: takes effect at the next step boundary (an in-flight
        # adb action / vision call is allowed to finish first)
        return {"ok": True, "pausing": True}

    @app.post("/goal/resume", dependencies=[Depends(require_token)])
    def resume_goal() -> dict:
        if goal_state["running"]:
            raise HTTPException(status_code=409, detail="a goal is already running")
        if not goal_state["paused"]:
            raise HTTPException(status_code=409, detail="no paused goal to resume")
        if not os.environ.get("OPENROUTER_API_KEY"):
            raise HTTPException(status_code=503, detail="OPENROUTER_API_KEY not configured on gateway")
        goal_state.update(running=True, paused=False, ok=None, answer=None,
                          cancel_requested=False, pause_requested=False, finished=None)
        _spawn_goal_worker()
        return {"resumed": True, "goal": goal_state["goal"], "steps_done": goal_state["steps_done"]}

    @app.post("/goal/cancel", dependencies=[Depends(require_token)])
    def cancel_goal() -> dict:
        if goal_state["running"]:
            goal_state["cancel_requested"] = True
            goal_state["pause_requested"] = False
            # cooperative: takes effect at the next step boundary
            return {"ok": True, "cancelling": True}
        if goal_state["paused"]:
            # discard the paused goal outright
            goal_state.update(paused=False, ok=False, answer="cancelled (paused goal discarded)",
                              finished=time.time())
            next_step = goal_state["steps"][-1]["step"] + 1 if goal_state["steps"] else 1
            goal_state["steps"].append({
                "step": next_step, "ok": False, "thought": "done",
                "action": None, "answer": "cancelled (paused goal discarded)",
            })
            return {"ok": True, "cancelled": True}
        raise HTTPException(status_code=409, detail="no goal is running or paused")

    @app.get("/events", dependencies=[Depends(require_token)])
    def drain_events() -> dict:
        events = provider.drain_events()
        return {"events": [e.to_dict() for e in events]}

    @app.post("/events", dependencies=[Depends(require_token)])
    def ingest_event(body: dict) -> dict:
        try:
            event = PhoneEvent.from_dict(body)
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"bad event: {exc}") from exc
        ingest = getattr(provider, "push_event", None)
        if ingest is None:
            raise HTTPException(status_code=501, detail="provider does not accept event ingest")
        ingest(event)
        return {"ok": True}

    return app
