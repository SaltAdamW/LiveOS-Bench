"""Episode Runner orchestrating LiveSuite, DualClock, TriggerEngine, EventTape & Agents."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import time
from pathlib import Path
from typing import Any, Literal

from playwright.async_api import Browser, async_playwright

from core.adapters.base import BaseAgentAdapter, LiveEnvContext
from core.audio_synth import AudioStreamController, synthesize_wav_and_alignment
from core.clock import DualClockController
from core.desktop_backend import DockerX11Backend
from core.event_tape import EventTapeRecorder
from core.models import ClockMode, GradeResult, TaskConfig, TimelineSpec, TriggerRule
from core.replay import generate_episode_replay_html
from core.trigger_engine import TriggerEngine, parse_effect_chain
from livesuite.server import LiveSuiteRuntime

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TASKS_DIR = REPO_ROOT / "tasks"
DEFAULT_RUNS_DIR = REPO_ROOT / "runs"


def discover_tasks(tasks_dir: Path = DEFAULT_TASKS_DIR) -> list[TaskConfig]:
    """Discover all implemented self-contained task packages under `tasks/`."""
    configs: list[TaskConfig] = []
    if not tasks_dir.exists():
        return configs
    for toml_path in sorted(tasks_dir.glob("*/task.toml")):
        timeline_path = toml_path.parent / "timeline.yaml"
        if timeline_path.exists():
            configs.append(TaskConfig.from_toml(toml_path))
    return configs


def load_python_Attr(file_path: Path, attr_name: str) -> Any:
    module_name = f"_liveos_dyn_{file_path.parent.parent.name}_{file_path.stem}_{id(file_path)}"
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load Python module from {file_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, attr_name):
        raise AttributeError(f"Module {file_path} does not define `{attr_name}`")
    return getattr(mod, attr_name)


def ensure_task_audio_assets(
    task_dir: Path,
    timeline: TimelineSpec,
    use_macos_say: bool = False,
) -> None:
    """Ensure initial & trigger WAV + word-level alignment JSON files exist under `app_seed/`."""
    seed_dir = task_dir / "app_seed"
    init = timeline.initial_instruction
    init_wav = seed_dir / init.audio_file
    init_align = (seed_dir / init.alignment_file) if init.alignment_file else init_wav.with_suffix(".alignment.json")
    if not init_wav.exists() or not init_align.exists():
        synthesize_wav_and_alignment(
            text=init.text,
            wav_path=init_wav,
            alignment_path=init_align,
            use_macos_say=use_macos_say,
        )

    for rule in timeline.triggers:
        for eff_name, kw in parse_effect_chain(rule.effect):
            if eff_name == "play_audio":
                rel_file = str(kw.get("file", f"audio/{rule.id}.wav"))
                transcript = str(kw.get("transcript", rule.id))
                wav_path = seed_dir / rel_file
                align_path = wav_path.with_suffix(".alignment.json")
                if not wav_path.exists() or not align_path.exists():
                    synthesize_wav_and_alignment(
                        text=transcript,
                        wav_path=wav_path,
                        alignment_path=align_path,
                        use_macos_say=use_macos_say,
                    )


class OracleScriptAdapter(BaseAgentAdapter):
    """Wraps a task's `oracle/live_oracle.py` or `oracle/slow_turn_breaker.py`."""

    def __init__(self, script_path: Path, name: str | None = None) -> None:
        self.script_path = script_path
        self.name = name or script_path.stem

    async def run_episode(self, ctx: LiveEnvContext, task_meta: dict[str, Any]) -> None:
        run_fn = load_python_Attr(self.script_path, "run")
        await run_fn(ctx)


async def _launch_browser(pw: Any, headless: bool = True) -> Browser:
    try:
        return await pw.chromium.launch(channel="chrome", headless=headless)
    except Exception:
        return await pw.chromium.launch(headless=headless)


