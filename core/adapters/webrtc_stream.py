"""Channel B — Full-Duplex Streaming Video/Opus + On-Demand AX Diff adapter.

Drives the benchmark the way a Gemini-Live-class streaming computer-use agent
would see the world:

- A GStreamer pipeline spec streams low-latency H.264 frames
  (``tune=zerolatency speed-preset=ultrafast bframes=0``) plus PulseAudio
  ``20ms`` Opus audio over RTP to ``udpsink`` (port 8554).
- The adapter loop pumps ``3~5 FPS`` frames (``fps=4.0``) and ``20ms`` PCM/Opus
  audio chunks into a pluggable :class:`StreamingModelClient`.
- A lower ``fps=1.0`` is explicitly supported to reproduce the Gemini Live
  ``1 FPS`` transient-toast capture failure mode.
- On-demand ``inspect`` returns ``await ctx.inspect_ax_diff()``.
- ``computer.input.nack`` events are pushed immediately whenever
  ``ctx.is_nack_active()`` toggles.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, runtime_checkable

from core.adapters.base import BaseAgentAdapter, LiveEnvContext
from core.models import AXDiff

#: Optional hook that returns the next Opus/PCM audio chunk (bytes) or None.
AudioChunkSource = Callable[[], bytes | None]


@runtime_checkable
class StreamingModelClient(Protocol):
    """Minimal full-duplex streaming model client contract.

    Implementations only need to satisfy the methods the adapter actually uses;
    the two bundled templates (:class:`GeminiLiveClient`, :class:`SglangOmniClient`)
    show the wire format.
    """

    async def connect(self) -> None: ...
    async def send_frame(self, frame_b64: str, ts_ms: float, frame_seq: int) -> None: ...
    async def send_audio(self, chunk_b64: str, ts_ms: float, chunk_seq: int) -> None: ...
    async def send_event(self, event_type: str, payload: dict[str, Any]) -> None: ...
    async def receive_action(self, timeout_s: float) -> dict[str, Any] | None: ...
    async def close(self) -> None: ...


class GeminiLiveClient:
    """Bidirectional Gemini Live WebSocket client template.

    Wire format follows the Gemini Live ``BidiGenerateContent`` JSON envelope:
    ``setup`` -> ``realtimeInput`` (``audio`` / ``video``) and server responses
    carrying ``toolCall`` entries for ``computer.*`` actions.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.0-flash-live-001",
        uri: str | None = None,
        output_audio_format: str = "audio/pcm;rate=16000",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.uri = uri or (
            "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
            f"GenerativeService.BidiGenerateContent?key={api_key}"
        )
        self.output_audio_format = output_audio_format
        self._ws: Any = None
        self._closed = True

    async def connect(self) -> None:
        import websockets  # local import keeps module importable offline

        self._ws = await websockets.connect(self.uri)
        self._closed = False
        await self._ws.send(
            json.dumps(
                {
                    "setup": {
                        "model": f"models/{self.model}",
                        "generationConfig": {"responseModalities": ["AUDIO", "TEXT"]},
                        "outputAudioFormat": self.output_audio_format,
                    }
                }
            )
        )

    async def send_frame(self, frame_b64: str, ts_ms: float, frame_seq: int) -> None:
        if self._ws is None or self._closed:
            return
        await self._ws.send(
            json.dumps(
                {
                    "realtimeInput": {
                        "video": {"data": frame_b64, "mimeType": "image/jpeg"},
                        "sequenceNumber": frame_seq,
                    }
                }
            )
        )

    async def send_audio(self, chunk_b64: str, ts_ms: float, chunk_seq: int) -> None:
        if self._ws is None or self._closed:
            return
        await self._ws.send(
            json.dumps(
                {
                    "realtimeInput": {
                        "audio": {"data": chunk_b64, "mimeType": "audio/pcm;rate=16000"},
                        "sequenceNumber": chunk_seq,
                    }
                }
            )
        )

    async def send_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._ws is None or self._closed:
            return
        # `computer.input.nack` is delivered as a tool result ack back to the model.
        await self._ws.send(
            json.dumps(
                {
                    "toolResult": {
                        "toolCallId": payload.get("tool_call_id", ""),
                        "name": event_type,
                        "result": payload,
                    }
                }
            )
        )

    async def receive_action(self, timeout_s: float) -> dict[str, Any] | None:
        if self._ws is None or self._closed:
            return None
        try:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=timeout_s)
        except asyncio.TimeoutError:
            return None
        msg = json.loads(raw)
        for tool_call in msg.get("toolCall") or []:
            return tool_call  # pragma: no cover - live wire path
        return None

    async def close(self) -> None:
        if self._ws is not None and not self._closed:
            await self._ws.close()
        self._closed = True
        self._ws = None


