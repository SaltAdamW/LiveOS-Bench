#!/usr/bin/env bash
# LiveOS-Bench desktop container startup script.
#
# Boots, in order:
#   D-Bus (system + session)  -> AT-SPI2 accessibility bus -> PulseAudio virtual
#   sink/source (LiveOS_Mic / LiveOS_Speaker) -> Xvfb :99 (1440x900x24) ->
#   Openbox -> Dunst -> x11vnc (localhost) -> websockify (noVNC) -> os_daemon.py
#   -> Chromium kiosk pointing at LiveSuite (http://localhost:8765).
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"
export RESOLUTION="${RESOLUTION:-1440x900x24}"
export HOME="${HOME:-/root}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

mkdir -p "${HOME}/.config/openbox" "${HOME}/.config/dunst" /run/dbus /tmp/liveos

# Install desktop config if not already present.
if [ ! -f "${HOME}/.config/openbox/rc.xml" ]; then
  cp /etc/liveos/openbox-rc.xml "${HOME}/.config/openbox/rc.xml" 2>/dev/null || true
fi
if [ ! -f "${HOME}/.config/dunst/dunstrc" ]; then
  cp /etc/liveos/dunstrc "${HOME}/.config/dunst/dunstrc" 2>/dev/null || true
fi

PIDS=()
cleanup() {
  echo "[entrypoint] shutting down..."
  for pid in "${PIDS[@]:-}"; do
    kill "${pid}" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

# --- 1. D-Bus ---------------------------------------------------------------
mkdir -p /run/dbus
if command -v dbus-daemon >/dev/null 2>&1; then
  dbus-daemon --system --fork 2>/dev/null || true
fi
if command -v dbus-launch >/dev/null 2>&1; then
  # shellcheck disable=SC2046
  eval "$(dbus-launch --sh-syntax)"
  export DBUS_SESSION_BUS_ADDRESS
  echo "[entrypoint] DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-}"
else
  # Fallback: a session bus address allows at-spi/dunst to attach best-effort.
  export DBUS_SESSION_BUS_ADDRESS="unix:path=/tmp/liveos/dbus-session"
  (dbus-daemon --session --address="${DBUS_SESSION_BUS_ADDRESS}" --fork 2>/dev/null || true)
fi

# --- 2. AT-SPI2 accessibility bus ------------------------------------------
export GTK_MODULES="gail:atk-bridge"
export NO_AT_BRIDGE=0
if command -v at-spi-bus-launcher >/dev/null 2>&1; then
  at-spi-bus-launcher --launch-immediately &
  PIDS+=($!)
fi
if command -v at-spi2-registryd >/dev/null 2>&1; then
  at-spi2-registryd &
  PIDS+=($!)
fi

# --- 3. PulseAudio virtual sink/source -------------------------------------
if command -v pulseaudio >/dev/null 2>&1; then
  pulseaudio --start --exit-idle-time=-1 --disallow-exit 2>/dev/null \
    || pulseaudio --system --daemonize=yes --exit-idle-time=-1 2>/dev/null \
    || true
  # Give the daemon a beat, then create loopback devices if absent.
  sleep 1
  if command -v pactl >/dev/null 2>&1; then
    pactl load-module module-null-sink sink_name=LiveOS_Speaker \
      sink_properties=device.description=LiveOS_Speaker 2>/dev/null || true
    pactl load-module module-remap-source master=LiveOS_Speaker.monitor \
      source_name=LiveOS_Mic source_properties=device.description=LiveOS_Mic 2>/dev/null || true
    pactl set-default-sink LiveOS_Speaker 2>/dev/null || true
    pactl set-default-source LiveOS_Mic 2>/dev/null || true
  fi
fi

# --- 4. Xvfb virtual framebuffer -------------------------------------------
Xvfb "${DISPLAY}" -screen 0 "${RESOLUTION}" -ac +extension GLX +render -noreset &
PIDS+=($!)
sleep 1

# --- 5. Window manager (Openbox) -------------------------------------------
if command -v openbox >/dev/null 2>&1; then
  openbox &
  PIDS+=($!)
fi

# --- 6. Notification daemon (Dunst, top-right transient toasts) ------------
if command -v dunst >/dev/null 2>&1; then
  dunst -conf "${HOME}/.config/dunst/dunstrc" &
  PIDS+=($!)
fi

# --- 7. x11vnc raw localhost VNC (<3ms) ------------------------------------
if command -v x11vnc >/dev/null 2>&1; then
  x11vnc -display "${DISPLAY}" -localhost -nopw -forever -shared -wait 5 -defer 5 &
  PIDS+=($!)
fi

# --- 8. noVNC fullscreen loopback (WebSocket bridge) -----------------------
if command -v websockify >/dev/null 2>&1; then
  websockify --web /usr/share/novnc 6080 localhost:5900 &
  PIDS+=($!)
fi

# --- 9. OS control daemon (FastAPI, port 8766) ------------------------------
python3 "${SCRIPT_DIR}/os_daemon.py" &
PIDS+=($!)

# --- 10. Chromium kiosk/app pointing at LiveSuite --------------------------
BROWSER=""
for candidate in google-chrome chromium chromium-browser google-chrome-stable; do
  if command -v "${candidate}" >/dev/null 2>&1; then
    BROWSER="${candidate}"
    break
  fi
done

if [ -n "${BROWSER}" ]; then
  "${BROWSER}" \
    --no-sandbox \
    --disable-dev-shm-usage \
    --disable-gpu \
    --disable-software-rasterizer \
    --disable-features=TranslateUI \
    --no-first-run \
    --no-default-browser-check \
    --window-size=1440,900 \
    --window-position=0,0 \
    --kiosk \
    --app="http://localhost:8765" \
    >/tmp/liveos/chromium.log 2>&1 &
  PIDS+=($!)
else
  echo "[entrypoint] WARNING: no Chromium browser found; LiveSuite UI not launched." >&2
fi

echo "[entrypoint] LiveOS-Bench desktop is up (DISPLAY=${DISPLAY})."
echo "[entrypoint] LiveSuite=8765 os_daemon=8766 vnc=5900 novnc=6080 rtp=8554"

# Wait on the primary foreground process (os_daemon / chromium) so the
# container stays alive; trap-based cleanup handles the rest.
wait