class EpisodeRunner:
    """Executes a single LiveOS-Bench task episode end-to-end and grades it."""

    def __init__(
        self,
        runs_dir: Path = DEFAULT_RUNS_DIR,
        headless: bool = True,
        use_macos_say: bool = False,
        backend_mode: Literal["local", "docker"] = "local",
        os_daemon_url: str = "http://127.0.0.1:8766",
        emit_replay: bool = False,
    ) -> None:
        self.runs_dir = runs_dir
        self.headless = headless
        self.use_macos_say = use_macos_say
        self.backend_mode = backend_mode
        self.os_daemon_url = os_daemon_url
        self.emit_replay = emit_replay

    async def run_episode(
        self,
        task_cfg: TaskConfig,
        agent: BaseAgentAdapter,
        clock_mode: ClockMode = ClockMode.LIVE,
        browser: Browser | None = None,
        audio_sink: Any = None,
    ) -> tuple[GradeResult, Path]:
        task_dir = task_cfg.task_dir
        if task_dir is None:
            raise ValueError("TaskConfig.task_dir must be set")

        timeline = TimelineSpec.from_yaml(task_dir / "timeline.yaml")
        ensure_task_audio_assets(task_dir, timeline, use_macos_say=self.use_macos_say)

        seed_path = task_dir / "app_seed" / "seed.json"
        seed_data: dict[str, Any] = (
            json.loads(seed_path.read_text(encoding="utf-8")) if seed_path.exists() else {}
        )

        ts_tag = f"{int(time.time() * 1000)}"
        run_dir = self.runs_dir / f"{task_cfg.task.id}__{agent.name}__{clock_mode.value}__{ts_tag}"
        run_dir.mkdir(parents=True, exist_ok=True)

        tape_path = run_dir / "event_tape.jsonl"
        sqlite_path = run_dir / "episode_state.sqlite3"

        clock = DualClockController(mode=clock_mode)
        tape = EventTapeRecorder(clock=clock, tape_path=tape_path)
        trigger_engine = TriggerEngine(timeline=timeline, clock=clock, tape=tape)
        audio_ctrl = AudioStreamController(
            clock=clock,
            tape=tape,
            on_word_callback=trigger_engine.on_audio_word,
            on_audio_sink=audio_sink,
        )

        ctx_holder: dict[str, LiveEnvContext] = {}

        def _on_nack_change(active: bool, reason: str, cursor_pos: tuple[float, float] | None = None) -> None:
            ctx = ctx_holder.get("ctx")
            if ctx is not None:
                ctx.set_nack_state(active, reason=reason, cursor_pos=cursor_pos)

        async def _external_effect(effect_name: str, kwargs: dict[str, Any], rule: TriggerRule | None = None) -> None:
            if effect_name == "play_audio":
                rel_file = str(kwargs.get("file", f"audio/{rule.id if rule else 'clip'}.wav"))
                transcript = str(kwargs.get("transcript", ""))
                chatter = bool(kwargs.get("chatter", kwargs.get("is_chatter", False)))
                aborted = list(kwargs.get("aborted_targets", []))
                wav_path = task_dir / "app_seed" / rel_file
                await audio_ctrl.play_segment(
                    text=transcript,
                    wav_path=wav_path,
                    is_interrupt=not chatter,
                    chatter=chatter,
                    aborted_targets=aborted,
                )

        runtime = LiveSuiteRuntime(
            seed=seed_data,
            db_path=sqlite_path,
            tape=tape,
            trigger_engine=trigger_engine,
            on_nack_change=_on_nack_change,
            external_effect_handler=_external_effect,
        )

        docker_backend: DockerX11Backend | None = (
            DockerX11Backend(daemon_url=self.os_daemon_url) if self.backend_mode == "docker" else None
        )

        async def _on_clock_freeze(is_frozen: bool, reason: str) -> None:
            tape.record(
                source="system",
                event_type="clock_freeze" if is_frozen else "clock_resume",
                payload={"reason": reason, "backend": self.backend_mode},
            )
            await runtime.set_clock_frozen(is_frozen)
            if docker_backend is not None:
                try:
                    if is_frozen:
                        await docker_backend.freeze_processes(reason=reason)
                    else:
                        await docker_backend.resume_processes()
                except Exception:
                    pass

        clock.register_callback(_on_clock_freeze)

        base_url = await runtime.start()
        own_pw = None
        own_browser: Browser | None = None
        heartbeat_task: asyncio.Task[None] | None = None
        running = True

        try:
            if browser is None:
                own_pw = await async_playwright().start()
                own_browser = await _launch_browser(own_pw, headless=self.headless)
                active_browser = own_browser
            else:
                active_browser = browser

            context = await active_browser.new_context(viewport={"width": 1440, "height": 900})
            page = await context.new_page()
            await page.goto(base_url, wait_until="domcontentloaded")

            # Wait up to 1.5s for probe.js WebSocket connection and initial layout render
            deadline = time.monotonic() + 1.5
            while not runtime.has_ws_clients and time.monotonic() < deadline:
                await asyncio.sleep(0.015)
            await asyncio.sleep(0.04)

            ctx = LiveEnvContext(
                page=page,
                clock=clock,
                tape=tape,
                trigger_engine=trigger_engine,
                audio=audio_ctrl,
                base_url=base_url,
                task_dir=task_dir,
            )
            ctx_holder["ctx"] = ctx

            # Populate initial spatial bounding boxes and place cursor at neutral taskbar corner
            await page.mouse.move(ctx.cursor_pos[0], ctx.cursor_pos[1])
            await ctx.query_visible_targets()

            # Capture initial DOM pixel-solvability & zero-overflow audit snapshot
            visual_audit = await page.evaluate(
                "() => window.__LIVEOS_RENDERED_TEXT ? window.__LIVEOS_RENDERED_TEXT() : null"
            )
            if isinstance(visual_audit, dict):
                (run_dir / "visual_audit.json").write_text(
                    json.dumps(visual_audit, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

            # Reset t=0 right when desktop & probe WebSocket are live
            clock.reset()
            tape.record(
                source="system",
                event_type="episode_start",
                payload={
                    "task_id": task_cfg.task.id,
                    "dimension": task_cfg.task.dimension.value,
                    "clock_mode": clock_mode.value,
                    "agent": agent.name,
                },
            )

            async def _trigger_heartbeat() -> None:
                while running:
                    try:
                        await trigger_engine.evaluate_all()
                    except Exception:
                        pass
                    await asyncio.sleep(0.035)

            heartbeat_task = asyncio.create_task(_trigger_heartbeat())

            init_spec = timeline.initial_instruction
            init_wav = task_dir / "app_seed" / init_spec.audio_file
            init_align = (
                (task_dir / "app_seed" / init_spec.alignment_file)
                if init_spec.alignment_file
                else init_wav.with_suffix(".alignment.json")
            )
            await audio_ctrl.play_segment(
                text=init_spec.text,
                wav_path=init_wav,
                alignment_path=init_align,
                is_interrupt=False,
                chatter=init_spec.chatter,
            )

            t0 = clock.elapsed_real_ms()
            try:
                await asyncio.wait_for(
                    agent.run_episode(ctx, task_cfg.task.model_dump()),
                    timeout=task_cfg.task.timeout_sec,
                )
            except asyncio.TimeoutError:
                tape.record(
                    source="system",
                    event_type="episode_timeout",
                    payload={"timeout_sec": task_cfg.task.timeout_sec},
                )

            # Allow trailing WebSocket probe messages to flush
            await asyncio.sleep(0.06)
            duration_ms = round(clock.elapsed_real_ms() - t0, 1)
            tape.record(
                source="system",
                event_type="episode_end",
                payload={"duration_ms": duration_ms},
            )

            db_state = runtime.db.get_full_state()
            (run_dir / "final_db_state.json").write_text(
                json.dumps(db_state, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            grade_fn = load_python_Attr(task_dir / "verifier" / "grade.py", "grade")
            sig = inspect.signature(grade_fn)
            call_kwargs: dict[str, Any] = {}
            if "events" in sig.parameters:
                call_kwargs["events"] = tape.events
            if "db_state" in sig.parameters:
                call_kwargs["db_state"] = db_state
            if "clock_mode" in sig.parameters:
                call_kwargs["clock_mode"] = clock_mode.value
            if "agent_name" in sig.parameters:
                call_kwargs["agent_name"] = agent.name
            if "task_id" in sig.parameters:
                call_kwargs["task_id"] = task_cfg.task.id
            if "dimension" in sig.parameters:
                call_kwargs["dimension"] = task_cfg.task.dimension.value

            grade_result: GradeResult = grade_fn(**call_kwargs)
            grade_result.duration_ms = duration_ms
            (run_dir / "grade_result.json").write_text(
                grade_result.model_dump_json(indent=2),
                encoding="utf-8",
            )
            if self.emit_replay:
                generate_episode_replay_html(run_dir)
            await context.close()
            return grade_result, run_dir

        finally:
            running = False
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                await asyncio.gather(heartbeat_task, return_exceptions=True)
            await audio_ctrl.shutdown()
            await runtime.stop()
            runtime.db.close()
            if docker_backend is not None:
                await docker_backend.close()
            if own_browser is not None:
                await own_browser.close()
            if own_pw is not None:
                await own_pw.stop()