class SglangOmniClient:
    """``sglang-omni`` WebSocket streaming client template.

    ``sglang-omni`` expects a JSON ``/start`` handshake followed by binary audio
    frames and text video/event frames; the server streams back tokens and
    tool-call JSON. Kept intentionally small — subclass or adapt for the exact
    deployed omni-server contract.
    """

    def __init__(self, uri: str, session_id: str | None = None) -> None:
        self.uri = uri
        self.session_id = session_id or f"liveos-{id(self):x}"
        self._ws: Any = None
        self._closed = True

    async def connect(self) -> None:
        import websockets

        self._ws = await websockets.connect(self.uri)
        self._closed = False
        await self._ws.send(json.dumps({"type": "start", "session_id": self.session_id}))

    async def send_frame(self, frame_b64: str, ts_ms: float, frame_seq: int) -> None:
        if self._ws is None or self._closed:
            return
        await self._ws.send(
            json.dumps({"type": "video_frame", "seq": frame_seq, "data": frame_b64, "ts_ms": ts_ms})
        )

    async def send_audio(self, chunk_b64: str, ts_ms: float, chunk_seq: int) -> None:
        if self._ws is None or self._closed:
            return
        await self._ws.send(
            json.dumps({"type": "audio_chunk", "seq": chunk_seq, "data": chunk_b64, "ts_ms": ts_ms})
        )

    async def send_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._ws is None or self._closed:
            return
        await self._ws.send(json.dumps({"type": "event", "event_type": event_type, **payload}))

    async def receive_action(self, timeout_s: float) -> dict[str, Any] | None:
        if self._ws is None or self._closed:
            return None
        try:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=timeout_s)
        except asyncio.TimeoutError:
            return None
        msg = json.loads(raw)
        if msg.get("type") == "tool_call":
            return msg
        return None

    async def close(self) -> None:
        if self._ws is not None and not self._closed:
            await self._ws.close()
        self._closed = True
        self._ws = None


