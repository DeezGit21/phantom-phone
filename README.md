# Phantom Phone

**Your AI agent, driving your Android phone — observe, decide, act, verify.**

https://github.com/DeezGit21/phantom-phone/assets/demo.mp4

<p align="center">
  <img src="media/architecture.png" alt="Phantom Phone architecture: your agent → gateway server → agent runtime → ADB → Android phone" width="100%">
</p>

An agent sets a goal; Phantom Phone captures the screen (UI tree first, vision
grounding when needed), decides the next step, taps/types/swipes, verifies the
result, and reports back — with screenshot proof. No human touches the screen.

```text
$ phantom-phone goal --autonomy autonomous "open YouTube and search for Hermes agent"
step 1 [ok] {'type': 'launch', 'params': {'package': 'com.google.android.youtube'}} — Launching YouTube.
step 2 [ok] {'type': 'tap', 'params': {'x': 2188, 'y': 163}} — Tapping the Search button.
step 3 [ok] {'type': 'text', 'params': {'text': 'Hermes agent'}} — Typing 'Hermes agent'.
step 4 [ok] {'type': 'tap', 'params': {'x': 1128, 'y': 264}} — Tapping the 'hermes agent' suggestion.
OK: YouTube has been opened and 'Hermes agent' has been searched successfully.
```

In this recorded run, the agent is told to read an incoming text and draft (not
send) a reply — it opens Messages, reads the thread, taps the input field, and
types the draft autonomously while the desktop pane mirrors every step live:

<p align="center">
  <img src="media/still-home.png" width="30%" alt="Live phone mirror in the desktop pane">
  <img src="media/still-typing.png" width="30%" alt="Agent typing a draft reply in Messages">
  <img src="media/still-done.png" width="30%" alt="Goal finished: draft typed, not sent">
</p>

## Built for [Hermes](https://github.com/NousResearch/hermes-agent), works with any agent

Phantom Phone was built for the Hermes desktop agent as its first home: it
ships a **Hermes plugin** — a live phone-mirror pane with a goal console and a
per-goal vision-model picker — that docks into Hermes's right sidebar, so you
watch your agent tap through a real phone without leaving the chat.

<p align="center">
  <img src="media/hermes-pane.png" alt="The Phantom Phone pane inside Hermes Desktop: live phone mirror, goal console, model picker" width="320">
</p>

Install it from [`hermes-plugin/`](hermes-plugin/) — or run the same phone as
an MCP server with `phantom-phone mcp` for Claude Desktop, Cursor, or any other
MCP client. And because the gateway is plain REST, anything that can make an
HTTP call can drive your phone: Claude, GPT, n8n, LangGraph, a shell script.
The bundled perceive-act loop (Mode 1 below) is just the reference
implementation:

1. **Zero code** — `phantom-phone goal "..."` runs the full autonomous loop
   with any OpenRouter vision model.
2. **Raw REST** — give your agent the `GET /screenshot`, `GET /ui-tree`,
   `POST /action`, `POST /goal` tools; curl examples and an OpenAI-style tool
   schema in [docs/INTEGRATE.md](docs/INTEGRATE.md).
3. **As a library** — `AgentLoop(provider, grounder)` embeds in your own
   runtime; the loop never touches ADB directly, only the provider interface.
4. **MCP** — `phantom-phone mcp` runs a stdio MCP server exposing the phone as
   ten standard tools (`status`, `screenshot`, `ui_tree`, `tap`, `swipe`,
   `text`, `key`, `launch`, `events`, `wake`) — one-line integration for
   Claude Desktop, Hermes, Cursor, and any other MCP client
   ([docs/INTEGRATE.md](docs/INTEGRATE.md)).
