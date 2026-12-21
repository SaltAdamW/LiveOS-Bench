"""OS-level control daemon for the LiveOS-Bench Linux desktop container.

Runs *inside* the Ubuntu 24.04 desktop image and exposes a small FastAPI HTTP
surface on port 8766 that lets the harness drive the raw OS without going
through the browser:

- ``GET  /health``              -> liveness + tool availability report
- ``POST /hid/move``            -> absolute mouse move (xdotool)
- ``POST /hid/click``           -> mouse click at ``(x, y)``
- ``POST /hid/key``             -> keyboard key/keysym press
- ``POST /hid/release_all``     -> release stuck modifiers / keys
- ``POST /clock/freeze``        -> SIGSTOP target desktop app PIDs
- ``POST /clock/resume``        -> SIGCONT target desktop app PIDs
- ``POST /notify``              -> native transient OS notification (dunst)
- ``POST /nack/hijack``         -> 2s human physical cursor takeover + focus switch
- ``GET  /ax/tree``             -> AT-SPI2 accessibility tree (AXNode-compatible JSON)

The daemon is deliberately defensive: every tool is optional and endpoints
degrade gracefully (503 with a clear reason) when a tool is missing, so the
same module can be imported on a macOS dev box for CI import checks without a
running X11 session.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import time
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI
from fastapi.responses import Response
from pydantic import BaseModel, Field

try:
    from docker.probes import collect_world_introspection
except ImportError:
    from probes import collect_world_introspection  # type: ignore[no-redef]


@asynccontextmanager
async def _lifespan(application: FastAPI):
    await _discover_managed_pids()
    yield


app = FastAPI(title="LiveOS os_daemon", version="0.1.0", lifespan=_lifespan)
app.state.managed_pids = []
app.state.frozen = False
app.state.frozen_pids = []
app.state.frozen_reason = ""

# --------------------------------------------------------------------------
# Request models
# --------------------------------------------------------------------------


class MoveRequest(BaseModel):
    x: float
    y: float
    sync: bool = True


class ClickRequest(BaseModel):
    x: float
    y: float
    button: int = 1
    repeat: int = 1


class KeyRequest(BaseModel):
    key: str
    modifiers: list[str] = Field(default_factory=list)
    repeat: int = 1


class FreezeRequest(BaseModel):
    pids: list[int] = Field(default_factory=list)
    reason: str = "os_daemon_freeze"


class NotifyRequest(BaseModel):
    summary: str = "LiveOS"
    body: str = ""
    timeout_ms: int = 3000
    urgency: Literal["low", "normal", "critical"] = "normal"


class HijackRequest(BaseModel):
    duration_ms: int = 2000
    target_x: float | None = None
    target_y: float | None = None
    reason: str = "computer.input.nack"


class DragRequest(BaseModel):
    from_x: float
    from_y: float
    to_x: float
    to_y: float
    button: int = 1
    steps: int = 8


class ScrollRequest(BaseModel):
    x: float
    y: float
    delta_y: int = -3  # negative scrolls down (button 5), positive scrolls up (button 4)


class SeedLaunchRequest(BaseModel):
    seed_id: str
    seed: int = 0
    command: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Tool helpers
# --------------------------------------------------------------------------


def _has_tool(name: str) -> bool:
    return shutil.which(name) is not None


def _tool_versions() -> dict[str, str | None]:
    return {
        tool: (shutil.which(tool) or None)
        for tool in (
            "xdotool",
            "wmctrl",
            "scrot",
            "ffmpeg",
            "notify-send",
            "dunstify",
            "x11vnc",
            "Xvfb",
            "openbox",
            "chromium",
            "chromium-browser",
            "google-chrome",
            "soffice",
            "vlc",
            "gimp",
            "xfce4-terminal",
            "mousepad",
            "code",
            "gst-launch-1.0",
            "pactl",
            "pacmd",
        )
    }


async def _run(
    *argv: str,
    timeout: float = 5.0,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run a subprocess and return ``(returncode, stdout, stderr)``.

    ``env`` is *added* onto ``os.environ`` so ``DISPLAY`` and DBus vars set by
    ``entrypoint.sh`` are always inherited.
    """
    merged = dict(os.environ)
    if env:
        merged.update(env)
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=merged,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except FileNotFoundError:
        return 127, "", f"command not found: {argv[0]}"
    except asyncio.TimeoutError:
        return 124, "", f"command timed out after {timeout}s: {' '.join(argv)}"
    return (
        proc.returncode or 0,
        stdout.decode("utf-8", "replace"),
        stderr.decode("utf-8", "replace"),
    )


