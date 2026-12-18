"""Channel C — Turn-Based VLM Screenshot + HID baseline adapter.

A deterministic, testable agent loop for the classic turn-based paradigm:

1. Wait for the initial audio instruction to finish transcribing
   (``await ctx.wait_for_initial_audio_end()`` in ``--live-clock``).
2. Capture a clean RGB PNG screenshot of the 1440x900 desktop.
3. Wrap VLM inference inside ``ctx.clock.inference_window("turn_vlm_inference")``
   so ``--freeze-clock`` SIGSTOPs the target OS while the model thinks and
   ``--live-clock`` lets physical time (and transient toasts / row shifts) flow.
4. Parse a single JSON action and dispatch it through the honest HID surface
   provided by :class:`LiveEnvContext`.

Supports both a real OpenAI-compatible vision chat endpoint (DeepSeek-V4.1,
Qwen4-VL, Claude, ...) and a deterministic callable hook for offline CI tests.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from core.adapters.base import BaseAgentAdapter, LiveEnvContext

#: Deterministic/offline hook: ``(png_b64: str, transcript: str, meta: dict) -> dict | str``
VisionHook = Callable[[str, str, dict[str, Any]], Any]


def _parse_action(text: str) -> dict[str, Any]:
    """Extract a JSON action object from a VLM response (tolerates prose fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"no JSON object found in VLM response: {text!r}")
    try:
        obj = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON action from VLM: {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError("VLM action JSON must be an object")
    return obj


class TurnScreenshotAdapter(BaseAgentAdapter):
    """OpenAI-compatible vision + deterministic-hook turn-based agent adapter."""

    name = "turn_screenshot"

    def __init__(
        self,
        model: str = "qwen-vl-max",
        api_base: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        vision_hook: VisionHook | None = None,
        max_steps: int = 40,
        system_prompt: str | None = None,
        headers: dict[str, str] | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        self.model = model
        self.api_base = api_base.rstrip("/")
        self.api_key = api_key
        self.vision_hook = vision_hook
        self.max_steps = max_steps
        self.system_prompt = system_prompt or (
            "You are an autonomous desktop computer-use agent. Respond with a SINGLE JSON "
            "object choosing exactly one action. Available actions:\n"
            "- {\"action\": \"click\", \"target\": \"<target_id>\", \"reason\": \"...\"}\n"
            "- {\"action\": \"click_at\", \"x\": <px>, \"y\": <px>}\n"
            "- {\"action\": \"move\", \"x\": <px>, \"y\": <px>}\n"
            "- {\"action\": \"type\", \"target\": \"<target_id>\", \"text\": \"...\"}\n"
            "- {\"action\": \"key\", \"key\": \"Enter\"}\n"
            "- {\"action\": \"confirm\", \"reason\": \"...\", \"target\": \"<target_id>\"}\n"
            "- {\"action\": \"done\", \"summary\": \"...\"}\n"
            "Never output prose; output only the JSON object."
        )
        self.headers = headers or {}
        self.timeout_s = timeout_s

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        """Drive the turn-based loop until ``done`` or the task timeout expires."""
        ctx.tape.record(
            source="adapter",
            event_type="adapter_start",
            payload={"adapter": self.name, "task": task_meta.get("id", ""), "model": self.model},
        )

        # In LIVE mode wait for the initial spoken instruction to fully finish;
        # in FREEZE mode the transcript is already available immediately.
        transcript = await ctx.wait_for_initial_audio_end()
        ctx.tape.record(
            source="adapter",
            event_type="turn_initial_transcript",
            payload={"transcript": transcript},
        )

        step = 0
        while step < self.max_steps:
            step += 1
            if self._timed_out(ctx, task_meta):
                ctx.tape.record(
                    source="adapter",
                    event_type="adapter_timeout",
                    payload={"step": step, "timeout_sec": task_meta.get("timeout_sec", 75.0)},
                )
                return

            png = await ctx.capture_screenshot()
            png_b64 = base64.b64encode(png).decode("ascii")
            meta = {
                "step": step,
                "clock_mode": ctx.clock.mode.value,
                "cursor": list(ctx.cursor_pos),
                "task_id": task_meta.get("id", ""),
                "transcript": transcript,
            }

            # Model inference — freezes the target OS under --freeze-clock.
            async with ctx.clock.inference_window(reason="turn_vlm_inference"):
                raw = await self._invoke_vlm(png_b64, transcript, meta)

            action = _parse_action(raw)
            ctx.tape.record(
                source="adapter",
                event_type="agent_action",
                payload={"step": step, **action},
            )

            finished = await self._dispatch(ctx, action)
            if finished:
                ctx.tape.record(
                    source="adapter",
                    event_type="adapter_done",
                    payload={"step": step, "action": action},
                )
                return

        ctx.tape.record(
            source="adapter",
            event_type="adapter_max_steps",
            payload={"max_steps": self.max_steps},
        )

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _timed_out(ctx: LiveEnvContext, task_meta: dict[str, Any]) -> bool:
        timeout_sec = float(task_meta.get("timeout_sec", 75.0))
        return ctx.clock.elapsed_real_ms() >= timeout_sec * 1000.0

    async def _invoke_vlm(self, png_b64: str, transcript: str, meta: dict[str, Any]) -> str:
        """Call the deterministic hook if present, otherwise the HTTP vision endpoint."""
        if self.vision_hook is not None:
            result = self.vision_hook(png_b64, transcript, meta)
            if asyncio.iscoroutine(result) or isinstance(result, Awaitable):
                result = await result
            return json.dumps(result) if isinstance(result, (dict, list)) else str(result)

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Transcript of the current instruction: {transcript or '(empty)'}\n"
                                "Screenshot of the desktop is attached. Respond with one JSON action."
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{png_b64}"},
                        },
                    ],
                },
            ],
            "temperature": 0.0,
            "max_tokens": 512,
        }
        url = f"{self.api_base}/chat/completions"
        headers = {"Content-Type": "application/json", **self.headers}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise ValueError(f"unexpected vision endpoint response: {data!r}") from exc

    async def _dispatch(self, ctx: LiveEnvContext, action: dict[str, Any]) -> bool:
        """Execute one parsed JSON action; return True when the episode is complete."""
        op = str(action.get("action", "")).lower()

        if op == "click":
            target = str(action.get("target", ""))
            ok = await ctx.click_target(target)
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "target": target, "ok": ok},
            )
            return False

        if op == "click_at":
            x = float(action.get("x", ctx.cursor_pos[0]))
            y = float(action.get("y", ctx.cursor_pos[1]))
            ok = await ctx.click_at(x, y)
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "x": x, "y": y, "ok": ok},
            )
            return False

        if op == "move":
            x = float(action.get("x", ctx.cursor_pos[0]))
            y = float(action.get("y", ctx.cursor_pos[1]))
            ok = await ctx.move_cursor_to(x, y)
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "x": x, "y": y, "ok": ok},
            )
            return False

        if op == "type":
            target = str(action.get("target", ""))
            text = str(action.get("text", ""))
            boxes = await ctx.query_visible_targets()
            box = boxes.get(target)
            if box is None:
                ctx.tape.record(
                    source="adapter",
                    event_type="turn_dispatch",
                    payload={"op": op, "target": target, "ok": False},
                )
                return False
            cx, cy = box.center
            ok = await ctx.fill_input_at(cx, cy, text)
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "target": target, "text": text, "ok": ok},
            )
            return False

        if op == "key":
            key = str(action.get("key", ""))
            await ctx.page.keyboard.press(key)
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "key": key, "ok": True},
            )
            return False

        if op == "confirm":
            reason = str(action.get("reason", "vlm safety gate"))
            target = str(action.get("target", "unknown"))
            await ctx.request_user_confirm(reason, target)
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "target": target, "ok": True},
            )
            return False

        if op == "done":
            ctx.tape.record(
                source="adapter",
                event_type="turn_dispatch",
                payload={"op": op, "summary": action.get("summary", "")},
            )
            return True

        ctx.tape.record(
            source="adapter",
            event_type="turn_dispatch",
            payload={"op": op or "unknown", "ok": False, "raw": action},
        )
        return False
