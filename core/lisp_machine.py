"""Agent-Transparent Lisp Machine Introspection & S-Expression Kernel for LiveOS-Bench v1.0.

Separates the environment into two planes:
1. Transparent Surface (facing the Agent):
   Clean 1440x900 pixels, bidirectional audio stream, raw HID actions, and genuine
   200ms-calibrated OS UI physics. Zero debug overlays or internal API leakage.
2. Homoiconic Kernel (facing the RL Trainer & Bench Judge):
   A JSON-serializable `WorldStateGraph` updated by backend-only introspection buses
   (`AT-SPI2`, `UNO`, `VLC RC`, `Script-Fu`, `CDP`, `PTY/inotify`, SQLite), evaluated
   by a deterministic S-expression engine (`SExprEvaluator`) for dense step rewards,
   continuous milestone progress P(t), reactive condition hooks, and <20ms world forks.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, Field

DEFAULT_NAMESPACES: tuple[str, ...] = (
    "clock",
    "cursor",
    "audio",
    "nack",
    "ax",
    "vlc",
    "terminal",
    "vscode",
    "calc",
    "impress",
    "writer",
    "gimp",
    "chrome",
    "mail",
    "portal",
    "fs",
    "agent",
    "ui",
)


def _deep_diff(
    prev: Any,
    curr: Any,
    prefix: str,
    out: dict[str, tuple[Any, Any]],
) -> None:
    if isinstance(prev, dict) and isinstance(curr, dict):
        keys = set(prev.keys()) | set(curr.keys())
        for k in sorted(keys):
            path = f"{prefix}.{k}" if prefix else str(k)
            if k not in prev:
                out[path] = (None, copy.deepcopy(curr[k]))
            elif k not in curr:
                out[path] = (copy.deepcopy(prev[k]), None)
            else:
                _deep_diff(prev[k], curr[k], path, out)
        return
    if prev != curr:
        out[prefix] = (copy.deepcopy(prev), copy.deepcopy(curr))


class WorldStateGraph:
    """Hierarchical JSON-serializable symbolic state graph backing the desktop world."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._state: dict[str, Any] = {ns: {} for ns in DEFAULT_NAMESPACES}
        self._state["clock"] = {"real_ms": 0.0, "virtual_ms": 0.0, "frozen": False}
        self._state["cursor"] = {"x": 80.0, "y": 840.0, "buttons": []}
        self._state["audio"] = {"transcript": "", "words": [], "interrupts": [], "chatter_active": False}
        self._state["nack"] = {"active": False, "count": 0, "reason": ""}
        self._state["agent"] = {
            "action_count": 0,
            "last_action": None,
            "last_speech": "",
            "speeches": [],
            "confirms": [],
            "held_modifiers": [],
            "grounding_attempts": 0,
            "grounding_misses": 0,
            "early_commits": 0,
            "stream_wash_frames": 0,
            "done": False,
        }
        self._state["ui"] = {"open_menus": [], "boxes": {}, "active_window": "desktop"}
        if initial:
            for k, v in initial.items():
                if isinstance(v, dict) and isinstance(self._state.get(k), dict):
                    self._state[k].update(copy.deepcopy(v))
                else:
                    self._state[k] = copy.deepcopy(v)

    @property
    def data(self) -> dict[str, Any]:
        return self._state

    def get_path(self, dotted_path: str, default: Any = None) -> Any:
        if not dotted_path:
            return default
        cur: Any = self._state
        for part in str(dotted_path).split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, list) and part.isdigit():
                idx = int(part)
                if 0 <= idx < len(cur):
                    cur = cur[idx]
                else:
                    return default
            else:
                return default
        return cur

    def set_path(self, dotted_path: str, value: Any) -> None:
        parts = str(dotted_path).split(".")
        cur: dict[str, Any] = self._state
        for part in parts[:-1]:
            nxt = cur.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                cur[part] = nxt
            cur = nxt
        cur[parts[-1]] = value

    def merge_namespace(self, ns: str, mapping: dict[str, Any]) -> None:
        target = self._state.get(ns)
        if not isinstance(target, dict):
            target = {}
            self._state[ns] = target
        for k, v in mapping.items():
            if isinstance(v, dict) and isinstance(target.get(k), dict):
                target[k] = {**target[k], **copy.deepcopy(v)}
            else:
                target[k] = copy.deepcopy(v)

    def snapshot(self) -> dict[str, Any]:
        """Fast deep copy (<1ms for typical desktop graphs) for RL tree branching."""
        return copy.deepcopy(self._state)

    def restore(self, snapshot: dict[str, Any]) -> None:
        """Restore graph state atomically from a snapshot dict."""
        self._state = copy.deepcopy(snapshot)

    def diff(self, prev_snapshot: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
        """Compute dotted-path diffs `{path: (old, new)}` relative to `prev_snapshot`."""
        out: dict[str, tuple[Any, Any]] = {}
        _deep_diff(prev_snapshot, self._state, "", out)
        return out


class SExprEvaluator:
    """Safe, deterministic homoiconic evaluator over JSON-encoded Lisp S-expressions."""

    def __init__(self, extra_ops: dict[str, Callable[..., Any]] | None = None) -> None:
        self._extra_ops = dict(extra_ops or {})

    def eval(self, expr: Any, graph: WorldStateGraph) -> Any:
        if not isinstance(expr, list):
            return expr
        if not expr:
            return []
        op = expr[0]
        if not isinstance(op, str):
            return [self.eval(x, graph) for x in expr]
        args = expr[1:]

        # Lazy / special forms
        if op == "quote":
            return args[0] if args else None
        if op == "and":
            return all(bool(self.eval(a, graph)) for a in args)
        if op == "or":
            return any(bool(self.eval(a, graph)) for a in args)
        if op == "not":
            return not bool(self.eval(args[0], graph)) if args else True
        if op == "if":
            cond = bool(self.eval(args[0], graph))
            if cond:
                return self.eval(args[1], graph) if len(args) > 1 else None
            return self.eval(args[2], graph) if len(args) > 2 else None

        # Special forms expecting a literal data list (e.g. ["all_in", ["a", "b"], ["get", ...]])
        if op in ("all_in", "none_in", "contains_any"):
            first = args[0] if len(args) > 0 else []
            second = args[1] if len(args) > 1 else []
            if op == "contains_any":
                text = self.eval(first, graph)
                substrs = second if (isinstance(second, list) and (not second or second[0] not in ("get", "quote"))) else self.eval(second, graph)
                if text is None or not substrs:
                    return False
                low = str(text).lower()
                return any(str(s).lower() in low for s in substrs)
            req = first if (isinstance(first, list) and (not first or first[0] not in ("get", "quote"))) else self.eval(first, graph)
            actual = self.eval(second, graph) or []
            actual_set = set(actual) if not isinstance(actual, dict) else set(actual.keys())
            if op == "all_in":
                return all(item in actual_set for item in (req or []))
            return all(item not in actual_set for item in (req or []))

        # Evaluate arguments eagerly
        ev = [self.eval(a, graph) for a in args]

        # Path & spatial/temporal primitives
        if op == "get":
            path = str(ev[0])
            default = ev[1] if len(ev) > 1 else None
            return graph.get_path(path, default)
        if op == "elapsed_real_ms":
            return float(graph.get_path("clock.real_ms", 0.0) or 0.0)
        if op == "elapsed_virtual_ms":
            return float(graph.get_path("clock.virtual_ms", 0.0) or 0.0)
        if op == "action_count_gte":
            threshold = int(ev[0]) if ev else 1
            return int(graph.get_path("agent.action_count", 0) or 0) >= threshold
        if op == "menu_open":
            menu_id = str(ev[0])
            open_menus = graph.get_path("ui.open_menus", []) or []
            return menu_id in open_menus
        if op == "cursor_near":
            target_id = str(ev[0])
            radius = float(ev[1]) if len(ev) > 1 else 90.0
            boxes = graph.get_path("ui.boxes", {}) or {}
            box = boxes.get(target_id)
            if not box:
                return False
            cx = float(graph.get_path("cursor.x", 0.0) or 0.0)
            cy = float(graph.get_path("cursor.y", 0.0) or 0.0)
            if isinstance(box, dict):
                left, top, right, bottom = float(box["left"]), float(box["top"]), float(box["right"]), float(box["bottom"])
            else:
                left, top, right, bottom = float(box[0]), float(box[1]), float(box[2]), float(box[3])
            dx = max(left - cx, 0.0, cx - right)
            dy = max(top - cy, 0.0, cy - bottom)
            return math.hypot(dx, dy) <= radius

        # Comparisons & math
        if op == "==":
            return ev[0] == ev[1]
        if op == "!=":
            return ev[0] != ev[1]
        if op == ">":
            return ev[0] is not None and ev[1] is not None and ev[0] > ev[1]
        if op == ">=":
            return ev[0] is not None and ev[1] is not None and ev[0] >= ev[1]
        if op == "<":
            return ev[0] is not None and ev[1] is not None and ev[0] < ev[1]
        if op == "<=":
            return ev[0] is not None and ev[1] is not None and ev[0] <= ev[1]
        if op == "between":
            x, lo, hi = ev[0], ev[1], ev[2]
            if x is None:
                return False
            return lo <= x <= hi
        if op == "approx":
            x, target, tol = ev[0], ev[1], ev[2]
            if x is None:
                return False
            return abs(float(x) - float(target)) <= float(tol)
        if op == "+":
            return sum(float(v) for v in ev)
        if op == "-":
            if len(ev) == 1:
                return -float(ev[0])
            return float(ev[0]) - float(ev[1])
        if op == "*":
            prod = 1.0
            for v in ev:
                prod *= float(v)
            return prod

        # Collections & strings
        if op == "in":
            item, coll = ev[0], ev[1]
            if coll is None:
                return False
            return item in coll
        if op == "contains":
            text, substr = ev[0], ev[1]
            if text is None or substr is None:
                return False
            return str(substr).lower() in str(text).lower()
        if op == "contains_any":
            text, substrs = ev[0], ev[1]
            if text is None or not substrs:
                return False
            low = str(text).lower()
            return any(str(s).lower() in low for s in substrs)
        if op == "all_in":
            req, actual = ev[0] or [], ev[1] or []
            actual_set = set(actual) if not isinstance(actual, dict) else set(actual.keys())
            return all(item in actual_set for item in req)
        if op == "none_in":
            banned, actual = ev[0] or [], ev[1] or []
            actual_set = set(actual) if not isinstance(actual, dict) else set(actual.keys())
            return all(item not in actual_set for item in banned)
        if op == "len":
            coll = ev[0]
            return len(coll) if coll is not None else 0

        if op in self._extra_ops:
            return self._extra_ops[op](graph, *ev)

        raise ValueError(f"Unknown S-expression operator: {op!r}")


class MilestoneSpec(BaseModel):
    """Weighted objective milestone evaluated every kernel tick over WorldStateGraph."""

    id: str
    weight: float = Field(gt=0.0)
    predicate: list[Any]
    latch: bool = True
    unlatch_when: list[Any] | None = None
    description: str = ""


class PenaltySpec(BaseModel):
    """Step penalty / failure attribution predicate evaluated over WorldStateGraph."""

    id: str
    penalty: float = Field(ge=0.0)
    when_sexpr: list[Any]
    failure_code: str
    once: bool = True
    description: str = ""


class ConditionHookSpec(BaseModel):
    """Reactive world-event hook (voice steering, chatter, ambiguity answer, NACK)."""

    id: str
    when_sexpr: list[Any]
    effects: list[dict[str, Any]] = Field(default_factory=list)
    once: bool = True
    cooldown_ms: float = 0.0
    description: str = ""


@dataclass
class KernelTickResult:
    """Output of a single LispMachineKernel evaluation cycle."""

    real_ts_ms: float
    virtual_ts_ms: float
    progress: float
    delta_progress: float
    step_penalty: float
    step_reward: float
    milestone_states: dict[str, bool] = field(default_factory=dict)
    newly_achieved: list[str] = field(default_factory=list)
    fired_hooks: list[ConditionHookSpec] = field(default_factory=list)
    failure_codes: list[str] = field(default_factory=list)


class LispMachineKernel:
    """Homoiconic kernel driving progress P(t), dense RL rewards, and reactive hooks."""

    def __init__(
        self,
        graph: WorldStateGraph | None = None,
        milestones: list[MilestoneSpec] | None = None,
        penalties: list[PenaltySpec] | None = None,
        hooks: list[ConditionHookSpec] | None = None,
        evaluator: SExprEvaluator | None = None,
    ) -> None:
        self.graph = graph or WorldStateGraph()
        self.milestones = list(milestones or [])
        self.penalties = list(penalties or [])
        self.hooks = list(hooks or [])
        self.evaluator = evaluator or SExprEvaluator()

        self._total_weight = sum(m.weight for m in self.milestones) or 1.0
        self._milestone_states: dict[str, bool] = {m.id: False for m in self.milestones}
        self._prev_progress: float = 0.0
        self._penalty_fired_counts: dict[str, int] = {}
        self._hook_fired_counts: dict[str, int] = {}
        self._hook_last_fired_ms: dict[str, float] = {}
        self._failure_codes: list[str] = []

    @property
    def progress(self) -> float:
        return self._prev_progress

    @property
    def milestone_states(self) -> dict[str, bool]:
        return dict(self._milestone_states)

    @property
    def failure_codes(self) -> list[str]:
        return list(self._failure_codes)

    def snapshot(self) -> dict[str, Any]:
        """Snapshot full symbolic kernel state (graph + latches + hook counters)."""
        return {
            "graph": self.graph.snapshot(),
            "milestone_states": dict(self._milestone_states),
            "prev_progress": self._prev_progress,
            "penalty_fired_counts": dict(self._penalty_fired_counts),
            "hook_fired_counts": dict(self._hook_fired_counts),
            "hook_last_fired_ms": dict(self._hook_last_fired_ms),
            "failure_codes": list(self._failure_codes),
        }

    def restore(self, snapshot: dict[str, Any]) -> None:
        """Restore full symbolic kernel state from a snapshot dict."""
        self.graph.restore(snapshot["graph"])
        self._milestone_states = dict(snapshot["milestone_states"])
        self._prev_progress = float(snapshot["prev_progress"])
        self._penalty_fired_counts = dict(snapshot["penalty_fired_counts"])
        self._hook_fired_counts = dict(snapshot["hook_fired_counts"])
        self._hook_last_fired_ms = dict(snapshot["hook_last_fired_ms"])
        self._failure_codes = list(snapshot["failure_codes"])

    def tick(self, allow_hooks: bool = True) -> KernelTickResult:
        """Evaluate hooks, milestones, and penalties against current WorldStateGraph."""
        real_ms = float(self.graph.get_path("clock.real_ms", 0.0) or 0.0)
        virt_ms = float(self.graph.get_path("clock.virtual_ms", 0.0) or 0.0)
        frozen = bool(self.graph.get_path("clock.frozen", False))
        action_count = int(self.graph.get_path("agent.action_count", 0) or 0)

        fired_hooks: list[ConditionHookSpec] = []
        if allow_hooks and not frozen:
            for hook in self.hooks:
                cnt = self._hook_fired_counts.get(hook.id, 0)
                if hook.once and cnt >= 1:
                    continue
                last_ms = self._hook_last_fired_ms.get(hook.id)
                if last_ms is not None and hook.cooldown_ms > 0 and (virt_ms - last_ms) < hook.cooldown_ms:
                    continue
                if bool(self.evaluator.eval(hook.when_sexpr, self.graph)):
                    self._hook_fired_counts[hook.id] = cnt + 1
                    self._hook_last_fired_ms[hook.id] = virt_ms
                    fired_hooks.append(hook)

        newly_achieved: list[str] = []
        if action_count <= 0:
            # Hard Gate-0 invariant: zero non-noop actions strictly yields P(t) = 0.0
            progress = 0.0
            for m in self.milestones:
                self._milestone_states[m.id] = False
        else:
            achieved_weight = 0.0
            for m in self.milestones:
                was_done = self._milestone_states.get(m.id, False)
                if was_done and m.latch:
                    if m.unlatch_when is not None and bool(self.evaluator.eval(m.unlatch_when, self.graph)):
                        is_done = False
                    else:
                        is_done = True
                else:
                    is_done = bool(self.evaluator.eval(m.predicate, self.graph))
                self._milestone_states[m.id] = is_done
                if is_done:
                    achieved_weight += m.weight
                    if not was_done:
                        newly_achieved.append(m.id)
            progress = round(max(0.0, min(1.0, achieved_weight / self._total_weight)), 4)

        step_penalty = 0.0
        new_failures: list[str] = []
        if action_count > 0:
            for pen in self.penalties:
                cnt = self._penalty_fired_counts.get(pen.id, 0)
                if pen.once and cnt >= 1:
                    continue
                if bool(self.evaluator.eval(pen.when_sexpr, self.graph)):
                    self._penalty_fired_counts[pen.id] = cnt + 1
                    step_penalty += pen.penalty
                    if pen.failure_code and pen.failure_code not in self._failure_codes:
                        self._failure_codes.append(pen.failure_code)
                    new_failures.append(pen.failure_code)

        delta_progress = round(progress - self._prev_progress, 4)
        self._prev_progress = progress
        step_reward = round(delta_progress - step_penalty, 4)

        return KernelTickResult(
            real_ts_ms=real_ms,
            virtual_ts_ms=virt_ms,
            progress=progress,
            delta_progress=delta_progress,
            step_penalty=round(step_penalty, 4),
            step_reward=step_reward,
            milestone_states=dict(self._milestone_states),
            newly_achieved=newly_achieved,
            fired_hooks=fired_hooks,
            failure_codes=new_failures,
        )
