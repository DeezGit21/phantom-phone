# Phantom Phone

**Your AI agent, driving a real Android phone — observe, decide, act, verify.**

![demo](media/demo.mp4)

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

## Design principles

- **Protocol-first:** the phone↔backend protocol (`docs/PROTOCOL.md`) is the
  core artifact. Any agent backend can implement it. Hermes is just the first
  reference implementation — bring your own LLM/agent.
- **Phone side is swappable:** v1 talks ADB (dev/enthusiast setup); the v2
  product client is a KMP app. The brain never changes.
- **Per-flow autonomy:** safe flows run autonomous, risky flows supervised.
- **Fail-closed gateway:** every server route requires a bearer token
  (`PHANTOM_PHONE_TOKEN`); unset token → all authed routes refuse (403).

## Quickstart (once a device is paired)

```bash
pip install -e ".[server]"
phantom-phone doctor          # checks adb, pairing, connectivity
phantom-phone snap            # screenshot of the connected phone
phantom-phone dump            # readable UI tree (labels + tap coordinates)
phantom-phone goal "open YouTube and search for Hermes agent"   # autonomous loop (needs OPENROUTER_API_KEY)
```

Set `PHANTOM_PHONE_VISION_MODEL` to swap the grounding VLM (default
`google/gemini-3.5-flash` via OpenRouter).

## Pairing your phone (one-time)

1. Enable Developer Options → Wireless debugging.
2. Tap **Pair device with pairing code**, then run
   `adb pair <phone-ip>:<pairing-port> <code>` from this machine
   (full walkthrough: `docs/PAIRING.md`).
3. `phantom-phone doctor --connect <phone-ip>:<main-port>` connects and saves the
   endpoint to `~/.config/phantom-phone/config.json`.

## Components

| Piece | Path | Role |
|---|---|---|
| Protocol models | `phantom-phone/protocol.py` | shared message types |
| Phone providers | `phantom-phone/phone/` | ADB + mock implementations |
| Gateway server | `phantom-phone/server/` | HTTP surface for any backend |
| Agent runtime | `phantom-phone/agent/` | perceive-act loop + VLM grounder |
| Hermes skill | `hermes_skill/` | reference backend integration |

## Status

v1 is live-tested end-to-end on a physical device (screenshot capture, UI-tree
grounding, taps/typing/keys, autonomous goals with verification). See
`docs/specs/` and `docs/plans/` for design and the task breakdown. Roadmap:
event-driven triggers via MacroDroid, KMP phone client, multi-app sessions.

## License

MIT — see [LICENSE](LICENSE).
