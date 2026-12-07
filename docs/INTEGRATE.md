# Using Phantom Phone with any agent (no framework required)

Phantom Phone is protocol-first: the gateway is a plain REST server with bearer
auth, so **any** LLM agent that can make HTTP calls can drive your phone.
Hermes, Claude, GPT, n8n, LangGraph, AutoGen, a 50-line Python script — the
phone doesn't care what the brain is.

Three integration modes, easiest first:

---

## Mode 1 — zero code: use the bundled agent loop

The repo ships a complete perceive-act loop with VLM grounding. You only need
an [OpenRouter](https://openrouter.ai) API key (or swap in any OpenAI-compatible
endpoint):

```bash
pip install "phantom-phone[server]"
export OPENROUTER_API_KEY=sk-or-...
phantom-phone goal "open YouTube and search for lo-fi beats"
```

That's it — the agent screenshots the screen, reasons over it with a vision
model, taps/types/swipes, verifies each step, and reports with screenshot
proof. Useful flags:

```bash
phantom-phone goal "..." --autonomy supervised   # propose actions, execute nothing
phantom-phone goal "..." --max-steps 25          # raise the step budget
```

`PHANTOM_PHONE_VISION_MODEL` swaps the grounding model (default
`google/gemini-3.5-flash`).

---

## Mode 2 — raw REST: point any agent at the gateway

Run the gateway once:

```bash
export PHANTOM_PHONE_TOKEN=$(openssl rand -hex 24)
phantom-phone serve --host 127.0.0.1 --port 8765
```

Every route except `/health` requires `Authorization: Bearer $PHANTOM_PHONE_TOKEN`
(fail-closed: unset token = every authed route refuses). Now give your agent
these tools, however it defines them:

| Operation | Call |
|---|---|
| See the screen | `GET /screenshot` → PNG (`?max_w=480` → small JPEG) |
| Read the UI | `GET /ui-tree` → elements with bounds + activity |
| Device status | `GET /status` → battery, current app |
| Act | `POST /action` `{"type":"tap","params":{"x":538,"y":2266}}` — also `swipe`, `text`, `key`, `launch` |
| Full autonomy | `POST /goal` `{"goal":"...","autonomy":"autonomous","max_steps":15}` |
| Watch progress | `GET /goal/status` → step log |
| Pause / resume / stop | `POST /goal/pause` · `POST /goal/resume` · `POST /goal/cancel` |

curl examples:

```bash
T="Authorization: Bearer $PHANTOM_PHONE_TOKEN"
curl -s -H "$T" http://127.0.0.1:8765/status
curl -s -H "$T" -o screen.png http://127.0.0.1:8765/screenshot
curl -s -H "$T" -H "Content-Type: application/json" \
  -d '{"type":"launch","params":{"package":"com.google.android.youtube"}}' \
  http://127.0.0.1:8765/action
curl -s -H "$T" -H "Content-Type: application/json" \
  -d '{"goal":"open YouTube and search for lo-fi beats"}' \
  http://127.0.0.1:8765/goal
curl -s -H "$T" -X POST http://127.0.0.1:8765/goal/cancel
```

This is all a ChatGPT action, an OpenAI function-calling loop, or an n8n
workflow needs. A minimal OpenAI-style tool schema for the `action` route:

```json
{"type": "function", "function": {"name": "phone_action", "description":
 "Tap, swipe, type, press a key, or launch an app on the user's Android phone",
 "parameters": {"type": "object", "properties": {
   "type": {"type": "string", "enum": ["tap", "swipe", "text", "key", "launch"]},
   "x": {"type": "integer"}, "y": {"type": "integer"},
   "text": {"type": "string"}, "key": {"type": "string"},
   "package": {"type": "string"}}, "required": ["type"]}}}
```

Your model decides the tool call; your code forwards it to `POST /action` and
returns `{"ok": ..., "detail": ...}` as the tool result. Attach
`GET /screenshot` output as a vision input for full closed-loop grounding.

---

## Mode 3 — embed as a library

