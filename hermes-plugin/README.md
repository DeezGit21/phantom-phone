# Phantom Phone plugin for Hermes

Watch your agent drive your phone without leaving the chat: a live phone
mirror, a goal console, and a per-goal vision-model picker — all inside a
Hermes Desktop pane.

![](../media/hermes-pane.png)

## What it shows

- **Live mirror** — the phone's screen, polled every 2 s, with distinct
  `phone offline` vs `gateway unreachable` states so you can tell a sleeping
  phone from a dead gateway.
- **Goal console** — type a goal, press `GO`, watch the steps stream in; stop,
  pause, resume, or cancel mid-run.
- **Model picker** — pick any vision model from the gateway's `/models` catalog
  (latency + cost shown); the choice rides along on every goal you send.

## Install

1. Run a gateway somewhere the phone can reach (e.g. your LAN / tailnet):

   ```bash
   PHANTOM_PHONE_TOKEN=<token> phantom-phone serve --host 127.0.0.1 --port 8765
   ```

2. Copy this folder to your Hermes desktop-plugins directory:

   ```bash
   cp -r hermes-plugin "$HERMES_HOME/desktop-plugins/phantom-phone-view"
   ```

   (`~/.hermes/desktop-plugins/` by default; `C:\Users\<you>\AppData\Local\hermes\desktop-plugins\`
   on Windows.)

3. Save the gateway token as `token.txt` **next to `plugin_api.py`**:

   ```bash
   echo -n <token> > .../dashboard/token.txt
   ```

4. If the gateway is not on this machine, point the backend at it:

   ```bash
   PHANTOM_PHONE_GATEWAY=http://192.0.2.10:8765
   ```

   (default `http://127.0.0.1:8765`; set it in the environment the Hermes
   gateway starts in).

5. Reload desktop plugins in Hermes (⌘K → **Reload desktop plugins**).

The Python backend (`plugin_api.py`) needs `fastapi` in the gateway's
environment and is mounted automatically on first use; the pane degrades
gracefully to a `gateway unreachable` state if the token or gateway is missing.

Prefer a stdio server to a pane? The same phone is available over MCP —
`phantom-phone mcp` (see [docs/INTEGRATE.md](../docs/INTEGRATE.md)).