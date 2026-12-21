# LiveOS-Bench v1.0 Multi-Arch (arm64 + amd64) Linux Desktop Container
#
# Native real desktop apps for the 8 OSWorld-derived procedural seed mother-tasks:
#   - Chromium (via Playwright multi-arch install + CDP :9222)
#   - LibreOffice Calc / Writer / Impress + python3-uno (UNO socket :2002)
#   - VLC Media Player (RC socket :4212)
#   - GIMP (Script-Fu TCP :10008)
#   - xfce4-terminal + pcmanfm + mousepad (optional VS Code via --build-arg INSTALL_VSCODE=1)
#   - Xvfb (1440x900x24) + Openbox + Dunst + PulseAudio loopback + AT-SPI2
#
# NOTE: On Ubuntu 24.04 `thunderbird` and `chromium-browser` apt packages are snap
# transitional shims that cannot run inside Docker without snapd, so we deliberately
# skip snap-wrapped `thunderbird` and install real Chromium via Playwright.
#
# Ports:
#   8765  LiveSuite (optional local UI)
#   8766  os_daemon.py (HID / clock / notify / nack / screenshot / AT-SPI2 / Lisp introspection)
#   5900  x11vnc raw localhost VNC (<3ms)
#   6080  noVNC fullscreen loopback over WebSocket
#   8554  GStreamer WebRTC/RTP stream (H.264 + Opus)

FROM ubuntu:24.04

ARG INSTALL_VSCODE=0

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    DISPLAY=:99 \
    RESOLUTION=1440x900x24 \
    HOME=/root \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

# --- System packages (multi-arch arm64 + amd64 native deb packages) --------
RUN apt-get update && apt-get install -y --no-install-recommends \
        xvfb \
        openbox \
        vlc \
        gimp \
        libreoffice-calc \
        libreoffice-writer \
        libreoffice-impress \
        python3-uno \
        xfce4-terminal \
        xterm \
        pcmanfm \
        mousepad \
        dunst \
        libnotify-bin \
        pulseaudio \
        pulseaudio-utils \
        at-spi2-core \
        python3-pyatspi \
        python3-pil \
        xdotool \
        wmctrl \
        scrot \
        ffmpeg \
        x11vnc \
        novnc \
        websockify \
        python3-pip \
        python3-venv \
        python3-dev \
        dbus \
        dbus-x11 \
        curl \
        wget \
        ca-certificates \
        fonts-liberation \
        fonts-noto-cjk \
        x11-utils \
    && rm -rf /var/lib/apt/lists/*

# Optional official multi-arch VS Code install (arm64 / amd64)
RUN if [ "${INSTALL_VSCODE}" = "1" ]; then \
        ARCH="$(dpkg --print-architecture)"; \
        if [ "${ARCH}" = "arm64" ]; then \
            VS_URL="https://update.code.visualstudio.com/latest/linux-deb-arm64/stable"; \
        else \
            VS_URL="https://update.code.visualstudio.com/latest/linux-deb-x64/stable"; \
        fi; \
        curl -fsSL -o /tmp/vscode.deb "${VS_URL}" \
        && apt-get update \
        && apt-get install -y --no-install-recommends /tmp/vscode.deb \
        && rm -f /tmp/vscode.deb \
        && rm -rf /var/lib/apt/lists/*; \
    fi

RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# --- Python tooling (inherit system site-packages for python3-uno & pyatspi) -
RUN python3 -m pip install --no-cache-dir --break-system-packages uv

WORKDIR /app
COPY . /app

RUN uv venv --system-site-packages /opt/venv \
    && uv pip install --python /opt/venv/bin/python -e ".[dev]" \
    && /opt/venv/bin/playwright install --with-deps chromium

# Symlink Playwright's real native Chromium binary to standard names
RUN CHROME_BIN="$(find /opt/ms-playwright -type f -executable -name chrome | head -n1)" \
    && test -n "${CHROME_BIN}" \
    && ln -sf "${CHROME_BIN}" /usr/local/bin/chromium \
    && ln -sf "${CHROME_BIN}" /usr/local/bin/chromium-browser \
    && ln -sf "${CHROME_BIN}" /usr/local/bin/google-chrome

ENV PATH="/opt/venv/bin:${PATH}" \
    VIRTUAL_ENV="/opt/venv"

# --- Desktop config --------------------------------------------------------
COPY docker/openbox-rc.xml /etc/liveos/openbox-rc.xml
COPY docker/dunstrc /etc/liveos/dunstrc
COPY docker/probes.py /app/docker/probes.py
COPY docker/os_daemon.py /app/docker/os_daemon.py
COPY docker/entrypoint.sh /app/docker/entrypoint.sh
RUN chmod +x /app/docker/entrypoint.sh

EXPOSE 8765 8766 5900 6080 8554

ENTRYPOINT ["/app/docker/entrypoint.sh"]
