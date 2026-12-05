# Phantom Phone Gateway Protocol (v0)

The contract between a **backend** (agent runtime) and a **phone gateway**
(device-side implementation). Any backend that speaks HTTP+JSON per this
document can drive any gateway that implements it.

## Conventions

- All routes require `Authorization: Bearer <TOKEN>` except `GET /health`.
- JSON bodies; UTF-8; timestamps are Unix epoch seconds (float).
- Coordinates are absolute screen pixels, origin top-left.

## Backend → Gateway (v1 REST surface)

| Route | Method | Body | Response |
|---|---|---|---|
| `/health` | GET | — | `{"ok": true}` |
| `/status` | GET | — | `{"device": str, "battery_pct": int|null, "current_app": str, "activity": str}` |
| `/screenshot` | GET | — | `image/png` bytes |
| `/ui-tree` | GET | — | `{"activity": str, "elements": [Element]}` |
| `/action` | POST | `{"type": ..., "params": {...}}` | `{"ok": bool, "detail": str}` |
| `/events` | GET | — | `{"events": [PhoneEvent]}` (drains queue) |
| `/events` | POST | PhoneEvent (ingest) | `{"ok": true}` |

### Element

```json
{"id": 0, "text": "Search", "content_desc": "", "cls": "android.widget.EditText",
 "bounds": [100, 200, 400, 260], "clickable": true}
```

`bounds` = `[left, top, right, bottom]`.

### Action

```json
{"type": "tap",    "params": {"x": 300, "y": 640}}
{"type": "swipe",  "params": {"x1": 300, "y1": 800, "x2": 300, "y2": 300, "ms": 300}}
{"type": "text",   "params": {"text": "lo-fi beats"}}
{"type": "key",    "params": {"code": "BACK"}}
{"type": "launch", "params": {"package": "com.google.android.youtube"}}
```

`code` ∈ `BACK | HOME | ENTER`. `ActionResult.ok=false` means the gateway could
not perform the action; the backend must treat it as a failed step.

### PhoneEvent (Gateway → Backend)

```json
{"type": "notification", "package": "com.example.app", "text": "Payment posted", "ts": 1764619200.0}
```

Gateways POST events to the backend's ingest URL; backends may also drain via
`GET /events`.

## Versioning

Additive changes bump the minor (v0.1); breaking changes bump major and keep
the old routes for one minor release. Gateways expose their version at
`/status` as `"protocol": "0.1"`.
