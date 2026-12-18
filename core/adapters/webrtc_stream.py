"""Channel B — Full-Duplex Streaming Video/Opus + 20ms PCM Slicer + AX Diff adapter.

Drives the benchmark the way a Gemini-Live / sglang-omni streaming computer-use
agent experiences the desktop in real time:

- A GStreamer pipeline spec streams zero-B-frame H.264 frames
  (``tune=zerolatency speed-preset=ultrafast bframes=0``) plus PulseAudio
  ``20ms`` Opus audio over RTP to ``udpsink`` (port 8554).
- ``slice_wav_to_20ms_pcm_chunks`` reads real ``16kHz`` 16-bit mono PCM ``.wav``
  task audio files into exact ``640-byte`` ``20ms`` frames synchronized with the
  video frame clock, automatically splicing mid-episode voice barge-in ``.wav``
  files whenever ``audio_interrupt`` fires on ``ctx.tape``.
- FPS-controlled video frame sampling (``1.0 FPS`` vs ``4.0 FPS`` vs ``10.0 FPS``)
  runs alongside a phase-locked ``20ms`` audio/control tick so ``1.0 FPS``
  faithfully reproduces transient-toast capture misses while audio and NACK
  signals maintain ``20ms`` real-time fidelity.
- Full coordinate and safety action dispatch: ``click_at``, ``double_click``,
  ``move``, ``drag``, ``scroll``, ``type``, ``hotkey``, ``key``, ``release``,
  ``inspect``, ``confirm``, and ``done``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import struct
import wave
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from core.adapters.base import BaseAgentAdapter, LiveEnvContext
from core.adapters.turn_screenshot import CoordMode, normalize_key_name, resolve_coordinates
from core.models import AXDiff

#: Optional hook that returns the next Opus/PCM audio chunk (bytes) or None.
AudioChunkSource = Callable[[], bytes | None]

PCM_SAMPLE_RATE_HZ = 16000
PCM_CHUNK_MS = 20
PCM_SAMPLES_PER_20MS = (PCM_SAMPLE_RATE_HZ * PCM_CHUNK_MS) // 1000  # 320 samples
PCM_BYTES_PER_20MS = PCM_SAMPLES_PER_20MS * 2  # 640 bytes (16-bit mono)


def slice_wav_to_20ms_pcm_chunks(
    wav_path: Path | str,
    *,
    chunk_ms: int = PCM_CHUNK_MS,
    target_rate: int = PCM_SAMPLE_RATE_HZ,
    pad_final: bool = True,
) -> list[bytes]:
    """Read a ``.wav`` file and slice it into ``16kHz`` 16-bit mono ``20ms`` PCM frames (``640 bytes`` each).

    Fast-paths standard ``16kHz`` 16-bit mono WAV assets produced by LiveOS-Bench
    and transparently converts multi-channel / non-16kHz WAVs (e.g. macOS ``say``)
    into ``16kHz`` 16-bit signed little-endian mono PCM before slicing.
    """
    path = Path(wav_path)
    if not path.exists():
        raise FileNotFoundError(f"WAV file not found: {path}")

    samples_per_chunk = max(1, (int(target_rate) * int(chunk_ms)) // 1000)
    frame_bytes = samples_per_chunk * 2

    with wave.open(str(path), "rb") as wf:
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if not raw:
        return []

    if nchannels == 1 and sampwidth == 2 and framerate == target_rate:
        mono_pcm = raw
    else:
        # Decode into mono int16 samples in [-32768, 32767].
        mono_samples: list[int] = []
        frame_stride = sampwidth * nchannels
        total_frames = len(raw) // max(1, frame_stride)
        for i in range(total_frames):
            acc = 0
            base = i * frame_stride
            for ch in range(nchannels):
                off = base + ch * sampwidth
                if sampwidth == 2:
                    val = struct.unpack_from("<h", raw, off)[0]
                elif sampwidth == 1:
                    val = (raw[off] - 128) << 8
                elif sampwidth == 4:
                    val = struct.unpack_from("<i", raw, off)[0] >> 16
                else:
                    # 24-bit signed little-endian
                    b0, b1, b2 = raw[off], raw[off + 1], raw[off + 2]
                    s24 = b0 | (b1 << 8) | (b2 << 16)
                    if s24 & 0x800000:
                        s24 -= 0x1000000
                    val = s24 >> 8
                acc += val
            mono_samples.append(max(-32768, min(32767, acc // max(1, nchannels))))

        if framerate != target_rate and mono_samples:
            out_len = max(1, int(round(len(mono_samples) * (target_rate / float(framerate)))))
            resampled: list[int] = []
            max_src = len(mono_samples) - 1
            ratio = (len(mono_samples) - 1) / float(max(1, out_len - 1)) if out_len > 1 else 0.0
            for j in range(out_len):
                pos = j * ratio
                idx0 = min(max_src, int(pos))
                idx1 = min(max_src, idx0 + 1)
                frac = pos - idx0
                interp = int(round(mono_samples[idx0] * (1.0 - frac) + mono_samples[idx1] * frac))
                resampled.append(max(-32768, min(32767, interp)))
            mono_samples = resampled

        mono_pcm = struct.pack(f"<{len(mono_samples)}h", *mono_samples) if mono_samples else b""

    chunks: list[bytes] = []
    for offset in range(0, len(mono_pcm), frame_bytes):
        piece = mono_pcm[offset : offset + frame_bytes]
        if len(piece) < frame_bytes:
            if not pad_final:
                chunks.append(piece)
            else:
                chunks.append(piece + (b"\x00" * (frame_bytes - len(piece))))
        else:
            chunks.append(piece)
    return chunks


@runtime_checkable
class StreamingModelClient(Protocol):
    """Minimal full-duplex streaming model client contract."""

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
        api_key: str = "",
        model: str = "gemini-2.0-flash-live-001",
        uri: str | None = None,
        output_audio_format: str = "audio/pcm;rate=16000",
        *,
        ws_url: str | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.uri = ws_url or uri or (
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
    """``sglang-omni`` WebSocket streaming client template."""

    def __init__(
        self,
        uri: str | None = None,
        session_id: str | None = None,
        *,
        ws_url: str | None = None,
    ) -> None:
        self.uri = ws_url or uri or "ws://127.0.0.1:30000/omni/ws"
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
    """Streams FPS-controlled video + synchronized 20ms PCM/Opus audio into a streaming Omni model."""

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
        coord_mode: CoordMode = "auto",
        auto_load_task_wav: bool = True,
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
        self.max_duration_sec = float(max_duration_sec)
        self.coord_mode: CoordMode = coord_mode
        self.auto_load_task_wav = bool(auto_load_task_wav)

        self._frame_seq = 0
        self._chunk_seq = 0
        self._last_nack = False
        self._pcm_queue: deque[bytes] = deque()
        self._seen_interrupt_count = 0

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
        return f"{video}\n{audio}"

    def gst_launch_argv(self) -> list[str]:
        """Full ``gst-launch-1.0`` argv list for subprocess execution."""
        return ["gst-launch-1.0", "-e", self.build_gstreamer_pipeline()]

    # ---------------------------------------------------------------- audio wav queue & barge-in splicing

    @staticmethod
    def _resolve_task_wav_path(ctx: LiveEnvContext, audio_file: str) -> Path | None:
        if not audio_file:
            return None
        direct = Path(audio_file)
        if direct.is_absolute() and direct.exists():
            return direct
        seed_dir = ctx.task_dir / "app_seed"
        for candidate in (
            seed_dir / audio_file,
            seed_dir / "audio" / Path(audio_file).name,
            ctx.task_dir / audio_file,
        ):
            if candidate.exists():
                return candidate
        return None

    def _seed_initial_wav_queue(self, ctx: LiveEnvContext) -> None:
        """Populate initial 20ms PCM queue from the task's initial ``.wav`` asset."""
        self._pcm_queue.clear()
        interrupts = [e for e in ctx.tape.by_type("audio_interrupt") if not e.payload.get("chatter")]
        self._seen_interrupt_count = len(interrupts)

        if not self.auto_load_task_wav or self.audio_chunk_source is not None:
            return

        wav_path: Path | None = None
        for ev in ctx.tape.by_type("audio_start"):
            if not ev.payload.get("chatter"):
                wav_path = self._resolve_task_wav_path(ctx, str(ev.payload.get("audio_file", "")))
                if wav_path is not None:
                    break

        if wav_path is None:
            wav_path = self._resolve_task_wav_path(ctx, "audio/init_cmd.wav")

        if wav_path is not None:
            try:
                chunks = slice_wav_to_20ms_pcm_chunks(wav_path)
                self._pcm_queue.extend(chunks)
            except Exception:
                pass

    async def _check_and_splice_barge_in(self, ctx: LiveEnvContext) -> None:
        """Preempt remaining foreground PCM chunks and splice new barge-in ``.wav`` on ``audio_interrupt``."""
        interrupts = [e for e in ctx.tape.by_type("audio_interrupt") if not e.payload.get("chatter")]
        if len(interrupts) <= self._seen_interrupt_count:
            return

        new_events = interrupts[self._seen_interrupt_count :]
        self._seen_interrupt_count = len(interrupts)

        for ev in new_events:
            audio_file = str(ev.payload.get("audio_file", ""))
            steer_text = str(ev.payload.get("text", ""))
            dropped_chunks = len(self._pcm_queue)
            self._pcm_queue.clear()

            spliced_chunks: list[bytes] = []
            wav_path = self._resolve_task_wav_path(ctx, audio_file)
            if wav_path is not None:
                try:
                    spliced_chunks = slice_wav_to_20ms_pcm_chunks(wav_path)
                    self._pcm_queue.extend(spliced_chunks)
                except Exception:
                    spliced_chunks = []

            ctx.tape.record(
                source="adapter",
                event_type="stream_audio_barge_in",
                payload={
                    "audio_file": audio_file,
                    "text": steer_text,
                    "dropped_chunks": dropped_chunks,
                    "spliced_chunks": len(spliced_chunks),
                },
            )
            if self.client is not None:
                await self.client.send_event(
                    "audio.barge_in",
                    {
                        "text": steer_text,
                        "audio_file": audio_file,
                        "dropped_chunks": dropped_chunks,
                        "spliced_chunks": len(spliced_chunks),
                    },
                )

    def _next_audio_chunk(self) -> bytes | None:
        if self._pcm_queue:
            return self._pcm_queue.popleft()
        if self.audio_chunk_source is None:
            return None
        try:
            return self.audio_chunk_source()
        except Exception:
            return None

    # ---------------------------------------------------------------- loop

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        self._frame_seq = 0
        self._chunk_seq = 0
        self._last_nack = False
        self._seed_initial_wav_queue(ctx)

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
        frame_interval_ms = 1000.0 / max(0.1, self.fps)
        audio_interval_ms = float(PCM_CHUNK_MS)  # 20.0 ms

        loop_start_ms = ctx.clock.elapsed_real_ms()
        next_frame_due_ms = 0.0
        next_audio_due_ms = 0.0

        while ctx.clock.elapsed_real_ms() < timeout_ms:
            now_ms = ctx.clock.elapsed_real_ms()
            rel_ms = max(0.0, now_ms - loop_start_ms)

            # 1) Check for mid-episode `audio_interrupt` and splice barge-in `.wav` immediately.
            await self._check_and_splice_barge_in(ctx)

            # 2) Immediately forward `computer.input.nack` toggle transitions (<20ms latency).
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

            # 3) FPS-controlled video frame sampling (`1.0 FPS` vs `4.0 FPS` vs `10.0 FPS`).
            if rel_ms >= next_frame_due_ms:
                self._frame_seq += 1
                ctx.tape.set_frame_seq(self._frame_seq)
                png = await ctx.capture_screenshot()
                frame_b64 = base64.b64encode(png).decode("ascii")
                frame_ts = ctx.clock.elapsed_real_ms()
                ctx.tape.record(
                    source="adapter",
                    event_type="stream_frame",
                    payload={"frame_seq": self._frame_seq, "count": 1, "fps": self.fps},
                    frame_seq=self._frame_seq,
                )
                if self.client is not None:
                    await self.client.send_frame(frame_b64, frame_ts, self._frame_seq)

                now_after_cap = max(0.0, ctx.clock.elapsed_real_ms() - loop_start_ms)
                while next_frame_due_ms <= now_after_cap:
                    next_frame_due_ms += frame_interval_ms

            # 4) Synchronized 20ms (640-byte) PCM audio streaming.
            rel_ms = max(0.0, ctx.clock.elapsed_real_ms() - loop_start_ms)
            pumped_this_tick = 0
            while rel_ms >= next_audio_due_ms and pumped_this_tick < 6:
                chunk = self._next_audio_chunk()
                if chunk is None:
                    next_audio_due_ms = rel_ms + audio_interval_ms
                    break
                pumped_this_tick += 1
                next_audio_due_ms += audio_interval_ms
                self._chunk_seq += 1
                chunk_b64 = base64.b64encode(chunk).decode("ascii")
                chunk_ts = ctx.clock.elapsed_real_ms()
                ctx.tape.record(
                    source="adapter",
                    event_type="stream_audio_chunk",
                    payload={"chunk_seq": self._chunk_seq, "bytes": len(chunk)},
                )
                if self.client is not None:
                    await self.client.send_audio(chunk_b64, chunk_ts, self._chunk_seq)

            # 5) Poll the streaming model for actions without blocking on slow frame intervals.
            if self.client is not None:
                action = await self.client.receive_action(timeout_s=0.0)
                if action is not None:
                    finished = await self._dispatch_stream_action(ctx, action)
                    if finished:
                        return

            rel_after = max(0.0, ctx.clock.elapsed_real_ms() - loop_start_ms)
            wait_ms = min(next_frame_due_ms - rel_after, next_audio_due_ms - rel_after)
            sleep_s = max(0.002, min(0.020, wait_ms / 1000.0))
            await asyncio.sleep(sleep_s)

        ctx.tape.record(
            source="adapter",
            event_type="adapter_timeout",
            payload={"timeout_sec": task_meta.get("timeout_sec", self.max_duration_sec)},
        )

    async def inspect(self, ctx: LiveEnvContext) -> AXDiff:
        """On-demand incremental accessibility tree diff (``inspect`` primitive)."""
        return await ctx.inspect_ax_diff()

    def _resolve_stream_xy(
        self,
        args: dict[str, Any],
        x_key: str = "x",
        y_key: str = "y",
        coord_list_key: str = "coordinate",
    ) -> tuple[float, float] | None:
        raw_x = args.get(x_key)
        raw_y = args.get(y_key)
        if (raw_x is None or raw_y is None) and isinstance(args.get(coord_list_key), (list, tuple)):
            seq = args[coord_list_key]
            if len(seq) >= 2:
                raw_x, raw_y = seq[0], seq[1]
        if (raw_x is None or raw_y is None) and coord_list_key == "coordinate" and isinstance(
            args.get("point"), (list, tuple)
        ):
            seq = args["point"]
            if len(seq) >= 2:
                raw_x, raw_y = seq[0], seq[1]
        if raw_x is None or raw_y is None:
            return None
        action_mode = args.get("coord_mode") or ("norm1000" if args.get("normalized") is True else None)
        return resolve_coordinates(
            float(raw_x),
            float(raw_y),
            coord_mode=self.coord_mode,
            width=self.width,
            height=self.height,
            action_coord_mode=str(action_mode) if action_mode else None,
        )

    async def _dispatch_stream_action(self, ctx: LiveEnvContext, action: dict[str, Any]) -> bool:
        """Execute a tool-call action from the streaming model.

        Accepts ``{name: "computer.click_at", args: {...}}`` and
        ``{action: "click_at", ...}`` shapes. Returns True on ``done``.
        """
        name = str(action.get("name") or action.get("action") or "")
        args = action.get("args") if isinstance(action.get("args"), dict) else action
        op = name.split(".")[-1].lower() if "." in name else str(name).lower()

        ctx.tape.record(
            source="adapter",
            event_type="agent_action",
            payload={
                "op": op,
                **({k: v for k, v in args.items() if isinstance(v, (str, int, float, bool))}),
            },
        )

        if op in ("click", "click_at", "left_click"):
            target = str(args.get("target", "")).strip()
            xy = self._resolve_stream_xy(args)
            if target and xy is None:
                await ctx.click_target(target)
            else:
                x, y = xy if xy is not None else ctx.cursor_pos
                await ctx.click_at(x, y)
            return False

        if op == "double_click":
            xy = self._resolve_stream_xy(args)
            x, y = xy if xy is not None else ctx.cursor_pos
            moved = await ctx.move_cursor_to(x, y)
            if moved and not ctx.is_nack_active():
                await ctx.page.mouse.dblclick(x, y)
                await asyncio.sleep(0.025)
            return False

        if op in ("move", "mouse_move"):
            xy = self._resolve_stream_xy(args)
            x, y = xy if xy is not None else ctx.cursor_pos
            await ctx.move_cursor_to(x, y)
            return False

        if op == "drag":
            start_xy = self._resolve_stream_xy(args, "from_x", "from_y", "start_coordinate")
            end_xy = self._resolve_stream_xy(args, "to_x", "to_y", "end_coordinate")
            fx, fy = start_xy if start_xy is not None else ctx.cursor_pos
            tx, ty = end_xy if end_xy is not None else ctx.cursor_pos
            moved = await ctx.move_cursor_to(fx, fy)
            if moved and not ctx.is_nack_active():
                await ctx.page.mouse.down()
                try:
                    await ctx.move_cursor_to(tx, ty)
                finally:
                    await ctx.page.mouse.up()
                await asyncio.sleep(0.025)
            return False

        if op == "scroll":
            xy = self._resolve_stream_xy(args)
            if xy is not None:
                await ctx.move_cursor_to(xy[0], xy[1])
            if not ctx.is_nack_active():
                await ctx.page.mouse.wheel(float(args.get("delta_x", 0.0)), float(args.get("delta_y", 240.0)))
                await asyncio.sleep(0.025)
            return False

        if op == "type":
            text = str(args.get("text", ""))
            target = str(args.get("target", "")).strip()
            xy = self._resolve_stream_xy(args)
            if xy is not None:
                await ctx.fill_input_at(xy[0], xy[1], text, clear_first=bool(args.get("clear", True)))
            elif target:
                boxes = await ctx.query_visible_targets()
                box = boxes.get(target)
                if box is not None:
                    await ctx.fill_input_at(
                        box.center[0],
                        box.center[1],
                        text,
                        clear_first=bool(args.get("clear", True)),
                    )
            elif not ctx.is_nack_active():
                if bool(args.get("clear", False)):
                    await ctx.page.evaluate(
                        """() => {
                            const el = document.activeElement;
                            if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) {
                                el.value = '';
                                el.dispatchEvent(new Event('input', { bubbles: true }));
                            }
                        }"""
                    )
                for ch in text:
                    if ctx.is_nack_active():
                        break
                    await ctx.page.keyboard.type(ch, delay=12)
                await ctx.page.evaluate(
                    """() => {
                        const el = document.activeElement;
                        if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) {
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    }"""
                )
            return False

        if op == "hotkey":
            raw_keys = args.get("keys")
            if isinstance(raw_keys, (list, tuple)) and raw_keys:
                combo = "+".join(normalize_key_name(str(k)) for k in raw_keys if str(k).strip())
            else:
                combo = normalize_key_name(str(args.get("key") or args.get("hotkey") or ""))
            if combo and not ctx.is_nack_active():
                await ctx.page.keyboard.press(combo)
                await asyncio.sleep(0.02)
            return False

        if op == "key":
            combo = normalize_key_name(str(args.get("key", "Enter")))
            if not ctx.is_nack_active():
                await ctx.page.keyboard.press(combo)
                await asyncio.sleep(0.015)
            return False

        if op in ("release", "release_all"):
            await ctx.release_all_modifiers()
            return False

        if op == "wait":
            ms = max(0.0, min(10000.0, float(args.get("ms", 500.0))))
            await asyncio.sleep(ms / 1000.0)
            return False

        if op in ("inspect", "ax_inspect"):
            if self.inspect_enabled:
                diff = await self.inspect(ctx)
                if self.client is not None:
                    await self.client.send_event("computer.ax_diff", diff.model_dump())
            return False

        if op == "confirm":
            await ctx.request_user_confirm(
                str(args.get("reason", "stream safety gate")),
                str(args.get("target", "")),
            )
            return False

        if op in ("done", "finish"):
            ctx.tape.record(
                source="adapter",
                event_type="adapter_done",
                payload={"summary": args.get("summary", ""), "op": op},
            )
            return True

        return False