# --------------------------------------------------------------------------
# HID endpoints (xdotool)
# --------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, Any]:
    """Liveness probe + availability of the OS tools this daemon wraps."""
    xvfb_running = False
    try:
        if os.environ.get("DISPLAY"):
            xvfb_running = os.path.exists("/tmp/.X11-unix/X99") or os.path.exists(
                f"/tmp/.X11-unix/{os.environ['DISPLAY'].split(':')[1][0:2] or 'X99'}"
            )
    except Exception:
        xvfb_running = False
    return {
        "status": "ok",
        "ts_ms": round(time.monotonic() * 1000.0, 3),
        "display": os.environ.get("DISPLAY", ":99"),
        "resolution": os.environ.get("RESOLUTION", "1440x900x24"),
        "xvfb": xvfb_running,
        "tools": _tool_versions(),
        "managed_pids": list(app.state.managed_pids),
        "frozen": app.state.frozen,
    }


@app.post("/hid/move")
async def hid_move(req: MoveRequest) -> dict[str, Any]:
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}
    cmd = ["xdotool", "mousemove"]
    if req.sync:
        cmd.append("--sync")
    cmd += [str(int(req.x)), str(int(req.y))]
    code, out, err = await _run(*cmd)
    return {"ok": code == 0, "op": "move", "x": int(req.x), "y": int(req.y), "stderr": err.strip()}


@app.post("/hid/click")
async def hid_click(req: ClickRequest) -> dict[str, Any]:
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}
    cmd = [
        "xdotool",
        "mousemove",
        "--sync",
        str(int(req.x)),
        str(int(req.y)),
        "click",
        "--repeat",
        str(max(1, req.repeat)),
        str(int(req.button)),
    ]
    code, out, err = await _run(*cmd)
    return {"ok": code == 0, "op": "click", "x": int(req.x), "y": int(req.y), "button": req.button, "stderr": err.strip()}


@app.post("/hid/key")
async def hid_key(req: KeyRequest) -> dict[str, Any]:
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}
    key_sequence = "+".join(req.modifiers + [req.key])
    code, out, err = await _run(
        "xdotool",
        "key",
        "--repeat",
        str(max(1, req.repeat)),
        key_sequence,
    )
    return {"ok": code == 0, "op": "key", "sequence": key_sequence, "stderr": err.strip()}


@app.post("/hid/release_all")
async def hid_release_all() -> dict[str, Any]:
    """Release every common modifier + mouse button (safety primitive).

    Mirrors the Skydive ``release`` primitive fired after
    ``computer.input.nack`` so no stuck modifier survives a human takeover.
    """
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}
    released: list[str] = []
    for key in (
        "shift",
        "control",
        "alt",
        "super",
        "Shift_L",
        "Shift_R",
        "Control_L",
        "Control_R",
        "Alt_L",
        "Alt_R",
        "Super_L",
        "Super_R",
    ):
        code, _, err = await _run("xdotool", "keyup", key)
        if code == 0:
            released.append(key)
    # Also release any stuck pointer button.
    await _run("xdotool", "mouseup", "1")
    await _run("xdotool", "mouseup", "3")
    return {"ok": True, "op": "release_all", "released": released}


@app.post("/hid/drag")
async def hid_drag(req: DragRequest) -> dict[str, Any]:
    """Perform smooth X11 drag from `(from_x, from_y)` to `(to_x, to_y)`."""
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}
    steps = max(2, min(40, int(req.steps)))
    await _run("xdotool", "mousemove", "--sync", str(int(req.from_x)), str(int(req.from_y)))
    await _run("xdotool", "mousedown", str(int(req.button)))
    for i in range(1, steps + 1):
        nx = req.from_x + (req.to_x - req.from_x) * (i / steps)
        ny = req.from_y + (req.to_y - req.from_y) * (i / steps)
        await _run("xdotool", "mousemove", "--sync", str(int(nx)), str(int(ny)))
    await _run("xdotool", "mouseup", str(int(req.button)))
    return {
        "ok": True,
        "op": "drag",
        "from": [int(req.from_x), int(req.from_y)],
        "to": [int(req.to_x), int(req.to_y)],
    }


