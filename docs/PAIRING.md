# Pairing your phone (one-time)

Phantom Phone v1 drives the phone over **adb wireless debugging**. Pair once;
the endpoint is saved to `~/.config/phantom-phone/config.json`.

> Do this with the phone in hand — the pairing code appears on the phone screen.

## Steps

1. **Phone:** Settings → Developer options → enable **Wireless debugging**.
   (Developer options: tap Build number 7× in Settings → About phone.)
2. **Phone:** on the Wireless debugging screen, note the IP:port shown under it
   (e.g. `192.0.2.50:43219`) — that's the *main* port.
3. **Phone:** tap **Pair device with pairing code** — note the 6-digit code and
   the *pairing* port (different from the main port).
4. **This machine:**
   ```bash
   adb pair <phone-ip>:<pairing-port>    # enter the 6-digit code when asked
   ```
5. **This machine:**
   ```bash
   phantom-phone doctor --connect <phone-ip>:<main-port>
   ```
   It connects, verifies, and saves the endpoint. Verify with:
   ```bash
   phantom-phone dump      # shows current screen elements + activity
   phantom-phone snap      # writes screenshot-<ts>.png
   ```

## Notes

- The main port changes on each wireless-debugging restart/reboot. Re-run
  `phantom-phone doctor --connect <new-ip>:<port>` after a reboot (or let
  MacroDroid automate it — see below).
- Both phone and machine must be on the same network. A VPN overlay
  (e.g. Tailscale) also works: the phone's overlay-network IP is reachable from
  the machine running the gateway.
- **FLAG_SECURE screens (banking, DRM video) appear black** in screenshots — an
  Android platform restriction, not a Phantom Phone bug.

## Optional: MacroDroid event channel

MacroDroid can POST phone events to the gateway server so the backend agent can
react to notifications:

1. MacroDroid → Macro → Trigger: Notification (pick apps).
2. Action: HTTP POST request →
   `http://<server-ip>:8000/events` with header `Authorization: Bearer <TOKEN>`
   and body (MacroDroid text variables):
   ```json
   {"type": "notification", "package": "{app_name}", "text": "{notification}", "ts": 0}
   ```
3. Optional second macro: on boot → read the wireless-debugging port
   (accessibility) → POST it as `{"type": "adb_port", ...}` so the backend can
   re-run `adb connect` unattended.
