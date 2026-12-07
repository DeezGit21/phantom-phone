"""Vision-model catalog: the single source of truth for models the loop can use.

Latency numbers are MEASURED on the reference rig — Samsung phone (1080x2520)
over wireless ADB, screenshot shrunk to a ~44 KB 480px JPEG, OpenRouter from a
residential connection, Dec 2026, 2 runs of a trivial grounding task — so
treat them as an ordering, not a benchmark. Cost is OpenRouter list price,
USD per 1M tokens (prompt side), None where not published. `tested` marks how
much evidence backs each entry: "production" (ran real goals with it) vs
"benchmark-only" (one trivial task — grounds correctly there, not
battle-tested across screens).
"""
from __future__ import annotations

import os
import string

# Shipped default. Per-machine override: PHANTOM_PHONE_VISION_MODEL in the
# gateway's EnvironmentFile; per-goal override: `model` in the POST /goal body
# or `--model` on the CLI.
FALLBACK_MODEL = "deepseek/deepseek-v4.1-flash-1017"

# Default vision endpoint. Override: PHANTOM_PHONE_VISION_BASE_URL (e.g. a
# local OpenAI-compatible server — Ollama / LM Studio / llama.cpp).
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"

MODELS: list[dict] = [
    {
        "slug": "deepseek/deepseek-v4.1-flash-1017",
        "label": "DeepSeek V4.1 Flash 1017",
        "latency_s": "~1.1-1.4",
        "cost_usd_per_m": 0.02,
        "tested": "production",
        "note": "shipped default; fastest mean + most consistent in the Dec 2026 grounding bench, #1 on OpenRouter",
    },
    {
        "slug": "qwen/qwen4-35b-a3b",
        "label": "Qwen4 35B (A3B)",
        "latency_s": "~0.9",
        "cost_usd_per_m": 0.06,
        "tested": "benchmark-only",
        "note": "fastest grounded run in the Dec 2026 benchmark",
    },
    {
        "slug": "xiaomi/mimo-v2.6-flash-mopd",
        "label": "Xiaomi MiMo v2.6 Flash",
        "latency_s": "~0.9",
        "cost_usd_per_m": 0.25,
        "tested": "benchmark-only",
        "note": "tied fastest; single-task evidence only",
    },
    {
        "slug": "google/gemini-3.5-flash-lite",
        "label": "Gemini 3.5 Flash Lite",
        "latency_s": "~1.1-1.5",
        "cost_usd_per_m": None,
        "tested": "production",
        "note": "previous default; solid but ~0.9s slower than DeepSeek",
    },
    {
        "slug": "google/gemini-3.5-flash",
        "label": "Gemini 3.5 Flash",
        "latency_s": "~2.0-2.4",
        "cost_usd_per_m": None,
        "tested": "production",
        "note": "previous default; better prose, no grounding win",
    },
    {
        "slug": "inclusionai/lingsante-3.1-air-vl",
        "label": "LingSante 3.1 Air VL",
        "latency_s": "~1.4-2.9",
        "cost_usd_per_m": 0.06,
        "tested": "benchmark-only",
        "note": "high variance between runs",
    },
    {
        "slug": "thinkingmachines/inkling-2-mini",
        "label": "Inkling 2 Mini",
        "latency_s": "~1.5 + 24s outlier",
        "cost_usd_per_m": 0.06,
        "tested": "benchmark-only",
        "note": "tail latency makes it unusable for a step loop",
    },
    {
        "slug": "tencent/hy4-flash",
        "label": "Tencent HY4 Flash",
        "latency_s": None,
        "cost_usd_per_m": 0.07,
        "tested": "benchmark-only",
        "note": "returned unusable output in testing - avoid",
    },
    {
        "slug": "google/gemini-3.8-flash",
        "label": "Gemini 3.8 Flash",
        "latency_s": "~4.6-6",
        "cost_usd_per_m": None,
        "tested": "benchmark-only",
        "note": "no grounding win on phone-sized UI",
    },
]

_ALLOWED = set(string.ascii_letters + string.digits + "./-_+")


def default_model() -> str:
    """Effective default: env override if set, else the shipped fallback."""
    return os.environ.get("PHANTOM_PHONE_VISION_MODEL", FALLBACK_MODEL)


def default_base_url() -> str:
    """Vision chat-completions base URL. Override with
    PHANTOM_PHONE_VISION_BASE_URL to point the grounder at a local
    OpenAI-compatible server; trailing slash trimmed."""
    return os.environ.get("PHANTOM_PHONE_VISION_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def is_model_slug(value: object) -> bool:
    """True if value looks like an OpenRouter slug (vendor/model).

    The catalog is a curated list, but any slug-shaped string is allowed as a
    per-goal override so users can try new models without a release.
    """
    if not isinstance(value, str) or not value or len(value) > 80:
        return False
    if value.count("/") != 1 or "/" in value.split("/")[0] or not value.split("/")[1]:
        return False
    return all(c in _ALLOWED for c in value)


def acceptable_model(value: object) -> bool:
    """Model name the goal paths accept. Default (OpenRouter) endpoint:
    vendor/model slugs. A custom PHANTOM_PHONE_VISION_BASE_URL may use the
    local server's own naming (e.g. Ollama name:tag) — any non-empty
    name without whitespace, up to 80 chars."""
    if default_base_url() != DEFAULT_BASE_URL:
        return (isinstance(value, str) and 0 < len(value) <= 80
                and not any(c.isspace() for c in value))
    return is_model_slug(value)


def model_info(slug: str) -> dict | None:
    for entry in MODELS:
        if entry["slug"] == slug:
            return entry
    return None