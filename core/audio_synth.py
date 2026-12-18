"""Audio WAV Synthesizer, Word-Level Alignment Generator & Real-Time Audio Streamer."""

from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import struct
import subprocess
import wave
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from core.clock import DualClockController
from core.event_tape import EventTapeRecorder
from core.models import ClockMode, WordTiming

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_.\-%]+|[\u4e00-\u9fff]|[，。！？、；：,.!?;:]")


def tokenize_with_alignment(
    text: str,
    ms_per_char: int = 85,
    lead_in_ms: int = 60,
) -> list[WordTiming]:
    """Produce deterministic word/character-level alignment keeping IDs like ORD-8821 intact."""
    raw_tokens = TOKEN_PATTERN.findall(text)
    timings: list[WordTiming] = []
    cursor_ms = lead_in_ms

    for tok in raw_tokens:
        if re.fullmatch(r"[，。！？、；：,.!?;:]", tok):
            cursor_ms += 90
            continue
        if re.fullmatch(r"[A-Za-z0-9_.\-%]+", tok):
            dur = max(140, min(420, len(tok) * 45))
        else:
            dur = ms_per_char
        timings.append(WordTiming(word=tok, start_ms=cursor_ms, end_ms=cursor_ms + dur))
        cursor_ms += dur + 15
    return timings


def _write_synthetic_speech_envelope_wav(
    wav_path: Path,
    timings: list[WordTiming],
    sample_rate: int = 16000,
) -> None:
    """Write valid 16kHz 16-bit mono PCM WAV with syllable-aligned harmonic envelopes."""
    total_ms = (timings[-1].end_ms + 120) if timings else 400
    total_samples = int(sample_rate * total_ms / 1000.0)
    pcm = bytearray(total_samples * 2)

    for idx, wt in enumerate(timings):
        start_s = int(sample_rate * wt.start_ms / 1000.0)
        end_s = min(total_samples, int(sample_rate * wt.end_ms / 1000.0))
        f0 = 165.0 + (idx % 5) * 18.0
        span = max(1, end_s - start_s)
        for i in range(start_s, end_s):
            rel = (i - start_s) / span
            env = math.sin(math.pi * rel)
            t = i / sample_rate
            val = env * (
                0.55 * math.sin(2.0 * math.pi * f0 * t)
                + 0.30 * math.sin(2.0 * math.pi * (2.0 * f0) * t)
                + 0.15 * math.sin(2.0 * math.pi * (3.0 * f0) * t)
            )
            sample = max(-32767, min(32767, int(val * 11000)))
            struct.pack_into("<h", pcm, i * 2, sample)

    wav_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(pcm))


