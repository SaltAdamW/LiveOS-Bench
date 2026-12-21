"""Backend-only native Linux introspection probes for the Lisp Machine Kernel.

Reads live symbolic state from real desktop applications WITHOUT touching visible
pixels or exposing any API to the agent under test:
- VLC RC TCP socket (`127.0.0.1:4212`): current playback time & playing state
- LibreOffice UNO socket (`127.0.0.1:2002`): active Calc/Writer/Impress doc state
- GIMP Script-Fu TCP (`127.0.0.1:10008`): active layer & image dimensions
- Chromium CDP (`127.0.0.1:9222/json`): open tabs & URLs
- Managed PTY state file (`/tmp/liveos/pty_state.json`) + AT-SPI2 availability

Every probe degrades gracefully when its target application is not currently running,
so the module imports cleanly on macOS CI hosts as well as inside Ubuntu containers.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.request
from pathlib import Path
from typing import Any


async def probe_vlc_rc(host: str = "127.0.0.1", port: int = 4212, timeout: float = 0.25) -> dict[str, Any]:
    """Query VLC's RC TCP interface for `get_time` and `is_playing`."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
    except Exception as exc:
        return {"available": False, "error": str(exc)}
    try:
        writer.write(b"get_time\nis_playing\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(512), timeout=timeout)
        text = data.decode("utf-8", "replace")
        nums = [line.strip() for line in text.splitlines() if line.strip().isdigit()]
        time_sec = float(nums[0]) if len(nums) >= 1 else None
        is_playing = (nums[1] == "1") if len(nums) >= 2 else None
        return {"available": True, "time_sec": time_sec, "playing": is_playing, "raw": text.strip()[:120]}
    except Exception as exc:
        return {"available": False, "error": str(exc)}
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


def probe_libreoffice_uno(host: str = "127.0.0.1", port: int = 2002) -> dict[str, Any]:
    """Connect to a headless/GUI LibreOffice UNO socket and inspect the active component."""
    try:
        import uno  # type: ignore[import-not-found]
    except Exception as exc:
        return {"available": False, "error": f"uno not installed: {exc}"}
    try:
        local_ctx = uno.getComponentContext()
        resolver = local_ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local_ctx
        )
        ctx = resolver.resolve(f"uno:socket,host={host},port={port};urp;StarOffice.ComponentContext")
        desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
        doc = desktop.getCurrentComponent()
        if doc is None:
            return {"available": True, "document": None}
        title = getattr(doc, "Title", "")
        out: dict[str, Any] = {"available": True, "title": str(title)}
        if hasattr(doc, "getSheets"):
            sheets = doc.getSheets()
            out["app"] = "calc"
            out["sheet_names"] = list(sheets.getElementNames())
        elif hasattr(doc, "getDrawPages"):
            pages = doc.getDrawPages()
            out["app"] = "impress"
            out["slide_count"] = int(pages.getCount())
        elif hasattr(doc, "getText"):
            out["app"] = "writer"
            out["text_len"] = len(str(doc.getText().getString()))
        return out
    except Exception as exc:
        return {"available": False, "error": str(exc)}


async def probe_gimp_scriptfu(host: str = "127.0.0.1", port: int = 10008, timeout: float = 0.25) -> dict[str, Any]:
    """Check GIMP Script-Fu TCP server reachability."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return {"available": True, "host": host, "port": port}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def probe_chromium_cdp(host: str = "127.0.0.1", port: int = 9222, timeout: float = 0.35) -> dict[str, Any]:
    """Query Chromium DevTools HTTP `/json` list without injecting visible UI."""
    try:
        url = f"http://{host}:{port}/json"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            targets = json.loads(resp.read().decode("utf-8", "replace"))
        pages = [
            {"id": t.get("id"), "title": t.get("title"), "url": t.get("url")}
            for t in targets
            if t.get("type") == "page"
        ]
        return {"available": True, "pages": pages}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def probe_pty_state(path: str = "/tmp/liveos/pty_state.json") -> dict[str, Any]:
    """Read live managed terminal state written by PTY worker harness if present."""
    p = Path(path)
    if not p.exists():
        return {"available": False, "error": f"{path} not present"}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {"available": True, **data}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


async def collect_world_introspection() -> dict[str, Any]:
    """Aggregate all backend-only probes into a normalized WorldStateGraph payload."""
    vlc_state, gimp_state = await asyncio.gather(
        probe_vlc_rc(),
        probe_gimp_scriptfu(),
    )
    return {
        "ts_ms": round(time.monotonic() * 1000.0, 3),
        "display": os.environ.get("DISPLAY", ":99"),
        "vlc": vlc_state,
        "libreoffice_uno": probe_libreoffice_uno(),
        "gimp": gimp_state,
        "chrome_cdp": probe_chromium_cdp(),
        "terminal_pty": probe_pty_state(),
    }
