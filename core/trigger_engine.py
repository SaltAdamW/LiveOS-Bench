"""<2ms Declarative State Trigger Engine for LiveOS-Bench.

Evaluates `timeline.yaml` trigger expressions against live probe telemetry
(cursor coordinates, bounding boxes, DOM/DB field changes, clicked targets,
audio word progress, virtual elapsed clock) using a safe whitelisted AST.
"""

from __future__ import annotations

import ast
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from core.clock import DualClockController
from core.event_tape import EventTapeRecorder
from core.models import BoundingBox, TimelineSpec, TriggerRule

EffectHandler = Callable[[str, dict[str, Any], TriggerRule], Awaitable[None] | None]


@dataclass
class TriggerWorldState:
    """Mutable snapshot of live desktop & UI telemetry updated in <1ms."""

    cursor_x: float = 0.0
    cursor_y: float = 0.0
    active_window: str = "desktop"
    boxes: dict[str, BoundingBox] = field(default_factory=dict)
    fields: dict[str, str] = field(default_factory=dict)
    clicked_counts: dict[str, int] = field(default_factory=dict)
    last_clicked_target: str | None = None
    spoken_words: set[str] = field(default_factory=set)
    spoken_text: str = ""
    total_actions: int = 0


def _ast_literal(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        return -node.operand.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_ast_literal(elt) for elt in node.elts]
    if isinstance(node, ast.Dict):
        return {_ast_literal(k): _ast_literal(v) for k, v in zip(node.keys, node.values)}
    raise ValueError(f"Unsupported literal AST node in timeline DSL: {ast.dump(node)}")


def parse_dsl_call(expr: str) -> tuple[str, list[Any], dict[str, Any]]:
    """Safely parse `func_name(pos1, key=val, ...)` into `(name, args, kwargs)`."""
    tree = ast.parse(expr.strip(), mode="eval")
    if not isinstance(tree.body, ast.Call) or not isinstance(tree.body.func, ast.Name):
        raise ValueError(f"Expected simple function call in timeline DSL, got: {expr!r}")
    name = tree.body.func.id
    pos_args = [_ast_literal(a) for a in tree.body.args]
    kw_args = {kw.arg: _ast_literal(kw.value) for kw in tree.body.keywords if kw.arg is not None}
    return name, pos_args, kw_args


