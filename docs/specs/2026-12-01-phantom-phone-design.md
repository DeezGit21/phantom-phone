# Phantom Phone — Design Spec (2026-12-01)

## Purpose

Phantom Phone lets an AI agent **see and drive an Android phone**: read the
screen, decide the next step, tap/type/scroll, and verify the result. First
use: a personal phone assistant driven by chat commands. Product goal: others
install it on their phones with their own backend — **product-shape from day
one**.

## Decisions made (brainstorming 2026-12-01)

1. **Protocol-first, not framework-coupled.** The phone↔backend protocol is
   the product's core artifact. The bundled agent runtime is the *reference*
   backend, never a requirement — bring any LLM/agent framework.
2. **Personal vs public = overlay, not a fork.** One public-clean repo;
   personal config (tokens, endpoints, flows) lives in `personal/`
   (gitignored).
3. **Phone side: prototype first.** v1 proves the loop over ADB (wireless
   debugging) + MacroDroid (events, port recovery). The v2 client is a KMP app
   (AccessibilityService + MediaProjection) speaking the same protocol.
4. **Interaction:** both command-driven (chat/command → goal) and event-driven
   (phone events → backend agent reacts).
5. **Autonomy: configurable per flow** — safe flows autonomous, risky
   supervised.
6. **Demo scenarios (north star, phased):** (a) a command → agent navigates,
   verifies, reports with screenshot proof; (b) a notification event wakes the
   agent; (c) multi-app flows ("check my calendar and text a contact I'm
   running late").

## Architecture — four components, one protocol

1. **Phone Gateway** (phone side; "hands and eyes"): v1 = ADB harness
   (screencap, uiautomator dump, input injection) + MacroDroid (event triggers,
   wireless-debugging port recovery after reboot). v2 = KMP app. Both speak the
   same protocol; the brain never knows which implementation it talks to.
2. **Gateway Server** (backend side): small server holding the phone session;
   mirrors gateway operations over HTTP; ingests phone events. v1 runs on a
   home server; for the product, the same server ships as a self-hostable
   package (Docker).
3. **Agent runtime** (the brain): perceive-act loop —
   goal → observe (UI dump first, screenshot+VLM grounding second) → decide →
   act → verify (re-capture, compare) → next step or done. Shipped as a library
   any agent framework can call.
4. **The Protocol**: the contract between 1 and 2 (`docs/PROTOCOL.md`).

**Hard boundary:** the agent loop never touches ADB directly — it only speaks
the provider/protocol interface. This is what lets the phone side swap without
touching the brain, and any backend implement the server.

## Key interfaces (v1)

```python
class PhoneProvider(ABC):      # implementations: AdbProvider, MockProvider
    def status(self) -> dict                     # device, battery, current app
    def screenshot(self) -> bytes                # PNG
    def ui_tree(self) -> UiTree                  # elements w/ bounds + activity
    def execute(self, action: Action) -> ActionResult
    def drain_events(self) -> list[PhoneEvent]   # notifications etc.
```

`Action` = tap(x,y) | swipe(x1,y1,x2,y2,ms) | text(s) | key(code) | launch(package).
`AgentLoop.run(goal, max_steps, autonomy) -> GoalResult` (steps log + final screenshot).
Grounder = OpenRouter vision model returning a structured next-action decision.

## Protocol v0 (wire, v2-relevant)

HTTP + JSON. Backend→gateway: `GET /status`, `GET /screenshot`, `GET /ui-tree`,
`POST /action`, `GET /events`. Gateway→backend (events): `POST` envelope
`{type, package, text, ts}`. Bearer-token auth on every route. v1 keeps the same
shapes so the v2 KMP client and remote-server mode drop in without redesign.

## Security

- Every server route requires a bearer token (`PHANTOM_PHONE_TOKEN`).
- Server binds to trusted/private interfaces only; never 0.0.0.0 on shared LANs.
- FLAG_SECURE screens (banking/DRM) screencap black — out of scope, documented.
- Supervised mode: every action is proposed, never auto-executed.

## Phasing

- **v1 (this repo now):** mock-tested core (protocol, providers, server, loop,
  CLI, doctor). Live ADB smoke gated on pairing a phone once.
- **v1.x:** MacroDroid macros (event POST + port recovery), notification-driven
  flows, supervised-mode approval loop via chat.
- **v2 (product):** KMP client, packaging (Docker backend + Play-Store-ready
  client), public launch.

## Testing

TDD against `MockProvider` (scripted screens/actions/events) and a
`FakeGrounder` (scripted decisions) — the whole loop is testable with no device
and no API key. ADB provider unit-tested with mocked subprocess. Live smoke
script (`scripts/live_smoke.py`) is skipped unless a device is connected.

## Prior art

Mobile-Agent, UI-TARS, AndroidWorld, DroidRun — research/desktop patterns; no
shipped protocol-first, any-backend Android product. That is the open lane.
