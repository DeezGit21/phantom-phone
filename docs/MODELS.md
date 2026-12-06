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
- a **screenshot** of the current screen,
- the goal text and the condensed step history.

The model must answer with one action (or `done`). There is no chain-of-
thought tooling here — grounding is a single grounded call per step, so model
choice is mostly about vision quality and response latency.

## Configuration

| Setting | Default | Notes |
|---|---|---|
| `OPENROUTER_API_KEY` | — | required for `goal` (CLI) and `POST /goal` (gateway). Missing key → clean `503`/`FAIL`, never a hang. |
| `PHANTOM_PHONE_VISION_MODEL` | `google/gemini-3.5-flash` | any OpenRouter slug with image input. |

Override per run:

```bash
PHANTOM_PHONE_VISION_MODEL=google/gemini-3.5-flash-lite phantom-phone goal "..."
```

For the always-on gateway, set it in the unit's `EnvironmentFile` and
`systemctl --user restart phantom-phone-gateway`.

A model needs: **image input** on the OpenRouter chat-completions API and
decent instruction-following for the JSON response shape. Text-only or
weakly-grounded models will tap wrong coordinates — the UI dump mitigates
this (labels + bounds are in the prompt), but vision is what disambiguates
overlapping/dynamic UI.

## Measured latencies

Vision call, real screenshot + real UI dump, 2 runs each, trivial
grounding task (identify current app):

| Model | Latency | Notes |
|---|---|---|
| `google/gemini-3.5-flash` (default) | **~2.4 s** | best quality/latency balance; the default for a reason |
| `google/gemini-3.5-flash-lite` | **~1.3–1.8 s** | clearly faster, still grounded correctly here; try it if steps feel slow |
| `google/gemini-3.8-flash` | **~4.6–6 s** | heavier; no grounding win on phone-sized UI |

Fixed per-step overhead (adb, same setup, 3 runs each):

| Operation | Latency |
|---|---|
| `screencap` → PNG (1080×2520) | ~0.9 s |
| `uiautomator dump` (UI tree) | ~2.2 s |
| tap/act + next observation | ~0.3 s |

**Per-step wall clock with the default model: ~6–7 s** (screenshot + tree +
model + act). A 10-step goal completes in about a minute. The UI-tree dump —
not the model — is the second-biggest fixed cost; skip-goal tasks that don't
need grounding (fixed scripts, `snap`/`dump`/`tap` directly) don't pay it.

## Image payload (and a tuning note)

The loop currently sends the **full-resolution PNG** (~1.8 MB, ~2.4 MB as
base64) per step. A 480-px JPEG re-encode of the same frame is ~44 KB (40×
smaller) and measured ~0.6 s faster per call on `gemini-3.5-flash`, with no
loss in grounding accuracy at phone UI sizes — tap coordinates come from the
UI dump, not the image. Downscaling before send is on the roadmap as a
transparent win; until then, nothing for you to do — the numbers above
already include the full-size payload.

## Cost

One model call per step. Each call is one image (~1.8 MB PNG today) + ~2–4 K
text tokens of prompt/history. On flash-tier Gemini pricing that is fractions
of a cent per step; a 15-step goal (the default cap) rounds to about a cent.
Flash-tier models keep goals effectively free; the heavier 3.8-tier above is
~3–4× per call with no grounding benefit on this task.