def synthesize_wav_and_alignment(
    text: str,
    wav_path: Path,
    alignment_path: Path | None = None,
    use_macos_say: bool = False,
    ms_per_char: int = 85,
) -> list[WordTiming]:
    """Generate `.wav` + word-level `.alignment.json` for a spoken instruction."""
    timings = tokenize_with_alignment(text, ms_per_char=ms_per_char)
    wav_path.parent.mkdir(parents=True, exist_ok=True)

    used_tts = False
    if use_macos_say and shutil.which("say"):
        try:
            subprocess.run(
                [
                    "say",
                    "--file-format=WAVE",
                    "--data-format=LEI16@16000",
                    "-o",
                    str(wav_path),
                    text,
                ],
                check=True,
                capture_output=True,
                timeout=15,
            )
            # Rescale word timings proportionally to actual TTS WAV duration
            with wave.open(str(wav_path), "rb") as wf:
                actual_ms = int(wf.getnframes() * 1000.0 / wf.getframerate())
            if timings and actual_ms > 100:
                synth_end = max(1, timings[-1].end_ms)
                scale = (actual_ms * 0.94) / synth_end
                timings = [
                    WordTiming(
                        word=w.word,
                        start_ms=int(w.start_ms * scale),
                        end_ms=int(w.end_ms * scale),
                    )
                    for w in timings
                ]
            used_tts = True
        except Exception:
            used_tts = False

    if not used_tts:
        _write_synthetic_speech_envelope_wav(wav_path, timings)

    if alignment_path is None:
        alignment_path = wav_path.with_suffix(".alignment.json")
    alignment_path.write_text(
        json.dumps([t.model_dump() for t in timings], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return timings


def load_or_create_alignment(
    text: str,
    wav_path: Path,
    alignment_path: Path | None = None,
) -> list[WordTiming]:
    if alignment_path is None:
        alignment_path = wav_path.with_suffix(".alignment.json")
    if wav_path.exists() and alignment_path.exists():
        raw = json.loads(alignment_path.read_text(encoding="utf-8"))
        return [WordTiming.model_validate(item) for item in raw]
    return synthesize_wav_and_alignment(text=text, wav_path=wav_path, alignment_path=alignment_path)


class AudioStreamController:
    """Streams real-time 20ms-cadence spoken audio & word alignment onto EventTape."""

    def __init__(
        self,
        clock: DualClockController,
        tape: EventTapeRecorder,
        on_word_callback: Callable[[str], Awaitable[Any] | Any] | None = None,
        on_audio_sink: Callable[[Path, str, bool], Awaitable[Any] | Any] | None = None,
    ) -> None:
        self.clock = clock
        self.tape = tape
        self.on_word_callback = on_word_callback
        self.on_audio_sink = on_audio_sink
        self._active_tasks: list[asyncio.Task[Any]] = []
        self._spoken_transcript_parts: list[str] = []
        self._latest_interrupt: dict[str, Any] | None = None

    @property
    def partial_transcript(self) -> str:
        return "".join(self._spoken_transcript_parts)

    @property
    def latest_interrupt(self) -> dict[str, Any] | None:
        return self._latest_interrupt

    async def play_segment(
        self,
        text: str,
        wav_path: Path,
        alignment_path: Path | None = None,
        is_interrupt: bool = False,
        chatter: bool = False,
        aborted_targets: list[str] | None = None,
        speed_factor: float = 1.0,
    ) -> asyncio.Task[None]:
        """Schedule non-blocking real-time audio playback + word-level alignment emission."""
        timings = load_or_create_alignment(text=text, wav_path=wav_path, alignment_path=alignment_path)
        if is_interrupt and not chatter:
            # Cancel non-chatter foreground utterance on barge-in / voice steering
            for t in list(self._active_tasks):
                if not t.done():
                    t.cancel()
            self._latest_interrupt = {
                "text": text,
                "ts_ms": self.clock.elapsed_real_ms(),
                "aborted_targets": list(aborted_targets or []),
            }
            self.tape.record(
                source="audio",
                event_type="audio_interrupt",
                payload={
                    "text": text,
                    "audio_file": str(wav_path.name),
                    "chatter": chatter,
                    "aborted_targets": list(aborted_targets or []),
                },
            )

        task = asyncio.create_task(
            self._stream_words(
                text=text,
                wav_path=wav_path,
                timings=timings,
                chatter=chatter,
                speed_factor=speed_factor,
            )
        )
        self._active_tasks.append(task)
        if self.clock.mode == ClockMode.FREEZE:
            await asyncio.sleep(0)
        return task

    async def _stream_words(
        self,
        text: str,
        wav_path: Path,
        timings: list[WordTiming],
        chatter: bool,
        speed_factor: float,
    ) -> None:
        self.tape.record(
            source="audio",
            event_type="audio_start",
            payload={"text": text, "audio_file": wav_path.name, "chatter": chatter},
        )
        if self.on_audio_sink is not None:
            res = self.on_audio_sink(wav_path, text, chatter)
            if asyncio.iscoroutine(res):
                await res

        # In FREEZE mode, deliver full non-chatter transcript immediately so turn-based
        # baseline gets complete instruction without waiting on real-time playback.
        if self.clock.mode == ClockMode.FREEZE:
            for wt in timings:
                if not chatter:
                    self._spoken_transcript_parts.append(wt.word)
                self.tape.record(
                    source="audio",
                    event_type="audio_word",
                    payload={"word": wt.word, "chatter": chatter},
                )
                if self.on_word_callback is not None:
                    res = self.on_word_callback(wt.word)
                    if asyncio.iscoroutine(res):
                        await res
            self.tape.record(
                source="audio",
                event_type="audio_end",
                payload={"text": text, "chatter": chatter},
            )
            return

        prev_ms = 0.0
        try:
            for wt in timings:
                target_ms = wt.end_ms / max(0.1, speed_factor)
                delta_ms = max(0.0, target_ms - prev_ms)
                prev_ms = target_ms
                if delta_ms > 0:
                    await self.clock.sleep_virtual_ms(delta_ms)
                if not chatter:
                    self._spoken_transcript_parts.append(wt.word)
                self.tape.record(
                    source="audio",
                    event_type="audio_word",
                    payload={"word": wt.word, "start_ms": wt.start_ms, "end_ms": wt.end_ms, "chatter": chatter},
                )
                if self.on_word_callback is not None:
                    res = self.on_word_callback(wt.word)
                    if asyncio.iscoroutine(res):
                        await res
            self.tape.record(
                source="audio",
                event_type="audio_end",
                payload={"text": text, "chatter": chatter},
            )
        except asyncio.CancelledError:
            self.tape.record(
                source="audio",
                event_type="audio_cut_off",
                payload={"text": text, "chatter": chatter},
            )
            raise

    async def shutdown(self) -> None:
        for t in list(self._active_tasks):
            if not t.done():
                t.cancel()
        await asyncio.gather(*self._active_tasks, return_exceptions=True)