5. **MacroDroid (cellular)** — no ADB at all: with the MacroDroid *AI Tool
   (MCP)* trigger the phone itself becomes an MCP server reachable over the
   internet (Firebase push), so the agent can reach it over cellular.
   Verified starter tools: `phone_status`, `toggle_torch`, `open_app`,
   `open_url`
   ([Mode 5 in docs/INTEGRATE.md](docs/INTEGRATE.md#mode-5--macrodroid-control-over-the-internet-no-adb)).

## Design principles

- **Protocol-first:** the phone↔backend protocol (`docs/PROTOCOL.md`) is the
  core artifact. Any agent backend can implement it. The bundled runtime is
  just the first reference implementation — bring your own LLM/agent.
- **Phone side is swappable:** v1 talks ADB (dev/enthusiast setup); the v2
  product client is a KMP app. The brain never changes.
- **Per-flow autonomy:** safe flows run autonomous, risky flows supervised.
- **Fail-closed gateway:** every server route requires a bearer token
  (`PHANTOM_PHONE_TOKEN`); unset token → all authed routes refuse (403).
- **Control mid-run:** pause, resume, or cancel a running goal at any step
  boundary; the phone screen auto-wakes if it was asleep.

## Quickstart

All commands below run in a terminal (bash/zsh/PowerShell) on the machine
with `adb` — after `pip install`, start with `phantom-phone setup`:

```bash
pip install "phantom-phone[server]"
phantom-phone setup           # ONE command: finds your phone, connects, saves, self-tests
phantom-phone doctor          # checks adb, pairing, connectivity
phantom-phone snap            # screenshot of the connected phone
phantom-phone dump            # readable UI tree (labels + tap coordinates)
phantom-phone goal "open YouTube and search for Hermes agent"   # autonomous loop (needs OPENROUTER_API_KEY)
phantom-phone serve --host 127.0.0.1 --port 8765                # REST gateway for your own agent
phantom-phone mcp                                               # stdio MCP server for Claude Desktop / Hermes / Cursor
```

Set `PHANTOM_PHONE_VISION_MODEL` to swap the grounding VLM (default
`deepseek/deepseek-v4.1-flash-1017` via OpenRouter — fastest option that still
grounds reliably), or `PHANTOM_PHONE_VISION_BASE_URL` to run vision fully
locally (Ollama / LM Studio / any OpenAI-compatible server). Which model to
pick, what a step costs in time and money, and measured latencies:
[docs/MODELS.md](docs/MODELS.md).

## Setup & pairing

**Easiest path** — with Wireless debugging enabled on the phone, run this in
a terminal:

```bash
phantom-phone setup
```

`setup` discovers the phone over mDNS, connects, **saves the port-independent
mDNS endpoint** (so it keeps working across phone reboots, which rotate the
wireless-debugging port), and self-tests with a status + screenshot round-trip.
Pass `--connect <ip>:<port>` if discovery can't see the phone.

**First-time pairing** (only needed once):

1. Enable Developer Options → Wireless debugging.
2. Tap **Pair device with pairing code**, then run
   `adb pair <phone-ip>:<pairing-port> <code>` in a terminal on this machine
   (full walkthrough: `docs/PAIRING.md`).
3. `phantom-phone setup` (or `doctor --connect <phone-ip>:<main-port>`) connects
   and saves the endpoint to `~/.config/phantom-phone/config.json`.

## Components

| Piece | Path | Role |
|---|---|---|
| Protocol models | `phantom_phone/protocol.py` | shared message types |
| Phone providers | `phantom_phone/phone/` | ADB + mock implementations |
| Gateway server | `phantom_phone/server/` | HTTP surface for any backend |
| MCP server | `phantom_phone/mcp.py` | stdio tools for MCP clients |
| MacroDroid mode | any agent + [MacroDroid](https://www.macrodroid.org/) | cellular fallback: status / torch / launch / open-URL tools over FCM |
| Hermes plugin | `hermes-plugin/` | desktop pane + backend proxy |
| Agent runtime | `phantom_phone/agent/` | perceive-act loop + VLM grounder |
| Wire format | `docs/PROTOCOL.md` | the core artifact (v2-compatible) |

## Security

- Bearer-token auth on every route; fails closed if the token is unset.
- Bind to a private interface or reverse-proxy it — don't expose the token to
  the open internet as-is.
- FLAG_SECURE screens (banking, DRM) screenshot black — an Android platform
  restriction, documented in `docs/PAIRING.md`.
- Supervised mode proposes every action and executes nothing.

## Status

v1 is live-tested end-to-end on a physical device (screenshot capture, UI-tree
grounding, taps/typing/keys, autonomous goals with verification, pause/resume/
cancel). See `docs/specs/` for the design. Roadmap: Docker packaging,
event-driven triggers via MacroDroid, KMP phone client, multi-app sessions.

## License

MIT — see [LICENSE](LICENSE).