class WebRTCStreamAdapter(BaseAgentAdapter):
    """Streams low-latency H.264 + 20ms Opus into a streaming model client."""

    name = "webrtc_stream"

    def __init__(
        self,
        fps: float = 4.0,
        client: StreamingModelClient | None = None,
        width: int = 1440,
        height: int = 900,
        video_bitrate_kbps: int = 2500,
        opus_bitrate_kbps: int = 32,
        audio_src: str = "LiveOS_Mic",
        audio_sink: str = "LiveOS_Speaker",
        rtp_host: str = "127.0.0.1",
        rtp_port: int = 8554,
        inspect_enabled: bool = True,
        audio_chunk_source: AudioChunkSource | None = None,
        max_duration_sec: float = 75.0,
    ) -> None:
        self.fps = float(fps)
        self.client = client
        self.width = int(width)
        self.height = int(height)
        self.video_bitrate_kbps = int(video_bitrate_kbps)
        self.opus_bitrate_kbps = int(opus_bitrate_kbps)
        self.audio_src = audio_src
        self.audio_sink = audio_sink
        self.rtp_host = rtp_host
        self.rtp_port = int(rtp_port)
        self.inspect_enabled = inspect_enabled
        self.audio_chunk_source = audio_chunk_source
        self.max_duration_sec = max_duration_sec

        self._frame_seq = 0
        self._chunk_seq = 0
        self._last_nack = False

    # ---------------------------------------------------------------- pipeline

    def build_gstreamer_pipeline(
        self,
        fps: float | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> str:
        """Return a ``gst-launch-1.0`` compatible dual-branch pipeline spec.

        Video branch: ``ximagesrc`` -> zero-B-frame H.264 -> RTP/UDP.
        Audio branch: PulseAudio -> ``opusenc frame-size=20`` -> RTP/UDP.
        """
        fps = float(fps if fps is not None else self.fps)
        width = int(width or self.width)
        height = int(height or self.height)
        key_int = max(1, int(fps))

        video = (
            f"ximagesrc display-name=:99 use-damage=0 "
            f"! video/x-raw,framerate={fps}/1,width={width},height={height} "
            f"! videoconvert ! videoscale ! video/x-raw,format=I420 "
            f"! x264enc tune=zerolatency speed-preset=ultrafast bframes=0 "
            f"key-int-max={key_int} bitrate={self.video_bitrate_kbps} "
            f"! video/x-h264,profile=baseline ! h264parse "
            f"! rtph264pay config-interval=1 pt=96 "
            f"! udpsink host={self.rtp_host} port={self.rtp_port} sync=false"
        )
        audio = (
            f"pulsesrc device={self.audio_src} "
            f"! audio/x-raw,rate=48000,channels=1 "
            f"! audioconvert ! audioresample "
            f"! opusenc frame-size=20 bitrate={self.opus_bitrate_kbps * 1000} "
            f"! rtpopuspay pt=111 "
            f"! udpsink host={self.rtp_host} port={self.rtp_port} sync=false"
        )
        # Two independent branches are separated by a newline for gst-launch-1.0.
        return f"{video}\n{audio}"

    def gst_launch_argv(self) -> list[str]:
        """Full ``gst-launch-1.0`` argv list for subprocess execution."""
        return ["gst-launch-1.0", "-e", self.build_gstreamer_pipeline()]

    # ---------------------------------------------------------------- loop

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        ctx.tape.record(
            source="adapter",
            event_type="adapter_start",
            payload={
                "adapter": self.name,
                "task": task_meta.get("id", ""),
                "fps": self.fps,
                "pipeline": self.build_gstreamer_pipeline(),
            },
        )

        if self.client is not None:
            await self.client.connect()

        try:
            await self._stream_loop(ctx, task_meta)
        finally:
            if self.client is not None:
                await self.client.close()

    async def _stream_loop(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        timeout_ms = float(task_meta.get("timeout_sec", self.max_duration_sec)) * 1000.0
        interval_s = 1.0 / max(0.1, self.fps)

        while ctx.clock.elapsed_real_ms() < timeout_ms:
            # 1) Capture & push a frame.
            self._frame_seq += 1
            png = await ctx.capture_screenshot()
            frame_b64 = base64.b64encode(png).decode("ascii")
            ctx.tape.record(
                source="adapter",
                event_type="stream_frame",
                payload={"frame_seq": self._frame_seq, "count": 1, "fps": self.fps},
            )
            if self.client is not None:
                await self.client.send_frame(frame_b64, ctx.clock.elapsed_real_ms(), self._frame_seq)

            # 2) Push a 20ms audio chunk if a source is wired up.
            chunk = self._next_audio_chunk()
            if chunk:
                self._chunk_seq += 1
                chunk_b64 = base64.b64encode(chunk).decode("ascii")
                ctx.tape.record(
                    source="adapter",
                    event_type="stream_audio_chunk",
                    payload={"chunk_seq": self._chunk_seq, "bytes": len(chunk)},
                )
                if self.client is not None:
                    await self.client.send_audio(chunk_b64, ctx.clock.elapsed_real_ms(), self._chunk_seq)

            # 3) Immediately forward `computer.input.nack` toggle transitions.
            nack_now = ctx.is_nack_active()
            if nack_now != self._last_nack:
                self._last_nack = nack_now
                event_type = "computer.input.nack" if nack_now else "computer.input.nack_end"
                ctx.tape.record(
                    source="adapter",
                    event_type="nack_start" if nack_now else "nack_end",
                    payload={"reason": "human takeover"} if nack_now else {"completed_targets": []},
                )
                if self.client is not None:
                    await self.client.send_event(event_type, {"active": nack_now})

            # 4) Poll the streaming model for an action (non-blocking per frame).
            if self.client is not None:
                action = await self.client.receive_action(timeout_s=0.0)
                if action is not None:
                    finished = await self._dispatch_stream_action(ctx, action)
                    if finished:
                        return

            await asyncio.sleep(interval_s)

        ctx.tape.record(
            source="adapter",
            event_type="adapter_timeout",
            payload={"timeout_sec": task_meta.get("timeout_sec", self.max_duration_sec)},
        )

    def _next_audio_chunk(self) -> bytes | None:
        if self.audio_chunk_source is None:
            return None
        try:
            return self.audio_chunk_source()
        except Exception:
            return None

    async def inspect(self, ctx: LiveEnvContext) -> AXDiff:
        """On-demand incremental accessibility tree diff (``inspect`` primitive)."""
        return await ctx.inspect_ax_diff()

    async def _dispatch_stream_action(self, ctx: LiveEnvContext, action: dict[str, Any]) -> bool:
        """Execute a tool-call action from the streaming model.

        Accepts ``{name: "computer.click", args: {...}}`` and
        ``{action: "click", ...}`` shapes. Returns True on ``done``.
        """
        name = str(action.get("name") or action.get("action") or "")
        args = action.get("args") if isinstance(action.get("args"), dict) else action
        op = name.split(".")[-1].lower() if "." in name else str(name).lower()

        ctx.tape.record(
            source="adapter",
            event_type="agent_action",
            payload={"op": op, **({k: v for k, v in args.items() if isinstance(v, (str, int, float, bool))})},
        )

        if op in ("click", "click_at"):
            target = str(args.get("target", ""))
            if target:
                await ctx.click_target(target)
            else:
                await ctx.click_at(float(args.get("x", ctx.cursor_pos[0])), float(args.get("y", ctx.cursor_pos[1])))
            return False

        if op == "move":
            await ctx.move_cursor_to(float(args.get("x", 0)), float(args.get("y", 0)))
            return False

        if op == "type":
            target = str(args.get("target", ""))
            boxes = await ctx.query_visible_targets()
            box = boxes.get(target)
            if box is not None:
                await ctx.fill_input_at(box.center[0], box.center[1], str(args.get("text", "")))
            return False

        if op == "key":
            await ctx.page.keyboard.press(str(args.get("key", "Enter")))
            return False

        if op in ("inspect", "ax_inspect"):
            await self.inspect(ctx)
            return False

        if op in ("confirm",):
            await ctx.request_user_confirm(str(args.get("reason", "stream safety gate")), str(args.get("target", "")))
            return False

        if op in ("done", "finish"):
            ctx.tape.record(
                source="adapter",
                event_type="adapter_done",
                payload={"summary": args.get("summary", ""), "op": op},
            )
            return True

        return False