```python
from phantom_phone.phone.adb import AdbProvider
from phantom_phone.agent.loop import AgentLoop
from phantom_phone.agent.grounder import OpenRouterGrounder

provider = AdbProvider(connect="192.0.2.50:43219")
grounder = OpenRouterGrounder(model="google/gemini-3.5-flash", api_key="sk-or-...")
result = AgentLoop(provider, grounder).run("open YouTube and search for lo-fi beats")
print(result.ok, result.answer)
```

The loop consumes only the `PhoneProvider` interface — mock it, wrap it, or
implement your own transport (that's what the v2 KMP client does).

## Mode 4 — MCP clients (Claude Desktop, Hermes, Cursor, ...)

`phantom-phone mcp` runs a stdio MCP server wrapping the local ADB provider
directly — no gateway hop, no token, no extra dependencies. It exposes ten
tools that mirror the CLI: `status`, `screenshot` (480px JPEG, returned as MCP
image content), `ui_tree` (ids + labels + tap-target bounds), `tap`, `swipe`,
`text`, `key`, `launch`, `events`, `wake`.

Add it to an MCP client as a stdio command:

```json
{
  "mcpServers": {
    "phantom-phone": {
      "command": "phantom-phone",
      "args": ["mcp"]
    }
  }
}
```

(Or use the `phantom-phone-mcp` console script as the command directly.) The
server reads the same env vars / saved config as the CLI, so a phone already
paired by `phantom-phone setup` just works. There is no built-in goal loop in
MCP mode — the client's own agent decides what to tap using the `ui_tree` /
`screenshot` observations.


---

## Mode 5 — MacroDroid (control over the internet, no ADB)

Every mode above needs the phone paired over wireless-debugging ADB. MacroDroid
(v6.2+) can invert that: its **AI Tool (MCP)** trigger turns the phone itself
into an MCP *server*, delivered over the internet via Firebase Cloud Messaging.

- Works over **cellular / any network** — no ADB, no LAN, no tailnet.
- The tool call round trip is `AI app -> mcp.macrodroid.com -> FCM -> phone ->
  macro runs -> reply`. Measured end-to-end: ~2-5 s.
- Each macro = one tool: the macro name becomes the tool name, the trigger
  description becomes the tool description, and **ADD PARAMETER** values
  arrive in local variables (`{lv=name}`) before the macro runs.
- The device MCP server URL is shown on the trigger config screen
  (`https://mcp.macrodroid.com/<device-id>`). Treat it like a password — anyone
  holding it can invoke your macros.

Starter toolset that ships well (verified on a Samsung SM-F976U1, MacroDroid
6.2.9):

| Tool | Params | Reply |
| --- | --- | --- |
| `phone_status` | — | `Battery {battery} percent, {battery_status}` (magic text) |
| `toggle_torch` | — | `Flashlight toggled` |
| `open_app` | `app_name` (package) | `Launched {lv=app_name}` |
| `open_url` | `url` | `Opened {lv=url}` |

To wire it into an agent that only speaks stdio MCP, bridge the remote server
with [`mcp-remote`](https://www.npmjs.com/package/mcp-remote):

```bash
npm i -g mcp-remote
# Claude Desktop / any stdio MCP client:
"command": "node",
"args": ["<npm-global>/mcp-remote/dist/proxy.js",
         "https://mcp.macrodroid.com/<your-device-id>"]
```

**Scope note:** tool calls transit Google and MacroDroid relays, so keep this
mode to convenience actions (status, torch, app launch, open URL) — not
sensitive ones. Full-screen autonomous driving still needs the ADB modes above;
MacroDroid is the always-reachable fallback when the phone leaves the network.


---

## Remote setups

The gateway and the agent don't have to run on the same machine as the phone —
wireless debugging works over your LAN or any overlay network (e.g. Tailscale).
Bind the gateway to a private interface, or put it behind a reverse proxy;
the bearer token is the only auth layer, so don't expose it to the open
internet as-is.

## Coming next

- Docker packaging, the v2 KMP phone client, multi-app sessions — see the
  roadmap in the README. (Event-driven triggers via MacroDroid shipped as
  Mode 5 above.)
