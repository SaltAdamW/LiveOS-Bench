#!/usr/bin/env bash
# LiveOS-Bench v1.0 desktop container startup script.
#
# Boots:
#   D-Bus -> AT-SPI2 -> PulseAudio loopback -> Xvfb :99 (1440x900x24) ->
#   Openbox -> Dunst -> x11vnc -> websockify -> os_daemon.py (/opt/venv/bin/python)
#   -> Chromium with --remote-debugging-port=9222 pointing at LiveSuite (or blank).
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"
export RESOLUTION="${RESOLUTION:-1440x900x24}"
export HOME="${HOME:-/root}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_PY="/opt/venv/bin/python"
if [ ! -x "${VENV_PY}" ]; then
  VENV_PY="$(command -v python3)"
fi

mkdir -p "${HOME}/.config/openbox" "${HOME}/.config/dunst" /run/dbus /tmp/liveos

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
if command -v dbus-daemon >/dev/null 2>&1; then
  dbus-daemon --system --fork 2>/dev/null || true
fi
if command -v dbus-launch >/dev/null 2>&1; then
  # shellcheck disable=SC2046
  eval "$(dbus-launch --sh-syntax)"
  export DBUS_SESSION_BUS_ADDRESS
else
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

# --- 4. Xvfb virtual framebuffer (1440x900x24) -----------------------------
Xvfb "${DISPLAY}" -screen 0 "${RESOLUTION}" -ac +extension GLX +render -noreset &
PIDS+=($!)
sleep 1

# --- 5. Window manager (Openbox) -------------------------------------------
if command -v openbox >/dev/null 2>&1; then
  openbox &
  PIDS+=($!)
fi

# --- 6. Notification daemon (Dunst) ----------------------------------------
if command -v dunst >/dev/null 2>&1; then
  dunst -conf "${HOME}/.config/dunst/dunstrc" &
  PIDS+=($!)
fi

# --- 7. x11vnc + noVNC -----------------------------------------------------
if command -v x11vnc >/dev/null 2>&1; then
  x11vnc -display "${DISPLAY}" -localhost -nopw -forever -shared -wait 5 -defer 5 &
  PIDS+=($!)
fi
if command -v websockify >/dev/null 2>&1; then
  websockify --web /usr/share/novnc 6080 localhost:5900 &
  PIDS+=($!)
fi

# --- 8. OS control & Lisp Machine introspection daemon (:8766) -------------
PYTHONPATH="${APP_DIR}:${PYTHONPATH:-}" "${VENV_PY}" "${SCRIPT_DIR}/os_daemon.py" &
PIDS+=($!)

# --- 9. Chromium with CDP (:9222) bound to localhost -----------------------
BROWSER=""
for candidate in chromium chromium-browser google-chrome; do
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
    --remote-debugging-address=127.0.0.1 \
    --remote-debugging-port=9222 \
    --disable-features=TranslateUI \
    --no-first-run \
    --no-default-browser-check \
    --window-size=1440,900 \
    --window-position=0,0 \
    "about:blank" \
    >/tmp/liveos/chromium.log 2>&1 &
  PIDS+=($!)
else
  echo "[entrypoint] WARNING: no Chromium browser found." >&2
fi

echo "[entrypoint] LiveOS-Bench v1.0 desktop is up (DISPLAY=${DISPLAY})."
echo "[entrypoint] os_daemon=8766 cdp=9222 vnc=5900 novnc=6080"
wait