def parse_effect_chain(effect_expr: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse one or `;`-separated effect calls into normalized `(effect_name, kwargs)`."""
    results: list[tuple[str, dict[str, Any]]] = []
    positional_defaults: dict[str, list[str]] = {
        "play_audio": ["file", "transcript"],
        "delay_response": ["ms", "target"],
        "inject_top_order_row": ["order_id"],
        "show_transient_toast": ["message", "duration_ms"],
        "human_hijack_nack": ["duration_ms"],
        "push_stream_frames": ["count"],
        "open_modal": ["title", "message"],
        "reorder_orders": ["by", "descending"],
        "delete_order_row": ["order_id"],
        "mutate_order": ["order_id", "qty"],
        "elevate_item_risk": ["item_id", "risk"],
    }
    for part in effect_expr.split(";"):
        part = part.strip()
        if not part:
            continue
        name, pos, kw = parse_dsl_call(part)
        param_names = positional_defaults.get(name, ["value"])
        for idx, val in enumerate(pos):
            key = param_names[idx] if idx < len(param_names) else f"arg_{idx}"
            kw.setdefault(key, val)
        results.append((name, kw))
    return results


class TriggerEngine:
    """Evaluates `timeline.yaml` triggers on every incoming probe/clock/audio tick."""

    def __init__(
        self,
        timeline: TimelineSpec,
        clock: DualClockController,
        tape: EventTapeRecorder,
        effect_handler: EffectHandler | None = None,
    ) -> None:
        self.timeline = timeline
        self.clock = clock
        self.tape = tape
        self.effect_handler = effect_handler
        self.state = TriggerWorldState()
        self._compiled_when: dict[str, ast.Expression] = {
            r.id: ast.parse(r.when.strip(), mode="eval") for r in timeline.triggers
        }
        self._fired_counts: dict[str, int] = {}
        self._last_fired_ms: dict[str, float] = {}
        self._active_triggers: list[str] = []
        # Track transient pulse events (like `element_clicked`) for current evaluation cycle
        self._just_clicked_target: str | None = None

    @property
    def active_triggers(self) -> list[str]:
        return list(self._active_triggers)

    def update_boxes(self, boxes: list[BoundingBox]) -> None:
        self.state.boxes = {b.target_id: b for b in boxes}
        _, virt_ms = self.clock.timestamps()
        self.tape.spatial.update_layout(self.clock.elapsed_real_ms(), boxes)

    async def on_cursor_move(self, x: float, y: float, active_window: str | None = None) -> list[str]:
        self.state.cursor_x = x
        self.state.cursor_y = y
        if active_window:
            self.state.active_window = active_window
        return await self.evaluate_all()

    async def on_field_change(self, target: str, value: Any) -> list[str]:
        self.state.fields[target] = str(value)
        self.state.total_actions += 1
        return await self.evaluate_all()

    async def on_element_click(self, target: str) -> list[str]:
        self.state.last_clicked_target = target
        self.state.clicked_counts[target] = self.state.clicked_counts.get(target, 0) + 1
        self.state.total_actions += 1
        self._just_clicked_target = target
        try:
            return await self.evaluate_all()
        finally:
            self._just_clicked_target = None

    async def on_audio_word(self, word: str) -> list[str]:
        self.state.spoken_words.add(word)
        self.state.spoken_text += word
        return await self.evaluate_all()

    async def on_window_focus(self, window: str) -> list[str]:
        self.state.active_window = window
        return await self.evaluate_all()

    async def evaluate_all(self) -> list[str]:
        """Evaluate all eligible trigger rules and fire matching effects."""
        if self.clock.is_frozen:
            return []
        fired_now: list[str] = []
        now_virt = self.clock.elapsed_virtual_ms()

        for rule in self.timeline.triggers:
            count = self._fired_counts.get(rule.id, 0)
            if rule.once and count >= 1:
                continue
            last_ms = self._last_fired_ms.get(rule.id)
            if last_ms is not None and rule.cooldown_ms > 0 and (now_virt - last_ms) < rule.cooldown_ms:
                continue

            tree = self._compiled_when[rule.id]
            if self._eval_node(tree.body, now_virt):
                self._fired_counts[rule.id] = count + 1
                self._last_fired_ms[rule.id] = now_virt
                if rule.id not in self._active_triggers:
                    self._active_triggers.append(rule.id)
                fired_now.append(rule.id)

                effects = parse_effect_chain(rule.effect)
                self.tape.record(
                    source="trigger",
                    event_type="trigger_fired",
                    payload={
                        "trigger_id": rule.id,
                        "when": rule.when,
                        "effect": rule.effect,
                        "cursor_x": self.state.cursor_x,
                        "cursor_y": self.state.cursor_y,
                    },
                )
                if self.effect_handler is not None:
                    for eff_name, eff_kwargs in effects:
                        res = self.effect_handler(eff_name, eff_kwargs, rule)
                        if inspect.isawaitable(res):
                            await res

        return fired_now

    def _eval_node(self, node: ast.AST, now_virt_ms: float) -> bool:
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(self._eval_node(v, now_virt_ms) for v in node.values)
            if isinstance(node.op, ast.Or):
                return any(self._eval_node(v, now_virt_ms) for v in node.values)
            raise ValueError(f"Unsupported BoolOp: {node.op}")

        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not self._eval_node(node.operand, now_virt_ms)

        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fn = node.func.id
            pos = [_ast_literal(a) for a in node.args]
            kw = {k.arg: _ast_literal(k.value) for k in node.keywords if k.arg is not None}
            return self._eval_predicate(fn, pos, kw, now_virt_ms)

        raise ValueError(f"Unsupported AST expression in trigger `when`: {ast.dump(node)}")

    def _eval_predicate(
        self,
        fn: str,
        pos: list[Any],
        kw: dict[str, Any],
        now_virt_ms: float,
    ) -> bool:
        if fn == "cursor_near":
            target = str(kw.get("target", pos[0] if pos else ""))
            radius_px = float(kw.get("radius_px", pos[1] if len(pos) > 1 else 90.0))
            box = self.state.boxes.get(target)
            if box is None:
                return False
            return box.distance_to_point(self.state.cursor_x, self.state.cursor_y) <= radius_px

        if fn == "field_changed":
            target = str(kw.get("target", pos[0] if pos else ""))
            if target not in self.state.fields:
                return False
            expected = kw.get("val", pos[1] if len(pos) > 1 else "*")
            if expected == "*" or expected is None:
                return True
            return self.state.fields[target] == str(expected)

        if fn == "element_clicked":
            target = str(kw.get("target", pos[0] if pos else ""))
            # For non-once rules (e.g. render lag on every click), fire only on the click pulse
            if self._just_clicked_target is not None:
                return self._just_clicked_target == target
            return self.state.clicked_counts.get(target, 0) > 0

        if fn == "elapsed_ms":
            threshold = float(kw.get("ms", pos[0] if pos else 0.0))
            return now_virt_ms >= threshold

        if fn == "audio_word_reached":
            word = str(kw.get("word", pos[0] if pos else ""))
            return (word in self.state.spoken_words) or (bool(word) and word in self.state.spoken_text)

        if fn == "action_count_gte":
            target = str(kw.get("target", pos[0] if pos else "*"))
            count = int(kw.get("count", pos[1] if len(pos) > 1 else 1))
            if target == "*":
                return self.state.total_actions >= count
            return self.state.clicked_counts.get(target, 0) >= count

        if fn == "window_focused":
            win = str(kw.get("window", pos[0] if pos else ""))
            return self.state.active_window == win

        raise ValueError(f"Unknown trigger predicate: {fn!r}")
