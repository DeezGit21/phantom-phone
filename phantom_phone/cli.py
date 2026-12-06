"""Phantom Phone CLI: doctor, snap, dump, tap, text, key, app, goal."""
from __future__ import annotations

import argparse
import os
import sys
import time

from phantom_phone.doctor import doctor as run_doctor, load_config
from phantom_phone.models import default_model, default_base_url
from phantom_phone.phone.adb import AdbProvider
from phantom_phone.phone.base import PhoneProvider


def build_provider(args: argparse.Namespace) -> PhoneProvider:
    connect = getattr(args, "connect", None)
    serial = getattr(args, "serial", None) or ""
    if not connect and not serial:
        # fall back to the endpoint saved by `doctor --connect`
        connect = load_config().get("connect")
    return AdbProvider(serial=serial, adb_path=args.adb, connect=connect)


def cmd_doctor(args) -> int:
    return run_doctor(connect=args.connect, adb_path=args.adb)


def cmd_setup(args) -> int:
    from phantom_phone.doctor import setup as run_setup
    return run_setup(connect=args.connect, adb_path=args.adb)


def cmd_snap(args) -> int:
    png = build_provider(args).screenshot()
    path = f"screenshot-{int(time.time())}.png"
    with open(path, "wb") as fh:
        fh.write(png)
    print(path)
    return 0


def cmd_dump(args) -> int:
    tree = build_provider(args).ui_tree()
    print(f"activity: {tree.activity}")
    for e in tree.elements:
        l, t, r, b = e.bounds
        label = e.text or e.content_desc or e.cls
        print(f"  id={e.id} '{label}' clickable={e.clickable} bounds=[{l},{t}][{r},{b}]")
    return 0


def cmd_action(args) -> int:
    from phantom_phone.protocol import Action

    if args.command == "tap":
        act = Action.tap(args.x, args.y)
    elif args.command == "text":
        act = Action.text(args.value)
    elif args.command == "key":
        act = Action.key(args.value)
    elif args.command == "app":
        act = Action.launch(args.value)
    else:
        print(f"unknown command: {args.command}")
        return 2
    result = build_provider(args).execute(act)
    print(("OK: " if result.ok else "FAIL: ") + result.detail)
    return 0 if result.ok else 1


def cmd_mcp(args) -> int:
    from phantom_phone.mcp import main as mcp_main

    return mcp_main()


def cmd_serve(args) -> int:
    import uvicorn
    from phantom_phone.server.app import create_app

    token = os.environ.get("PHANTOM_PHONE_TOKEN")
    if not token:
        print("FAIL: PHANTOM_PHONE_TOKEN not set — refusing to serve unauthenticated")
        return 1
    provider = build_provider(args)
    app = create_app(provider, token)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_goal(args) -> int:
    from phantom_phone.agent.grounder import OpenRouterGrounder
    from phantom_phone.agent.loop import run_goal

    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("FAIL: OPENROUTER_API_KEY not set")
        return 1
    model = args.model or default_model()
    grounder = OpenRouterGrounder(model=model, api_key=api_key, base_url=default_base_url())
    result = run_goal(build_provider(args), grounder, args.goal,
                      max_steps=args.max_steps, autonomy=args.autonomy)
    for s in result.steps:
        mark = "ok" if s.ok else "FAIL"
        act = s.action.to_dict() if s.action else "(none)"
        print(f"  step {s.step} [{mark}] {act} — {s.thought}")
    if result.final_screenshot:
        path = f"goal-final-{int(time.time())}.png"
        with open(path, "wb") as fh:
            fh.write(result.final_screenshot)
        print(f"final screenshot: {path}")
    print(("OK: " if result.ok else "FAIL: ") + result.answer)
    return 0 if result.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="phantom-phone", description="Drive an Android phone for AI agents")
    parser.add_argument("--adb", default=os.environ.get("PHANTOM_PHONE_ADB",
                                                        os.environ.get("PHONEPILOT_ADB", "adb")))
    parser.add_argument("--connect", default=os.environ.get("PHANTOM_PHONE_CONNECT",
                                                              os.environ.get("PHONEPILOT_CONNECT")))
    parser.add_argument("--serial", default=os.environ.get("PHANTOM_PHONE_SERIAL",
                                                             os.environ.get("PHONEPILOT_SERIAL")))
    sub = parser.add_subparsers(dest="command", required=True)

    p_setup = sub.add_parser("setup", help="one-command onboarding: discover, connect, save, self-test")
    p_setup.add_argument("--connect", default=None, help="phone ip:port (otherwise discovered via mDNS)")
    p_setup.set_defaults(func=cmd_setup)

    sub.add_parser("doctor").set_defaults(func=cmd_doctor)
    sub.add_parser("snap").set_defaults(func=cmd_snap)
    sub.add_parser("dump").set_defaults(func=cmd_dump)

    p_tap = sub.add_parser("tap")
    p_tap.add_argument("x", type=int)
    p_tap.add_argument("y", type=int)
    p_tap.set_defaults(func=cmd_action)

    for name, dest in (("text", "value"), ("key", "value"), ("app", "value")):
        p = sub.add_parser(name)
        p.add_argument(dest)
        p.set_defaults(func=cmd_action)

    p_goal = sub.add_parser("goal")
    p_goal.add_argument("goal")
    p_goal.add_argument("--max-steps", type=int, default=40)
    p_goal.add_argument("--autonomy", choices=["autonomous", "supervised"], default="autonomous")
    p_goal.add_argument("--model", default=None,
                        help="OpenRouter vision model slug (default: PHANTOM_PHONE_VISION_MODEL or catalog default)")
    p_goal.set_defaults(func=cmd_goal)

    p_serve = sub.add_parser("serve")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.set_defaults(func=cmd_serve)

    sub.add_parser("mcp", help="run the MCP stdio server (Claude Desktop, Hermes, Cursor, ...)").set_defaults(func=cmd_mcp)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConnectionError, RuntimeError) as exc:
        print(f"FAIL: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
