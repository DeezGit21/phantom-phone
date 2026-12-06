"""Tests for _shrink_for_vlm (downscale-before-VLM)."""
import io
import os

from PIL import Image

from phantom_phone.agent.loop import _shrink_for_vlm


def _png(width, height):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "steelblue").save(buf, format="PNG")
    return buf.getvalue()


def test_shrink_reduces_and_reencodes_jpeg():
    big = _png(1080, 2520)
    out = _shrink_for_vlm(big)
    assert len(out) < len(big)  # real screenshots shrink ~40x; flat-color PNGs less
    assert out[:3] == b"\xff\xd8\xff"  # JPEG magic
    img = Image.open(io.BytesIO(out))
    assert img.width == 480
    assert abs(img.height - 1120) <= 2


def test_shrink_skips_when_at_or_below_max_w():
    small = _png(480, 100)
    out = _shrink_for_vlm(small)
    assert out[:3] == b"\xff\xd8\xff"  # still re-encoded to JPEG
    assert Image.open(io.BytesIO(out)).width == 480


def test_shrink_env_disable_passes_through(monkeypatch):
    big = _png(1080, 2520)
    monkeypatch.setenv("PHANTOM_PHONE_IMAGE_MAX_W", "0")
    assert _shrink_for_vlm(big) is big


def test_shrink_garbage_passthrough():
    garbage = b"not an image at all"
    assert _shrink_for_vlm(garbage) is garbage