@app.post("/hid/scroll")
async def hid_scroll(req: ScrollRequest) -> dict[str, Any]:
    """Scroll wheel at `(x, y)` using X11 buttons 4 (up) / 5 (down)."""
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}
    button = "4" if req.delta_y > 0 else "5"
    repeat = max(1, min(30, abs(int(req.delta_y))))
    code, _, err = await _run(
        "xdotool",
        "mousemove",
        "--sync",
        str(int(req.x)),
        str(int(req.y)),
        "click",
        "--repeat",
        str(repeat),
        button,
    )
    return {"ok": code == 0, "op": "scroll", "button": int(button), "repeat": repeat, "stderr": err.strip()}


@app.get("/screen/screenshot")
async def screen_screenshot() -> Response:
    """Capture a clean 1440x900 X11 PNG frame via `scrot` (0 debug overlays)."""
    shot_path = "/tmp/liveos/latest_screen.png"
    os.makedirs("/tmp/liveos", exist_ok=True)
    if _has_tool("scrot"):
        code, _, err = await _run("scrot", "-o", shot_path, timeout=5.0)
        if code == 0 and os.path.exists(shot_path):
            with open(shot_path, "rb") as f:
                return Response(content=f.read(), media_type="image/png")
        return Response(content=err.encode("utf-8"), status_code=503, media_type="text/plain")
    return Response(content=b"scrot not installed", status_code=503, media_type="text/plain")


@app.get("/introspect/state")
async def introspect_state() -> dict[str, Any]:
    """Backend-only Lisp Machine introspection snapshot across VLC/UNO/GIMP/CDP/PTY."""
    data = await collect_world_introspection()
    data["managed_pids"] = list(app.state.managed_pids)
    data["frozen"] = bool(app.state.frozen)
    return data


@app.post("/seed/launch")
async def seed_launch(req: SeedLaunchRequest) -> dict[str, Any]:
    """Register or spawn a native app process for a seed mother-task inside the container."""
    await _discover_managed_pids()
    if not req.command:
        return {"ok": True, "seed_id": req.seed_id, "seed": req.seed, "managed_pids": list(app.state.managed_pids)}
    merged_env = dict(os.environ)
    proc = await asyncio.create_subprocess_exec(
        *req.command,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        env=merged_env,
    )
    if proc.pid > 1 and proc.pid not in app.state.managed_pids:
        app.state.managed_pids.append(proc.pid)
    return {"ok": True, "seed_id": req.seed_id, "seed": req.seed, "spawned_pid": proc.pid}


# --------------------------------------------------------------------------
# Clock freeze / resume (SIGSTOP / SIGCONT on desktop app PIDs)
# --------------------------------------------------------------------------


@app.post("/clock/freeze")
async def clock_freeze(req: FreezeRequest) -> dict[str, Any]:
    pids = req.pids or list(app.state.managed_pids)
    if not pids:
        return {"ok": False, "error": "no managed PIDs registered", "pids": []}
    stopped: list[int] = []
    failed: dict[int, str] = {}
    for pid in pids:
        try:
            os.kill(pid, signal.SIGSTOP)
            stopped.append(pid)
        except (ProcessLookupError, PermissionError) as exc:  # pragma: no cover - OS dependent
            failed[pid] = str(exc)
    if stopped:
        app.state.frozen = True
        app.state.frozen_pids = stopped
        app.state.frozen_reason = req.reason
    return {"ok": bool(stopped), "op": "freeze", "stopped": stopped, "failed": failed, "reason": req.reason}


@app.post("/clock/resume")
async def clock_resume() -> dict[str, Any]:
    pids = list(getattr(app.state, "frozen_pids", [])) or list(app.state.managed_pids)
    resumed: list[int] = []
    failed: dict[int, str] = {}
    for pid in pids:
        try:
            os.kill(pid, signal.SIGCONT)
            resumed.append(pid)
        except (ProcessLookupError, PermissionError) as exc:  # pragma: no cover - OS dependent
            failed[pid] = str(exc)
    app.state.frozen = False
    app.state.frozen_pids = []
    app.state.frozen_reason = ""
    return {"ok": bool(resumed), "op": "resume", "resumed": resumed, "failed": failed}


