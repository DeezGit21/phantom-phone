"""Gateway server: HTTP surface over a PhoneProvider.

The v1 server runs in-process with the provider (ADB harness on the same host);
the wire format is identical to what a v2 remote phone gateway will serve.
Auth is bearer-token based and FAILS CLOSED: if PHONEPILOT_TOKEN is unset, every
authed route returns 403.
"""
from __future__ import annotations

import fastapi
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response

from phonepilot.phone.base import PhoneProvider
from phonepilot.protocol import Action, ActionResult, PhoneEvent, UiTree

PROTOCOL_VERSION = "0.1"


def create_app(provider: PhoneProvider, token: str | None) -> FastAPI:
    app = FastAPI(title="PhonePilot Gateway Server", version=PROTOCOL_VERSION)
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

    @app.post("/action", dependencies=[Depends(require_token)])
    def action(body: dict) -> dict:
        try:
            act = Action.from_dict(body)
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"bad action: {exc}") from exc
        result: ActionResult = provider.execute(act)
        return {"ok": result.ok, "detail": result.detail}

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
