# Models & latency

How vision models plug into Phantom Phone, which to pick, and what a goal step
actually costs in time. All numbers below are **measured**, not estimated:
Samsung phone over Wi-Fi ADB, 1080×2520 screen, OpenRouter from a home
connection, Dec 2026.

## What the model does

Each step of a `goal` run makes exactly **one vision-model call**
(`OpenRouterGrounder.decide`). The request is:

- a **system prompt** defining the five actions (`tap`, `swipe`, `text`,
  `key`, `launch`) and the strict minified-JSON response shape,
- the **UI element dump** (labels + tap coordinates, a few KB),
- a **screenshot**, re-encoded to a ~44 KB 480px JPEG before sending
  (see [Image payload](#image-payload)),
- the goal text and the condensed step history.

The model must answer with one action (or `done`). There is no chain-of-
thought tooling here — grounding is a single grounded call per step, so model
choice is mostly about vision quality and response latency.

## Configuration

| Setting | Default | Notes |
|---|---|---|
| `OPENROUTER_API_KEY` | — | required for `goal` (CLI) and `POST /goal` (gateway). Missing key → clean `503`/`FAIL`, never a hang. |
| `PHANTOM_PHONE_VISION_MODEL` | `deepseek/deepseek-v4.1-flash-1017` | any OpenRouter slug with image input. |
| `PHANTOM_PHONE_IMAGE_MAX_W` | `480` | screenshot re-encode width before the VLM call; `0` sends full-res PNG. |

Override per run (`--model` wins, then the env var, then the catalog default):

```bash
phantom-phone goal "..." --model qwen/qwen4-35b-a3b
PHANTOM_PHONE_VISION_MODEL=qwen/qwen4-35b-a3b phantom-phone goal "..."
```

Per goal over the gateway: pass `"model": "<slug>"` in the `POST /goal`
body. Any slug-shaped string (`vendor/model`) is accepted, so new models
can be tried without a release. `GET /models` returns the catalog with
measured latency and cost per entry — the desktop pane's model picker is
built on it.

For the always-on gateway, set it in the unit's `EnvironmentFile` and
`systemctl --user restart phantom-phone-gateway`.

A model needs: **image input** on the OpenRouter chat-completions API and
decent instruction-following for the JSON response shape. Text-only or
weakly-grounded models will tap wrong coordinates — the UI dump mitigates
this (labels + bounds are in the prompt), but vision is what disambiguates
overlapping/dynamic UI.

## Local vision (no cloud)

Any OpenAI-compatible chat-completions endpoint works — Ollama, LM Studio,
llama.cpp's server:

```bash
ollama pull qwen2.5-vl:7b          # or your server's own model pull
export PHANTOM_PHONE_VISION_BASE_URL=http://localhost:11434/v1
export PHANTOM_PHONE_VISION_MODEL=qwen2.5-vl:7b
export OPENROUTER_API_KEY=local     # goal paths require it set; a local endpoint ignores the value
phantom-phone goal "open Contacts and read the first name"
```

With a custom base URL, model names use the local server's own naming
(`name:tag` for Ollama) instead of `vendor/model` slugs — validation relaxes
accordingly. Image payload rules are unchanged (the 480px JPEG below). Expect
several seconds per vision call on a 12 GB-class GPU with a ~7B q4 model —
zero marginal cost and fully offline, but not the ~1 s flash tier. The
latency table below does not cover local servers; measure your own.

## Measured latencies (vision call, real screen, shrunk JPEG payload)

2 runs each, trivial grounding task (identify current app):

| Model | Latency | Notes |
|---|---|---|
| `deepseek/deepseek-v4.1-flash-1017` **(default)** | **~1.1–1.4 s** | #1 on OpenRouter (Dec 2026); fastest mean AND most consistent in our 3-run bench; ~$0.02/M in |
| `google/gemini-3.5-flash-lite` | ~1.1–1.5 s | former default; solid, ~0.9 s slower than DeepSeek |
| `qwen/qwen4-35b-a3b` | **~0.9–1.0 s** | fastest grounded run in the benchmark; worth trying via `PHANTOM_PHONE_VISION_MODEL` |
| `xiaomi/mimo-v2.6-flash-mopd` | **~0.9 s** | tied fastest; single-task evidence only |
| `google/gemini-3.5-flash` | ~2.0–2.4 s | previous default; better prose, no grounding win |
| `inclusionai/lingsante-3.1-air-vl` | ~1.4–2.9 s | high variance between runs |
| `thinkingmachines/inkling-2-mini` | 1.5 s + a 24 s outlier | tail latency makes it unusable for a step loop |
| `tencent/hy4-flash` | n/a | returned unusable output in testing — avoid |
| `google/gemini-3.8-flash` | ~4.6–6 s | no grounding win on phone-sized UI |

The non-Google entries were benchmarked on one trivial task; they're promising
but **not** battle-tested across screens. If you switch to one, watch the first
few goals for mis-grounded taps before trusting it.

Fixed per-step overhead (adb, same setup, 3 runs each):

| Operation | Latency |
|---|---|
| `screencap` → PNG (1080×2520) | ~0.9 s |
| `uiautomator dump` (UI tree) | ~2.2 s |
| tap/act + next observation | ~0.3 s |

**Per-step wall clock with the default model: ~4 s** (screenshot + tree +
model + act). A 10-step goal completes in under a minute. The UI-tree dump —
not the model — is the biggest fixed cost; skip-goal tasks that don't need
grounding (fixed scripts, `snap`/`dump`/`tap` directly) don't pay it.

## Image payload

The loop re-encodes each screenshot from the raw ~1.8 MB PNG to a **~44 KB
480px JPEG** before the VLM call (measured ~0.6 s faster per call on
flash-tier models, zero grounding loss — tap coordinates come from the UI
dump, not the image). Controlled by `PHANTOM_PHONE_IMAGE_MAX_W` (default
`480`; set `0` to send full-resolution PNG). On any re-encode failure the
original PNG passes through unchanged — a step never breaks because of it.

## Cost

One model call per step. Each call is one ~44 KB image + ~2–4 K text tokens of
prompt/history. On flash-tier pricing that is fractions of a cent per step; a
15-step goal (the default cap) rounds to about a cent.