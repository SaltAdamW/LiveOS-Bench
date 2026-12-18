# LiveOS-Bench Linux desktop container (~1GB, Ubuntu 24.04)
#
# Bundles a minimal X11 desktop (Xvfb + Openbox) with a real Chromium browser,
# LibreOffice Calc, terminal, file manager, transient notification daemon
# (Dunst), PulseAudio virtual loopback devices, AT-SPI2 accessibility bus, and
# the GStreamer/H.264+Opus tooling used by Channel B.
#
# Ports:
#   8765  LiveSuite (Playwright-instrumented benchmark UI)
#   8766  os_daemon.py (OS-level HID/clock/notify/nack/ax control)
#   5900  x11vnc raw localhost VNC (<3ms)
#   6080  noVNC fullscreen loopback over WebSocket
#   8554  GStreamer WebRTC/RTP stream (H.264 + Opus)

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DISPLAY=:99 \
    RESOLUTION=1440x900x24 \
    HOME=/root \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1

# --- System packages -------------------------------------------------------
# NOTE: Ubuntu 24.04's `chromium-browser` package is a snap transitional shim
# that cannot run inside Docker (no systemd/snapd). We install a real
# Chromium-based browser (Google Chrome Stable) and symlink it so both
# `chromium` and `chromium-browser` resolve to a working binary.
RUN apt-get update && apt-get install -y --no-install-recommends \
        xvfb \
        openbox \
        libreoffice-calc \
        xfce4-terminal \
        xterm \
        pcmanfm \
        dunst \
        libnotify-bin \
        pulseaudio \
        pulseaudio-utils \
        at-spi2-core \
        python3-pyatspi \
        xdotool \
        x11vnc \
        novnc \
        websockify \
        gstreamer1.0-tools \
        gstreamer1.0-plugins-base \
        gstreamer1.0-plugins-good \
        gstreamer1.0-plugins-ugly \
        python3-pip \
        python3-venv \
        python3-dev \
        dbus \
        dbus-x11 \
        wget \
        ca-certificates \
        fonts-liberation \
        fonts-noto-cjk \
        x11-utils \
    && rm -rf /var/lib/apt/lists/*

# Real Chromium-based browser (see note above) + `chromium`/`chromium-browser` aliases.
RUN wget -q -O /tmp/google-chrome.deb \
        https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get update \
    && apt-get install -y --no-install-recommends /tmp/google-chrome.deb \
    && rm -f /tmp/google-chrome.deb \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/google-chrome /usr/local/bin/chromium \
    && ln -sf /usr/bin/google-chrome /usr/local/bin/chromium-browser

# --- Python tooling --------------------------------------------------------
RUN python3 -m pip install --no-cache-dir --upgrade pip uv

# --- Project ---------------------------------------------------------------
WORKDIR /app
COPY . /app

# Create the runtime venv and install the project (plus dev extras for pytest).
RUN uv venv /opt/venv \
    && uv pip install --python /opt/venv/bin/python -e ".[dev]"

ENV PATH="/opt/venv/bin:${PATH}" \
    VIRTUAL_ENV="/opt/venv"

# --- Desktop config --------------------------------------------------------
COPY docker/openbox-rc.xml /etc/liveos/openbox-rc.xml
COPY docker/dunstrc /etc/liveos/dunstrc
COPY docker/os_daemon.py /app/docker/os_daemon.py
COPY docker/entrypoint.sh /app/docker/entrypoint.sh
RUN chmod +x /app/docker/entrypoint.sh

EXPOSE 8765 8766 5900 6080 8554

ENTRYPOINT ["/app/docker/entrypoint.sh"]
