"""Hermes desktop-plugin backend: thin proxy to your Phantom Phone gateway.

Runs inside the Hermes gateway process. The gateway bearer token is read from
token.txt next to this file — never shipped in the frontend or the repo.
"""

import base64
import json
import os
import pathlib
import urllib.request

from fastapi import APIRouter

router = APIRouter()

_HERE = pathlib.Path(__file__).resolve().parent
GATEWAY = os.environ.get("PHANTOM_PHONE_GATEWAY", "http://127.0.0.1:8765")


def _token() -> str | None:
    f = _HERE / "token.txt"
    if f.exists():
        value = f.read_text().strip()
        return value or None
    return None


def _gw(path: str, timeout: float = 10.0) -> bytes:
    tok = _token()
    headers = {"Authorization": f"Bearer {tok}"} if tok else {}
    req = urllib.request.Request(GATEWAY + path, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


@router.get("/health")
def health():
    try:
        return json.loads(_gw("/health", timeout=4.0))
    except Exception as exc:  # noqa: BLE001 — pane needs a soft failure
        return {"ok": False, "error": str(exc)}


@router.get("/status")
def status():
    try:
        return json.loads(_gw("/status", timeout=6.0))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


@router.get("/models")
def models():
    try:
        return json.loads(_gw("/models", timeout=6.0))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "default": None, "models": []}


@router.get("/screenshot")
def screenshot():
    try:
        raw = _gw("/screenshot?max_w=480", timeout=15.0)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "dataUrl": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}


@router.post("/goal")
def start_goal(body: dict):
    try:
        return _post_json("/goal", body, timeout=10.0)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


@router.get("/goal/status")
def goal_status():
    try:
        return json.loads(_gw("/goal/status", timeout=6.0))
    except Exception as exc:  # noqa: BLE001
        return {"running": False, "ok": None, "error": str(exc)}


def _post_json(path: str, payload: dict, timeout: float = 10.0):
    tok = _token()
    headers = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"} if tok else {}
    req = urllib.request.Request(GATEWAY + path, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())