# --------------------------------------------------------------------------
# Native transient notification (Dunst / libnotify)
# --------------------------------------------------------------------------


@app.post("/notify")
async def notify(req: NotifyRequest) -> dict[str, Any]:
    tool = "dunstify" if _has_tool("dunstify") else ("notify-send" if _has_tool("notify-send") else None)
    if tool is None:
        return {"ok": False, "error": "notify-send/dunstify not installed"}
    cmd = [tool, "-u", req.urgency, "-t", str(req.timeout_ms), req.summary]
    if req.body:
        cmd.append(req.body)
    code, out, err = await _run(*cmd, timeout=5.0)
    return {
        "ok": code == 0,
        "op": "notify",
        "tool": tool,
        "summary": req.summary,
        "timeout_ms": req.timeout_ms,
        "stderr": err.strip(),
    }


# --------------------------------------------------------------------------
# OS-level NACK cursor hijack (2s human physical mouse takeover)
# --------------------------------------------------------------------------


@app.post("/nack/hijack")
async def nack_hijack(req: HijackRequest) -> dict[str, Any]:
    """Simulate a human physically taking over the mouse for ~2 seconds.

    Jitters the cursor away from the agent's target, toggles window focus, and
    then leaves the cursor at a new position. The agent's HID events during
    this window should be rejected (``computer.input.nack``).
    """
    if not _has_tool("xdotool"):
        return {"ok": False, "error": "xdotool not installed"}

    started_ms = round(time.monotonic() * 1000.0, 3)
    duration_s = max(0.2, min(10.0, req.duration_ms / 1000.0))

    # 1) Pick a takeover target away from the agent's cursor (or use caller).
    if req.target_x is not None and req.target_y is not None:
        tx, ty = int(req.target_x), int(req.target_y)
    else:
        tx, ty = int(1440 * 0.5), int(900 * 0.5)

    # 2) Switch window focus away first (mirrors a human alt-tabbing).
    await _run("xdotool", "key", "alt+Tab", timeout=1.0)

    # 3) Human-like cursor jitter toward the takeover point.
    steps = max(4, int(duration_s * 8))
    for i in range(1, steps + 1):
        jitter_x = tx + (0 if i % 2 else 6) - 3
        jitter_y = ty + (0 if i % 2 == 0 else 4) - 2
        await _run("xdotool", "mousemove", "--sync", str(jitter_x), str(jitter_y), timeout=1.0)
        await asyncio.sleep(duration_s / steps)

    # 4) Land exactly on the takeover point and re-focus the active window.
    await _run("xdotool", "mousemove", "--sync", str(tx), str(ty), timeout=1.0)
    code, active_win, _ = await _run("xdotool", "getactivewindow", timeout=1.0)
    if code == 0 and active_win.strip().isdigit():
        await _run("xdotool", "windowactivate", active_win.strip(), timeout=1.0)

    finished_ms = round(time.monotonic() * 1000.0, 3)
    return {
        "ok": True,
        "op": "nack_hijack",
        "reason": req.reason,
        "duration_ms": int(duration_s * 1000),
        "started_ms": started_ms,
        "finished_ms": finished_ms,
        "cursor": [tx, ty],
    }


# --------------------------------------------------------------------------
# AT-SPI2 accessibility tree (AXNode-compatible JSON)
# --------------------------------------------------------------------------


