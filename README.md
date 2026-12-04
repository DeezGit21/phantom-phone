# PhonePilot

**Protocol-first framework that lets any AI agent see and drive an Android phone.**

An agent sets a goal; PhonePilot captures the screen (UI tree first, vision
grounding when needed), decides the next step, taps/types/swipes via the phone
gateway, verifies the result, and reports back — with screenshot proof.

- **Protocol-first:** the phone↔backend protocol (`docs/PROTOCOL.md`) is the
  core artifact. Any agent backend can implement it. Hermes is just the first.
- **Phone side is swappable:** v1 talks ADB (dev/enthusiast setup); the v2
  product client is a KMP app. The brain never changes.
- **Per-flow autonomy:** safe flows run autonomous, risky flows supervised.

## Status

v1 in progress — core loop, gateway server, ADB provider, Hermes skill.
See `docs/specs/` and `docs/plans/` for design and task breakdown.

## Quickstart (once a device is paired)

```bash
pip install -e ".[server]"
phonepilot doctor          # checks adb, pairing, connectivity
phonepilot snap            # screenshot -> stdout file
phonepilot goal "open YouTube and search for lo-fi beats"
```

## Components

| Piece | Path | Role |
|---|---|---|
| Protocol models | `phonepilot/protocol.py` | shared message types |
| Phone providers | `phonepilot/phone/` | ADB + mock implementations |
| Gateway server | `phonepilot/server/` | HTTP surface for any backend |
| Agent runtime | `phonepilot/agent/` | perceive-act loop + VLM grounder |
| Hermes skill | `hermes_skill/` | reference backend integration |

## Setup guide (your phone, once)

1. Enable Developer Options → Wireless debugging.
2. Pair from the machine running PhonePilot: `phonepilot doctor` walks you
   through `adb pair` (code shown on the phone).
3. Keep wireless debugging on; MacroDroid (optional) restores the port after
   reboots and POSTs events to the gateway server.