@app.get("/ax/tree")
async def ax_tree(max_depth: int = 12, max_nodes: int = 1500) -> dict[str, Any]:
    """Walk the Linux AT-SPI2 accessibility tree via ``pyatspi``.

    Returns AXNode-compatible JSON:

    .. code-block:: json

        {
          "available": true,
          "ts_ms": 1234.5,
          "nodes": [
            {
              "node_id": "ax/...",
              "role": "frame",
              "name": "...",
              "value": null,
              "bbox": [0, 0, 1440, 900],
              "states": ["ENABLED", "VISIBLE"]
            }
          ],
          "error": null
        }

    When running outside an X11/AT-SPI2 session (e.g. CI import checks on
    macOS) the endpoint still returns 200 with ``available: false``.
    """
    nodes: list[dict[str, Any]] = []
    error: str | None = None
    available = False

    try:
        import pyatspi  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover - import failure path
        return {
            "available": False,
            "ts_ms": round(time.monotonic() * 1000.0, 3),
            "nodes": nodes,
            "error": f"pyatspi not available: {exc}",
        }

    try:
        desktop = pyatspi.Registry.getDesktop(0)
        app_iter = 0
        for app_idx in range(min(desktop.childCount, 64)):
            app = desktop.getChildAtIndex(app_idx)
            app_name = getattr(app, "name", "") or f"app{app_idx}"
            _walk_accessible(
                app,
                depth=0,
                max_depth=max_depth,
                app_name=str(app_name),
                app_iter=app_iter,
                nodes=nodes,
                max_nodes=max_nodes,
            )
            app_iter += 1
            if len(nodes) >= max_nodes:
                break
        available = True
    except Exception as exc:  # noqa: BLE001 - graceful fallback required by spec
        error = f"AT-SPI2 walk failed (graceful fallback): {exc}"

    return {
        "available": available,
        "ts_ms": round(time.monotonic() * 1000.0, 3),
        "nodes": nodes,
        "error": error,
    }


def _walk_accessible(
    acc: Any,
    depth: int,
    max_depth: int,
    app_name: str,
    app_iter: int,
    nodes: list[dict[str, Any]],
    max_nodes: int,
    path: str = "",
) -> None:
    """Depth-first AT-SPI2 walk with a hard node budget and safe attribute reads."""
    if depth > max_depth or len(nodes) >= max_nodes:
        return

    role = ""
    name = ""
    states: list[str] = []
    bbox: tuple[float, float, float, float] | None = None
    value: str | None = None

    try:
        role = acc.getRoleName()
    except Exception:
        role = "unknown"
    try:
        name = str(acc.name or "")
    except Exception:
        name = ""

    try:
        for st in acc.getState().getStates():
            try:
                states.append(str(st))
            except Exception:
                states.append(st.value_name if hasattr(st, "value_name") else repr(st))
    except Exception:
        states = []

    try:
        value_iface = acc.queryValue()
        if value_iface is not None:
            value = str(value_iface.currentValue)
    except Exception:
        value = None

    try:
        comp = acc.queryComponent()
        ext = comp.getExtents(0)  # DESKTOP_COORDS == 0 in pyatspi
        bbox = (float(ext.x), float(ext.y), float(ext.x + ext.width), float(ext.y + ext.height))
    except Exception:
        bbox = None

    node_path = f"{path}/{role}_{len(nodes)}" if path else f"{role}_{len(nodes)}"
    node_id = f"ax/{app_name}/{node_path}"
    nodes.append(
        {
            "node_id": node_id,
            "role": role,
            "name": name,
            "value": value,
            "bbox": list(bbox) if bbox is not None else None,
            "states": states,
        }
    )

    try:
        child_count = acc.childCount
    except Exception:
        child_count = 0
    for i in range(child_count):
        if len(nodes) >= max_nodes:
            return
        try:
            child = acc.getChildAtIndex(i)
        except Exception:
            continue
        _walk_accessible(
            child,
            depth=depth + 1,
            max_depth=max_depth,
            app_name=app_name,
            app_iter=app_iter,
            nodes=nodes,
            max_nodes=max_nodes,
            path=node_path,
        )


# --------------------------------------------------------------------------
# Bootstrapping / managed PID discovery
# --------------------------------------------------------------------------


async def _discover_managed_pids() -> None:
    """Discover desktop app PIDs (never freezing Xvfb, openbox, or os_daemon)."""
    protected = {os.getpid()}
    for proc_name in (
        "chromium",
        "chrome",
        "soffice.bin",
        "vlc",
        "gimp",
        "xfce4-terminal",
        "mousepad",
        "code",
    ):
        code, out, _ = await _run("pgrep", "-f", proc_name, timeout=3.0)
        if code == 0:
            for line in out.strip().splitlines():
                try:
                    pid = int(line.strip())
                except ValueError:
                    continue
                if pid > 1 and pid not in protected and pid not in app.state.managed_pids:
                    app.state.managed_pids.append(pid)


def main() -> None:  # pragma: no cover - runs inside container
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8766, log_level="info")


if __name__ == "__main__":  # pragma: no cover
    main()
