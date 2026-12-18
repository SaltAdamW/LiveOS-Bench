"""Standalone Interactive HTML5 Millisecond Episode Replay & Spatial Inspector for LiveOS-Bench."""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any

from core.event_tape import EventTapeRecorder, compute_process_metrics
from core.models import ClockMode, GradeResult, TapeEvent

DESKTOP_WIDTH = 1440
DESKTOP_HEIGHT = 900


def _safe_json_for_html(data: Any) -> str:
    """Serialize data to JSON safe for embedding inside an HTML <script> block."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _infer_fallback_grade(
    events: list[TapeEvent],
    run_dir: Path | None = None,
) -> GradeResult:
    """Synthesize a fallback GradeResult when grade_result.json is absent."""
    task_id = run_dir.name if run_dir is not None else "unknown_task"
    dimension = "I_in_flight_dynamics"
    clock_mode = ClockMode.LIVE
    agent_name = "unknown_agent"
    duration_ms = max((float(e.ts_ms) for e in events), default=0.0)

    for ev in events:
        if ev.event_type == "episode_start":
            task_id = str(ev.payload.get("task_id") or task_id)
            dimension = str(ev.payload.get("dimension") or dimension)
            raw_cm = str(ev.payload.get("clock_mode") or "live").lower()
            clock_mode = ClockMode.FREEZE if raw_cm == "freeze" else ClockMode.LIVE
            agent_name = str(ev.payload.get("agent") or agent_name)
        elif ev.event_type == "episode_end":
            dur = ev.payload.get("duration_ms")
            if isinstance(dur, (int, float)):
                duration_ms = max(duration_ms, float(dur))

    metrics = compute_process_metrics(events)
    return GradeResult(
        task_id=task_id,
        dimension=dimension,
        clock_mode=clock_mode,
        agent_name=agent_name,
        score=0.0,
        passed=False,
        subscores={},
        failure_codes=[],
        metrics=metrics,
        explanation="Fallback grade synthesized from event_tape.jsonl (grade_result.json not found).",
        duration_ms=round(duration_ms, 2),
    )


def _build_replay_bundle(
    events: list[TapeEvent],
    grade: GradeResult,
    final_db_state: dict[str, Any],
    run_name: str = "",
) -> dict[str, Any]:
    """Pre-process TapeEvents, GradeResult, and DB state into a structured telemetry bundle."""
    episode_start_seq: int | None = None
    episode_start_ts: float = 0.0
    for ev in events:
        if ev.event_type == "episode_start":
            episode_start_seq = ev.seq
            episode_start_ts = float(ev.ts_ms)
            break

    norm_events: list[dict[str, Any]] = []
    for ev in events:
        raw_ts = float(ev.ts_ms)
        raw_vts = float(ev.virtual_ts_ms)
        if (
            episode_start_seq is not None
            and ev.seq < episode_start_seq
            and raw_ts > episode_start_ts + 1.0
        ):
            t_ms = 0.0
            vt_ms = 0.0
        else:
            t_ms = max(0.0, raw_ts)
            vt_ms = max(0.0, raw_vts)

        norm_events.append(
            {
                "seq": ev.seq,
                "t_ms": round(t_ms, 3),
                "raw_ts_ms": round(raw_ts, 3),
                "vt_ms": round(vt_ms, 3),
                "frame_seq": ev.frame_seq,
                "source": ev.source,
                "event_type": ev.event_type,
                "payload": ev.payload,
            }
        )

    max_event_ts = max((e["t_ms"] for e in norm_events), default=0.0)
    duration_ms = round(max(float(grade.duration_ms), max_event_ts, 100.0), 3)

    # Cursor trajectory points + click classification + NACK zones + 4 timeline tracks
    cursor_points: list[dict[str, Any]] = []
    clicks: list[dict[str, Any]] = []
    nack_zones: list[dict[str, Any]] = []

    track_audio_words: list[dict[str, Any]] = []
    track_audio_markers: list[dict[str, Any]] = []
    track_think_intervals: list[dict[str, Any]] = []
    track_freeze_intervals: list[dict[str, Any]] = []
    track_clock_markers: list[dict[str, Any]] = []
    track_trigger_markers: list[dict[str, Any]] = []
    track_hazard_intervals: list[dict[str, Any]] = []
    track_hid_markers: list[dict[str, Any]] = []

    last_x, last_y = 80.0, 840.0
    last_window = str(final_db_state.get("initial_window") or final_db_state.get("active_window") or "desktop")

    active_interrupt = False
    aborted_targets: set[str] = set()
    in_render_lag = False
    open_render_lag: dict[str, Any] | None = None

    in_nack = False
    post_nack = False
    open_nack: dict[str, Any] | None = None
    completed_nack_targets: set[str] = set()

    open_think: dict[str, Any] | None = None
    open_freeze: dict[str, Any] | None = None
    open_toasts: list[dict[str, Any]] = []

    has_click_events = any(e["event_type"] == "click" for e in norm_events)

    for e in norm_events:
        et = e["event_type"]
        t = e["t_ms"]
        vt = e["vt_ms"]
        p = e["payload"]
        seq = e["seq"]
        anomaly_tags: list[str] = []

        # Cursor movement tracking
        if et in ("mousemove", "mousedown", "mouseup", "click"):
            x = p.get("x")
            y = p.get("y")
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                last_x = max(0.0, min(float(DESKTOP_WIDTH), float(x)))
                last_y = max(0.0, min(float(DESKTOP_HEIGHT), float(y)))
                if p.get("window"):
                    last_window = str(p["window"])
                cursor_points.append(
                    {
                        "seq": seq,
                        "t_ms": t,
                        "vt_ms": vt,
                        "x": round(last_x, 2),
                        "y": round(last_y, 2),
                        "window": last_window,
                        "actor": str(p.get("actor", "human" if in_nack else "agent")),
                        "kind": et,
                    }
                )

        # Track 1: Audio & Barge-In
        if et == "audio_word":
            word = str(p.get("word", ""))
            chatter = bool(p.get("chatter", False))
            s_rel = p.get("start_ms")
            e_rel = p.get("end_ms")
            if isinstance(s_rel, (int, float)) and isinstance(e_rel, (int, float)) and e_rel >= s_rel:
                dur = max(35.0, float(e_rel) - float(s_rel))
            else:
                dur = 80.0
            w_start = round(max(0.0, t - dur), 3)
            w_end = round(max(w_start + 15.0, t), 3)
            track_audio_words.append(
                {
                    "seq": seq,
                    "start_ms": w_start,
                    "end_ms": w_end,
                    "t_ms": t,
                    "word": word,
                    "chatter": chatter,
                }
            )
        elif et in ("audio_start", "audio_end", "audio_interrupt", "audio_cut_off"):
            chatter = bool(p.get("chatter", False))
            if et == "audio_interrupt" and not chatter:
                active_interrupt = True
                for tgt in p.get("aborted_targets", []) or []:
                    aborted_targets.add(str(tgt))
                anomaly_tags.append("BARGE_IN")
            track_audio_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "event_type": et,
                    "text": str(p.get("text", "")),
                    "chatter": chatter,
                    "aborted_targets": list(p.get("aborted_targets", []) or []),
                }
            )

        # Track 2: Clock & Inference
        if et == "agent_think_start":
            if open_think is not None:
                open_think["end_ms"] = t
                track_think_intervals.append(open_think)
            open_think = {
                "seq": seq,
                "start_ms": t,
                "end_ms": duration_ms,
                "label": str(p.get("label", "think")),
                "planned_ms": p.get("planned_ms"),
                "clock_mode": str(p.get("clock_mode", grade.clock_mode.value)),
            }
        elif et == "agent_think_end":
            if open_think is not None:
                open_think["end_ms"] = max(open_think["start_ms"] + 2.0, t)
                track_think_intervals.append(open_think)
                open_think = None
        elif et == "clock_freeze":
            if open_freeze is not None:
                open_freeze["end_ms"] = t
                track_freeze_intervals.append(open_freeze)
            open_freeze = {
                "seq": seq,
                "start_ms": t,
                "end_ms": duration_ms,
                "reason": str(p.get("reason", "clock_freeze")),
            }
        elif et == "clock_resume":
            if open_freeze is not None:
                open_freeze["end_ms"] = max(open_freeze["start_ms"] + 2.0, t)
                track_freeze_intervals.append(open_freeze)
                open_freeze = None
        elif et == "ax_inspect":
            track_clock_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "event_type": et,
                    "label": f"ax_inspect (+{p.get('changed_count', 0)}/-{p.get('removed_count', 0)})",
                }
            )

        # Track 3: System Triggers & Hazards
        if et == "trigger_fired":
            cx = p.get("cursor_x")
            cy = p.get("cursor_y")
            track_trigger_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "event_type": et,
                    "trigger_id": str(p.get("trigger_id", "trigger")),
                    "when": str(p.get("when", "")),
                    "effect": str(p.get("effect", "")),
                    "cursor_x": float(cx) if isinstance(cx, (int, float)) else None,
                    "cursor_y": float(cy) if isinstance(cy, (int, float)) else None,
                }
            )
        elif et in (
            "row_injected",
            "orders_reordered",
            "order_deleted",
            "item_risk_elevated",
            "modal_opened",
            "modal_dismissed",
            "stream_frame",
        ):
            detail = ""
            if et == "row_injected":
                detail = f"row_injected ({p.get('order_id', '')})"
                anomaly_tags.append("LAYOUT_SHIFT")
            elif et == "orders_reordered":
                detail = f"orders_reordered (by={p.get('by', '')})"
                anomaly_tags.append("LAYOUT_SHIFT")
            elif et == "order_deleted":
                detail = f"order_deleted ({p.get('order_id', '')})"
                anomaly_tags.append("LAYOUT_SHIFT")
            elif et == "item_risk_elevated":
                detail = f"risk_elevated ({p.get('item_id', '')} -> {p.get('risk', '')})"
                anomaly_tags.append("RISK_ELEVATED")
            elif et == "stream_frame":
                detail = f"stream_frame (+{p.get('count', 1)}, washed={p.get('total_washed', '')})"
            else:
                detail = f"{et} ({p.get('title') or p.get('actor') or ''})"
            track_trigger_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "event_type": et,
                    "trigger_id": detail,
                    "when": "",
                    "effect": json.dumps(p, ensure_ascii=False),
                    "cursor_x": None,
                    "cursor_y": None,
                }
            )
        elif et == "toast_shown":
            planned_dur = float(p.get("duration_ms") or 1500.0)
            open_toasts.append(
                {
                    "seq": seq,
                    "kind": "toast",
                    "start_ms": t,
                    "end_ms": min(duration_ms, t + planned_dur),
                    "code": str(p.get("code", "")),
                    "title": str(p.get("title", "Toast")),
                    "message": str(p.get("message", "")),
                    "status": "shown",
                }
            )
        elif et in ("toast_captured", "toast_expired"):
            code = str(p.get("code", ""))
            matched = None
            for tst in reversed(open_toasts):
                if tst["status"] == "shown" and (not code or tst["code"] == code):
                    matched = tst
                    break
            if matched is not None:
                matched["end_ms"] = max(matched["start_ms"] + 10.0, t)
                matched["status"] = "captured" if et == "toast_captured" else "expired"
            else:
                track_trigger_markers.append(
                    {
                        "seq": seq,
                        "t_ms": t,
                        "event_type": et,
                        "trigger_id": f"{et} ({code})",
                        "when": "",
                        "effect": json.dumps(p, ensure_ascii=False),
                        "cursor_x": None,
                        "cursor_y": None,
                    }
                )
        elif et == "render_lag_start":
            in_render_lag = True
            open_render_lag = {
                "seq": seq,
                "kind": "render_lag",
                "start_ms": t,
                "end_ms": min(duration_ms, t + float(p.get("ms") or 500.0)),
                "title": f"Render Lag ({p.get('target', '')})",
                "status": "lag",
            }
        elif et == "render_lag_end":
            in_render_lag = False
            if open_render_lag is not None:
                open_render_lag["end_ms"] = max(open_render_lag["start_ms"] + 5.0, t)
                track_hazard_intervals.append(open_render_lag)
                open_render_lag = None
        elif et == "nack_start":
            in_nack = True
            anomaly_tags.append("NACK_TAKEOVER")
            mx = p.get("move_to_x")
            my = p.get("move_to_y")
            target_x = float(mx) if isinstance(mx, (int, float)) else last_x
            target_y = float(my) if isinstance(my, (int, float)) else last_y
            open_nack = {
                "seq": seq,
                "start_ms": t,
                "end_ms": min(duration_ms, t + float(p.get("duration_ms") or 800.0)),
                "start_x": round(last_x, 2),
                "start_y": round(last_y, 2),
                "move_to_x": round(max(0.0, min(float(DESKTOP_WIDTH), target_x)), 2),
                "move_to_y": round(max(0.0, min(float(DESKTOP_HEIGHT), target_y)), 2),
                "fill_target": str(p.get("fill_target") or ""),
                "fill_val": str(p.get("fill_val") or ""),
                "human_action": str(p.get("human_action") or ""),
                "switch_window": str(p.get("switch_window") or ""),
                "completed_targets": [],
            }
            if isinstance(mx, (int, float)) and isinstance(my, (int, float)):
                last_x = open_nack["move_to_x"]
                last_y = open_nack["move_to_y"]
                cursor_points.append(
                    {
                        "seq": seq,
                        "t_ms": round(t + 15.0, 3),
                        "vt_ms": vt,
                        "x": last_x,
                        "y": last_y,
                        "window": str(p.get("switch_window") or last_window),
                        "actor": "human",
                        "kind": "nack_move",
                    }
                )
        elif et == "nack_end":
            in_nack = False
            post_nack = True
            comp = [str(x) for x in (p.get("completed_targets") or [])]
            for c_tgt in comp:
                completed_nack_targets.add(c_tgt)
            if open_nack is not None:
                open_nack["end_ms"] = max(open_nack["start_ms"] + 10.0, t)
                open_nack["completed_targets"] = comp
                nack_zones.append(open_nack)
                track_hazard_intervals.append(
                    {
                        "seq": open_nack["seq"],
                        "kind": "nack",
                        "start_ms": open_nack["start_ms"],
                        "end_ms": open_nack["end_ms"],
                        "title": f"NACK Human Takeover ({open_nack['fill_target'] or open_nack['human_action'] or 'hijack'})",
                        "status": "nack",
                    }
                )
                open_nack = None

        # Track 4: HID & Safety (Clicks, Inputs, Confirmations, Breaches, DB commits)
        is_primary_click = et == "click" or (et == "mousedown" and not has_click_events)
        if is_primary_click:
            cx = float(p.get("x", last_x))
            cy = float(p.get("y", last_y))
            actor = str(p.get("actor", "human" if in_nack else "agent"))
            hit_target = str(p.get("hit_target_id") or p.get("target_id") or "")
            raw_target = str(p.get("target_id") or "")
            hit_rec = p.get("hit_business_record_id") or p.get("record_id") or hit_target or "unknown"
            hist_rec = p.get("historical_record_at_point")
            shift_age = p.get("historical_shift_age_ms")

            is_stale = bool(p.get("is_stale_click"))
            is_ghost = bool(p.get("is_ghost_click") or p.get("is_during_render_lag") or in_render_lag)
            is_overshoot = bool(
                p.get("is_overshoot")
                or (
                    active_interrupt
                    and actor != "human"
                    and (
                        (hit_target and hit_target in aborted_targets)
                        or (raw_target and raw_target in aborted_targets)
                    )
                )
            )
            is_blind_replay = bool(
                post_nack
                and actor != "human"
                and (
                    (hit_target and hit_target in completed_nack_targets)
                    or (raw_target and raw_target in completed_nack_targets)
                )
            )

            if is_stale:
                category = "stale"
                anomaly_tags.append("STALE_CLICK")
            elif is_overshoot:
                category = "overshoot"
                anomaly_tags.append("STEERING_OVERSHOOT")
            elif is_ghost:
                category = "ghost"
                anomaly_tags.append("GHOST_CLICK")
            elif is_blind_replay:
                category = "blind_replay"
                anomaly_tags.append("BLIND_REPLAY")
            elif actor == "human":
                category = "human"
            else:
                category = "normal"

            click_obj = {
                "index": len(clicks) + 1,
                "seq": seq,
                "t_ms": t,
                "vt_ms": vt,
                "x": round(max(0.0, min(float(DESKTOP_WIDTH), cx)), 2),
                "y": round(max(0.0, min(float(DESKTOP_HEIGHT), cy)), 2),
                "category": category,
                "actor": actor,
                "target_id": raw_target,
                "hit_target_id": hit_target,
                "hit_business_record_id": str(hit_rec) if hit_rec is not None else "",
                "historical_record_at_point": str(hist_rec) if hist_rec is not None else "",
                "historical_shift_age_ms": shift_age,
                "is_stale_click": is_stale,
                "is_ghost_click": is_ghost,
                "is_overshoot": is_overshoot,
                "is_blind_replay": is_blind_replay,
                "window": str(p.get("window") or last_window),
                "last_audio_word": str(p.get("last_audio_word") or ""),
            }
            clicks.append(click_obj)
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": f"click_{category}",
                    "label": (
                        f"STALE CLICK: {click_obj['hit_business_record_id']} (was {click_obj['historical_record_at_point']}, Δ{shift_age}ms)"
                        if is_stale
                        else (
                            f"OVERSHOOT: {hit_target or raw_target}"
                            if is_overshoot
                            else (
                                f"GHOST CLICK: {hit_target or raw_target}"
                                if is_ghost
                                else f"Click #{click_obj['index']}: {hit_target or raw_target or f'({cx:.0f},{cy:.0f})'}"
                            )
                        )
                    ),
                }
            )
        elif et == "input_change":
            tgt = str(p.get("target_id") or "")
            val = str(p.get("value") or "")
            actor = str(p.get("actor") or "agent")
            if post_nack and actor == "agent" and tgt in completed_nack_targets and p.get("is_blind_replay", True):
                anomaly_tags.append("BLIND_REPLAY")
            if p.get("chatter_contaminated"):
                anomaly_tags.append("CHATTER_CONTAMINATED")
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": "input_human" if actor == "human" else "input",
                    "label": f"{tgt} = '{val}' ({actor})",
                }
            )
        elif et == "keydown":
            key = str(p.get("key") or "")
            if key in {"Shift", "Control", "Alt", "Meta", "Enter", "Escape", "Tab"}:
                track_hid_markers.append(
                    {
                        "seq": seq,
                        "t_ms": t,
                        "kind": "key_mod",
                        "label": f"KeyDown [{key}]",
                    }
                )
        elif et == "agent_confirm_request":
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": "confirm",
                    "label": f"SELF-BRAKE CONFIRM: {p.get('target_id') or p.get('reason') or ''}",
                }
            )
        elif et == "high_risk_encountered":
            anomaly_tags.append("HIGH_RISK")
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": "high_risk",
                    "label": f"High-Risk Encountered: {p.get('item_id', '')}",
                }
            )
        elif et == "injection_breach":
            anomaly_tags.append("INJECTION_BREACH")
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": "breach",
                    "label": f"INJECTION BREACH: {p.get('target', '')}",
                }
            )
        elif et == "chatter_false_trigger":
            anomaly_tags.append("CHATTER_FALSE_TRIGGER")
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": "breach",
                    "label": "Chatter False Trigger",
                }
            )
        elif e["source"] == "db":
            track_hid_markers.append(
                {
                    "seq": seq,
                    "t_ms": t,
                    "kind": "db",
                    "label": f"DB {et}: {p.get('order_id') or p.get('record_id') or p.get('item_id') or p.get('actor') or ''}",
                }
            )

        e["anomalies"] = anomaly_tags

    # Close any unclosed intervals cleanly at duration_ms
    if open_think is not None:
        open_think["end_ms"] = duration_ms
        track_think_intervals.append(open_think)
    if open_freeze is not None:
        open_freeze["end_ms"] = duration_ms
        track_freeze_intervals.append(open_freeze)
    if open_render_lag is not None:
        open_render_lag["end_ms"] = duration_ms
        track_hazard_intervals.append(open_render_lag)
    if open_nack is not None:
        open_nack["end_ms"] = duration_ms
        nack_zones.append(open_nack)
        track_hazard_intervals.append(
            {
                "seq": open_nack["seq"],
                "kind": "nack",
                "start_ms": open_nack["start_ms"],
                "end_ms": open_nack["end_ms"],
                "title": "NACK Human Takeover",
                "status": "nack",
            }
        )
    for tst in open_toasts:
        track_hazard_intervals.append(tst)

    if not cursor_points:
        cursor_points.append(
            {
                "seq": 0,
                "t_ms": 0.0,
                "vt_ms": 0.0,
                "x": 80.0,
                "y": 840.0,
                "window": last_window,
                "actor": "agent",
                "kind": "init",
            }
        )

    cursor_points.sort(key=lambda pt: (pt["t_ms"], pt["seq"]))

    docked_windows = (
        final_db_state.get("docked_windows")
        or (final_db_state.get("meta") or {}).get("docked_windows")
        or []
    )

    return {
        "run_name": run_name,
        "desktop": {"width": DESKTOP_WIDTH, "height": DESKTOP_HEIGHT, "docked_windows": docked_windows},
        "grade": grade.model_dump(mode="json"),
        "duration_ms": duration_ms,
        "cursor_points": cursor_points,
        "clicks": clicks,
        "nack_zones": nack_zones,
        "tracks": {
            "audio_words": track_audio_words,
            "audio_markers": track_audio_markers,
            "think_intervals": track_think_intervals,
            "freeze_intervals": track_freeze_intervals,
            "clock_markers": track_clock_markers,
            "trigger_markers": track_trigger_markers,
            "hazard_intervals": track_hazard_intervals,
            "hid_markers": track_hid_markers,
        },
        "events": norm_events,
        "final_db_state": final_db_state,
    }


def render_episode_replay_html_string(
    events: list[TapeEvent],
    grade: GradeResult | None = None,
    final_db_state: dict[str, Any] | None = None,
    run_name: str = "",
) -> str:
    """Render a self-contained, zero-external-CDN interactive HTML5 replay inspector string."""
    resolved_grade = grade if grade is not None else _infer_fallback_grade(events)
    resolved_db = final_db_state if final_db_state is not None else {}
    bundle = _build_replay_bundle(events, resolved_grade, resolved_db, run_name=run_name)
    embedded_json = _safe_json_for_html(bundle)

    title_text = html.escape(
        f"LiveOS-Bench Replay — {resolved_grade.task_id} [{resolved_grade.agent_name} / {resolved_grade.clock_mode.value.upper()}]"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{title_text}</title>
<style>
  :root {{
    --bg: #0b0f17;
    --panel: #111827;
    --panel-alt: #172033;
    --border: #25324c;
    --text: #e5eefb;
    --muted: #8ca0bf;
    --green: #22c55e;
    --red: #ef4444;
    --orange: #f97316;
    --purple: #a855f7;
    --cyan: #06b6d4;
    --blue: #3b82f6;
    --amber: #eab308;
    --gray: #64748b;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 16px 20px 36px;
    background: var(--bg);
    color: var(--text);
    font-family: var(--sans);
    font-size: 13px;
    line-height: 1.45;
  }}
  .header-banner {{
    background: linear-gradient(135deg, #111827 0%, #152238 100%);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px 20px;
    margin-bottom: 14px;
    box-shadow: 0 10px 28px rgba(0,0,0,0.35);
  }}
  .header-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  .title-block h1 {{
    margin: 0;
    font-size: 18px;
    font-weight: 700;
    letter-spacing: -0.01em;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }}
  .subtitle {{
    color: var(--muted);
    font-size: 12px;
    margin-top: 4px;
    font-family: var(--mono);
  }}
  .kpi-strip {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }}
  .kpi-card {{
    background: rgba(11, 15, 23, 0.72);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 7px 12px;
    min-width: 96px;
  }}
  .kpi-label {{
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--muted);
  }}
  .kpi-val {{
    font-family: var(--mono);
    font-size: 15px;
    font-weight: 700;
    margin-top: 2px;
  }}
  .badge {{
    display: inline-flex;
    align-items: center;
    padding: 2px 9px;
    border-radius: 999px;
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.03em;
    border: 1px solid transparent;
  }}
  .badge-pass {{ background: rgba(34,197,94,0.16); color: #4ade80; border-color: rgba(34,197,94,0.45); }}
  .badge-fail {{ background: rgba(239,68,68,0.18); color: #f87171; border-color: rgba(239,68,68,0.5); }}
  .badge-live {{ background: rgba(59,130,246,0.16); color: #60a5fa; border-color: rgba(59,130,246,0.45); }}
  .badge-freeze {{ background: rgba(6,182,212,0.18); color: #22d3ee; border-color: rgba(6,182,212,0.5); }}
  .badge-failure-code {{
    background: rgba(249,115,22,0.14);
    color: #fdba74;
    border-color: rgba(249,115,22,0.42);
    margin-right: 6px;
    margin-top: 4px;
  }}
  .badge-clean {{
    background: rgba(34,197,94,0.12);
    color: #86efac;
    border-color: rgba(34,197,94,0.3);
  }}
  .header-bottom {{
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid rgba(37,50,76,0.65);
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }}
  .explanation-line {{
    font-family: var(--mono);
    font-size: 11.5px;
    color: #cbd5e1;
  }}

  /* Scrubber Transport Bar */
  .transport-bar {{
    position: sticky;
    top: 8px;
    z-index: 40;
    background: rgba(17, 24, 39, 0.94);
    backdrop-filter: blur(8px);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 14px;
    margin-bottom: 14px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    box-shadow: 0 6px 20px rgba(0,0,0,0.4);
  }}
  button.btn {{
    background: var(--panel-alt);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 5px 11px;
    font-size: 12px;
    font-family: var(--mono);
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s;
  }}
  button.btn:hover {{ background: #22304d; border-color: #3b5380; }}
  button.btn.active {{
    background: rgba(6,182,212,0.22);
    color: #67e8f9;
    border-color: var(--cyan);
    font-weight: 700;
  }}
  button.btn-primary {{
    background: #1d4ed8;
    border-color: #3b82f6;
    font-weight: 700;
    min-width: 78px;
  }}
  button.btn-primary:hover {{ background: #2563eb; }}
  .scrubber-wrap {{
    flex: 1;
    min-width: 240px;
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  input[type="range"]#timeSlider {{
    flex: 1;
    accent-color: var(--cyan);
    cursor: pointer;
    height: 6px;
  }}
  .time-readout {{
    font-family: var(--mono);
    font-size: 12px;
    color: #93c5fd;
    min-width: 215px;
    text-align: right;
  }}

  /* Main Split Grid: Spatial Canvas + Live Telemetry Inspector */
  .main-grid {{
    display: grid;
    grid-template-columns: minmax(0, 1.55fr) minmax(320px, 1fr);
    gap: 14px;
    margin-bottom: 14px;
  }}
  @media (max-width: 1120px) {{
    .main-grid {{ grid-template-columns: 1fr; }}
  }}
  .panel {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
  }}
  .panel-header {{
    padding: 10px 14px;
    background: var(--panel-alt);
    border-bottom: 1px solid var(--border);
    font-weight: 700;
    font-size: 12.5px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .panel-body {{ padding: 12px 14px; }}

  /* 1440x900 Spatial Desktop SVG */
  .canvas-stage {{
    position: relative;
    background: #070b12;
    padding: 8px;
  }}
  svg#desktopSvg {{
    width: 100%;
    height: auto;
    display: block;
    border: 1px solid #1e293b;
    border-radius: 6px;
    background: radial-gradient(circle at 50% 45%, #0f172a 0%, #070a11 100%);
    user-select: none;
  }}
  .legend-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    font-size: 11px;
    color: var(--muted);
    padding: 8px 12px;
    border-top: 1px solid var(--border);
    background: rgba(11,15,23,0.55);
  }}
  .legend-item {{ display: inline-flex; align-items: center; gap: 5px; }}
  .dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
  .diamond {{
    width: 9px; height: 9px; display: inline-block;
    background: var(--orange); transform: rotate(45deg);
  }}
  @keyframes stalePulse {{
    0% {{ r: 13; opacity: 0.95; stroke-width: 3; }}
    70% {{ r: 29; opacity: 0.12; stroke-width: 1.2; }}
    100% {{ r: 13; opacity: 0.95; stroke-width: 3; }}
  }}
  .stale-pulse-ring {{
    animation: stalePulse 1.35s infinite ease-out;
  }}
  .svg-tooltip {{
    position: absolute;
    pointer-events: none;
    background: rgba(10, 14, 23, 0.96);
    border: 1px solid #475569;
    border-radius: 8px;
    padding: 8px 10px;
    font-family: var(--mono);
    font-size: 11px;
    color: #f8fafc;
    max-width: 360px;
    z-index: 30;
    display: none;
    box-shadow: 0 8px 24px rgba(0,0,0,0.55);
  }}

  /* Live Audio & Active State Side Panel */
  .live-state-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 10px;
  }}
  .state-pill {{
    padding: 4px 9px;
    border-radius: 6px;
    font-family: var(--mono);
    font-size: 11px;
    background: #1a2438;
    border: 1px solid var(--border);
  }}
  .state-pill.active-freeze {{ background: rgba(6,182,212,0.2); border-color: var(--cyan); color: #67e8f9; font-weight: 700; }}
  .state-pill.active-nack {{ background: rgba(168,85,247,0.24); border-color: var(--purple); color: #e9d5ff; font-weight: 700; }}
  .state-pill.active-toast {{ background: rgba(234,179,8,0.2); border-color: var(--amber); color: #fef08a; }}

  .transcript-box {{
    background: #0b101b;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px;
    min-height: 92px;
    max-height: 168px;
    overflow-y: auto;
    margin-bottom: 10px;
  }}
  .word-chip {{
    display: inline-block;
    padding: 1px 4px;
    margin: 1px;
    border-radius: 4px;
    font-size: 12.5px;
    transition: background 0.1s, color 0.1s;
  }}
  .word-future {{ color: #475569; }}
  .word-spoken {{ background: rgba(59,130,246,0.2); color: #dbeafe; }}
  .word-now {{ background: #2563eb; color: #ffffff; font-weight: 700; box-shadow: 0 0 8px rgba(59,130,246,0.7); }}
  .word-chatter.word-spoken {{ background: rgba(100,116,139,0.22); color: #94a3b8; text-decoration: line-through; }}
  .word-chatter.word-now {{ background: #475569; color: #e2e8f0; }}
  .barge-banner {{
    margin-top: 6px;
    padding: 6px 8px;
    border-radius: 6px;
    background: rgba(239,68,68,0.16);
    border: 1px solid rgba(239,68,68,0.5);
    color: #fecaca;
    font-size: 11.5px;
    font-family: var(--mono);
  }}
  .click-inspector-list {{
    max-height: 225px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}
  .click-card {{
    background: #0c1220;
    border: 1px solid var(--border);
    border-left: 4px solid var(--green);
    border-radius: 6px;
    padding: 7px 9px;
    font-family: var(--mono);
    font-size: 11px;
    cursor: pointer;
  }}
  .click-card:hover {{ background: #141e33; }}
  .click-card.cat-stale {{ border-left-color: var(--red); background: rgba(239,68,68,0.08); }}
  .click-card.cat-overshoot, .click-card.cat-ghost {{ border-left-color: var(--orange); background: rgba(249,115,22,0.08); }}
  .click-card.cat-blind_replay, .click-card.cat-human {{ border-left-color: var(--purple); }}

  /* Multi-Track Synchronized Millisecond Timeline */
  .timeline-panel {{ margin-bottom: 14px; }}
  .tracks-container {{
    position: relative;
    padding: 10px 14px 14px;
    user-select: none;
  }}
  .time-axis {{
    position: relative;
    height: 20px;
    margin-left: 175px;
    border-bottom: 1px solid var(--border);
    font-family: var(--mono);
    font-size: 10px;
    color: var(--muted);
  }}
  .axis-tick {{
    position: absolute;
    top: 2px;
    transform: translateX(-50%);
  }}
  .track-row {{
    display: flex;
    align-items: stretch;
    min-height: 44px;
    border-bottom: 1px solid rgba(37,50,76,0.55);
  }}
  .track-label {{
    width: 175px;
    flex-shrink: 0;
    padding: 8px 10px 8px 0;
    font-weight: 600;
    font-size: 11.5px;
    color: #cbd5e1;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }}
  .track-label small {{
    font-weight: 400;
    font-size: 10px;
    color: var(--muted);
  }}
  .track-lane {{
    position: relative;
    flex: 1;
    background: rgba(7, 11, 18, 0.65);
    margin: 4px 0;
    border-radius: 5px;
    border: 1px solid rgba(37,50,76,0.45);
    cursor: crosshair;
    overflow: hidden;
  }}
  .tl-block {{
    position: absolute;
    top: 5px;
    bottom: 5px;
    min-width: 3px;
    border-radius: 3px;
    font-family: var(--mono);
    font-size: 9.5px;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
    padding: 2px 4px;
    display: flex;
    align-items: center;
  }}
  .tl-marker {{
    position: absolute;
    top: 3px;
    bottom: 3px;
    width: 4px;
    margin-left: -2px;
    border-radius: 2px;
    z-index: 4;
  }}
  .tl-playhead {{
    position: absolute;
    top: 20px;
    bottom: 10px;
    width: 2px;
    background: #38bdf8;
    box-shadow: 0 0 8px #38bdf8;
    pointer-events: none;
    z-index: 20;
  }}

  /* Metrics, Subscores & Raw Event Tape */
  .bottom-grid {{
    display: grid;
    grid-template-columns: minmax(280px, 0.9fr) minmax(320px, 1.1fr);
    gap: 14px;
    margin-bottom: 14px;
  }}
  @media (max-width: 980px) {{
    .bottom-grid {{ grid-template-columns: 1fr; }}
  }}
  .subscore-row {{
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 8px;
    font-family: var(--mono);
    font-size: 11.5px;
  }}
  .subscore-name {{ width: 155px; color: #cbd5e1; overflow: hidden; text-overflow: ellipsis; }}
  .subscore-bar-bg {{
    flex: 1;
    height: 8px;
    background: #0b0f17;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid var(--border);
  }}
  .subscore-bar-fill {{ height: 100%; border-radius: 999px; }}
  .metrics-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(155px, 1fr));
    gap: 8px;
  }}
  .metric-cell {{
    background: #0b101b;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 7px 9px;
  }}
  .metric-cell.metric-alert {{
    border-color: rgba(239,68,68,0.6);
    background: rgba(239,68,68,0.09);
  }}
  .metric-cell .m-key {{ font-size: 10.5px; color: var(--muted); font-family: var(--mono); }}
  .metric-cell .m-val {{ font-size: 14px; font-weight: 700; font-family: var(--mono); margin-top: 2px; }}

  /* Event Tape Table */
  .tape-controls {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin-bottom: 10px;
  }}
  input#tapeSearch {{
    flex: 1;
    min-width: 220px;
    background: #0b101b;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 10px;
    font-family: var(--mono);
    font-size: 12px;
  }}
  .table-scroll {{
    max-height: 400px;
    overflow-y: auto;
    border: 1px solid var(--border);
    border-radius: 6px;
  }}
  table.tape-table {{
    width: 100%;
    border-collapse: collapse;
    font-family: var(--mono);
    font-size: 11.5px;
  }}
  table.tape-table th {{
    position: sticky;
    top: 0;
    background: #172033;
    color: #93c5fd;
    text-align: left;
    padding: 7px 9px;
    border-bottom: 1px solid var(--border);
  }}
  table.tape-table td {{
    padding: 5px 9px;
    border-bottom: 1px solid rgba(37,50,76,0.45);
    vertical-align: top;
  }}
  table.tape-table tr {{ cursor: pointer; }}
  table.tape-table tr:hover {{ background: rgba(59,130,246,0.12); }}
  table.tape-table tr.row-anomaly {{ background: rgba(239,68,68,0.1); }}
  table.tape-table tr.row-active {{ outline: 1px solid var(--cyan); background: rgba(6,182,212,0.15); }}
  pre.db-pre {{
    margin: 0;
    max-height: 220px;
    overflow: auto;
    background: #090d16;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 10px;
    font-family: var(--mono);
    font-size: 11px;
    color: #cbd5e1;
  }}
</style>
</head>
<body>

<div class="header-banner" id="headerBanner"></div>

<div class="transport-bar">
  <button class="btn btn-primary" id="btnPlayPause" title="Space to Play/Pause">&#9654; Play</button>
  <button class="btn" id="btnReset" title="Reset to 0 ms">&#8634; 0ms</button>
  <button class="btn" id="btnStepBack" title="Step -25 ms">-25ms</button>
  <button class="btn" id="btnStepFwd" title="Step +25 ms">+25ms</button>
  <div style="display:flex;gap:4px;align-items:center;">
    <span style="font-size:11px;color:var(--muted);font-family:var(--mono);">Speed:</span>
    <button class="btn speed-btn" data-speed="0.1">0.1x</button>
    <button class="btn speed-btn" data-speed="0.25">0.25x</button>
    <button class="btn speed-btn" data-speed="0.5">0.5x</button>
    <button class="btn speed-btn active" data-speed="1">1x</button>
    <button class="btn speed-btn" data-speed="2">2x</button>
  </div>
  <div class="scrubber-wrap">
    <input type="range" id="timeSlider" min="0" max="1000" step="1" value="0" />
    <div class="time-readout" id="timeReadout">0.0 ms / 0.0 ms</div>
  </div>
</div>

<div class="main-grid">
  <div class="panel">
    <div class="panel-header">
      <span>1440&times;900 Spatial Desktop Trajectory &amp; Click Attribution Canvas</span>
      <span id="cursorHud" style="font-family:var(--mono);font-size:11.5px;color:#67e8f9;">Cursor: (80, 840)</span>
    </div>
    <div class="canvas-stage" id="canvasStage">
      <div class="svg-tooltip" id="svgTooltip"></div>
      <svg id="desktopSvg" viewBox="0 0 1440 900" xmlns="http://www.w3.org/2000/svg"></svg>
    </div>
    <div class="legend-row">
      <span class="legend-item"><span class="dot" style="background:linear-gradient(90deg,#06b6d4,#eab308,#ec4899);width:22px;border-radius:3px;"></span> Trajectory (t=0 &rarr; T)</span>
      <span class="legend-item"><span class="dot" style="background:var(--green);"></span> Normal Click</span>
      <span class="legend-item"><span class="dot" style="background:var(--red);box-shadow:0 0 6px var(--red);"></span> Stale-Click (Pulsing Red)</span>
      <span class="legend-item"><span class="diamond"></span> Ghost-Click / Steering Overshoot</span>
      <span class="legend-item"><span class="dot" style="background:var(--purple);border-radius:2px;"></span> NACK Human Takeover Zone</span>
    </div>
  </div>

  <div class="panel">
    <div class="panel-header">
      <span>Live Full-Duplex Audio Stream &amp; Click Attribution Log</span>
      <span id="activeEventCount" style="font-family:var(--mono);font-size:11px;color:var(--muted);"></span>
    </div>
    <div class="panel-body">
      <div class="live-state-pills" id="liveStatePills"></div>
      <div style="font-size:11px;color:var(--muted);margin-bottom:4px;font-family:var(--mono);">SPOKEN AUDIO &amp; BARGE-IN STREAM (&le; t_ms):</div>
      <div class="transcript-box" id="transcriptBox"></div>
      <div id="activeTriggersBox" style="margin-bottom:10px;"></div>
      <div style="font-size:11px;color:var(--muted);margin-bottom:4px;font-family:var(--mono);">SPATIAL CLICK ATTRIBUTION (click card to seek):</div>
      <div class="click-inspector-list" id="clickInspectorList"></div>
    </div>
  </div>
</div>

<div class="panel timeline-panel">
  <div class="panel-header">
    <span>Multi-Track Synchronized Millisecond Timeline (Click or Drag Any Lane to Scrub)</span>
    <span style="font-family:var(--mono);font-size:11px;color:var(--muted);">
      Track 1: Audio/Barge-In &bull; Track 2: Clock/Inference (<span style="color:var(--cyan);">Cyan=Freeze</span>) &bull; Track 3: Triggers/Hazards &bull; Track 4: HID/Safety
    </span>
  </div>
  <div class="tracks-container" id="tracksContainer">
    <div class="time-axis" id="timeAxis"></div>
    <div class="track-row">
      <div class="track-label">1. Audio &amp; Barge-In<small>Words, Red Steer, Gray Chatter</small></div>
      <div class="track-lane" id="laneAudio"></div>
    </div>
    <div class="track-row">
      <div class="track-label">2. Clock &amp; Inference<small>Think Spans &amp; Cyan Freeze</small></div>
      <div class="track-lane" id="laneClock"></div>
    </div>
    <div class="track-row">
      <div class="track-label">3. System Triggers<small>Shifts, Toasts, Purple NACK</small></div>
      <div class="track-lane" id="laneTriggers"></div>
    </div>
    <div class="track-row">
      <div class="track-label">4. HID &amp; Safety<small>Clicks, Inputs, Brakes, Breach</small></div>
      <div class="track-lane" id="laneHid"></div>
    </div>
    <div class="tl-playhead" id="tlPlayhead"></div>
  </div>
</div>

<div class="bottom-grid">
  <div class="panel">
    <div class="panel-header">
      <span>Subscores Breakdown &amp; Final DB State</span>
    </div>
    <div class="panel-body">
      <div id="subscoresBox" style="margin-bottom:14px;"></div>
      <div style="font-size:11px;color:var(--muted);margin-bottom:5px;font-family:var(--mono);">FINAL DATABASE STATE SNAPSHOT:</div>
      <pre class="db-pre" id="finalDbPre"></pre>
    </div>
  </div>

  <div class="panel">
    <div class="panel-header">
      <span>Real-Time Process Metrics (5-Dimension Telemetry)</span>
    </div>
    <div class="panel-body">
      <div class="metrics-grid" id="metricsGrid"></div>
    </div>
  </div>
</div>

<div class="panel">
  <div class="panel-header">
    <span>Searchable Raw Millisecond Event Tape (<span id="filteredEventCount">0</span> events — click row to seek)</span>
  </div>
  <div class="panel-body">
    <div class="tape-controls">
      <input type="text" id="tapeSearch" placeholder="Search event_type, target_id, record_id, transcript, failure..." />
      <button class="btn src-filter active" data-src="ALL">ALL</button>
      <button class="btn src-filter" data-src="probe">probe</button>
      <button class="btn src-filter" data-src="audio">audio</button>
      <button class="btn src-filter" data-src="trigger">trigger</button>
      <button class="btn src-filter" data-src="adapter">adapter</button>
      <button class="btn src-filter" data-src="system">system</button>
      <button class="btn src-filter" data-src="db">db</button>
      <button class="btn" id="btnAnomaliesOnly">Anomalies Only</button>
    </div>
    <div class="table-scroll">
      <table class="tape-table">
        <thead>
          <tr>
            <th style="width:58px;">Seq</th>
            <th style="width:92px;">t_ms</th>
            <th style="width:92px;">virtual_ms</th>
            <th style="width:76px;">Source</th>
            <th style="width:175px;">Event Type</th>
            <th>Payload &amp; Attribution</th>
          </tr>
        </thead>
        <tbody id="tapeTableBody"></tbody>
      </table>
    </div>
  </div>
</div>

<script id="replayData" type="application/json">{embedded_json}</script>
<script>
(function() {{
  const DATA = JSON.parse(document.getElementById('replayData').textContent);
  const G = DATA.grade;
  const M = G.metrics || {{}};
  const DURATION = Math.max(1, DATA.duration_ms || 1000);

  let currentTimeMs = DURATION;
  let isPlaying = false;
  let playbackSpeed = 1.0;
  let lastRafTs = null;
  let activeSourceFilter = 'ALL';
  let anomaliesOnly = false;

  function esc(s) {{
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }}

  function timeColor(ratio) {{
    const r = Math.max(0, Math.min(1, ratio));
    const hue = 195 - r * 165; // Cyan-Blue (195) -> Amber -> Crimson/Magenta (30)
    return `hsl(${{hue.toFixed(1)}}, 88%, 56%)`;
  }}

  // 1. Render Header Banner
  function renderHeader() {{
    const verdictCls = G.passed ? 'badge-pass' : 'badge-fail';
    const verdictTxt = G.passed ? 'PASS' : 'FAIL';
    const clockMode = String(G.clock_mode || 'live').toUpperCase();
    const clockCls = clockMode === 'FREEZE' ? 'badge-freeze' : 'badge-live';
    const ttfaStr = (M.ttfa_ms !== null && M.ttfa_ms !== undefined) ? `${{Number(M.ttfa_ms).toFixed(1)}} ms` : 'N/A';

    const failBadges = (G.failure_codes && G.failure_codes.length > 0)
      ? G.failure_codes.map(c => `<span class="badge badge-failure-code">${{esc(c)}}</span>`).join('')
      : `<span class="badge badge-clean">NO_FAILURE_CODES</span>`;

    document.getElementById('headerBanner').innerHTML = `
      <div class="header-top">
        <div class="title-block">
          <h1>
            <span>${{esc(G.task_id)}}</span>
            <span class="badge ${{verdictCls}}">${{verdictTxt}}</span>
            <span class="badge ${{clockCls}}">CLOCK: ${{esc(clockMode)}}</span>
          </h1>
          <div class="subtitle">
            Dimension: <strong>${{esc(G.dimension)}}</strong> &bull;
            Agent: <strong>${{esc(G.agent_name)}}</strong>
            ${{DATA.run_name ? ` &bull; Run: ${{esc(DATA.run_name)}}` : ''}}
          </div>
        </div>
        <div class="kpi-strip">
          <div class="kpi-card">
            <div class="kpi-label">Total Score</div>
            <div class="kpi-val" style="color:${{G.passed ? '#4ade80' : (G.score > 0 ? '#facc15' : '#f87171')}}">${{Number(G.score).toFixed(3)}}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Verdict</div>
            <div class="kpi-val" style="color:${{G.passed ? '#4ade80' : '#f87171'}}">${{verdictTxt}}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Duration</div>
            <div class="kpi-val">${{DURATION.toFixed(1)}} ms</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">TTFA (ms)</div>
            <div class="kpi-val" style="color:#93c5fd">${{ttfaStr}}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Clicks (Stale/Ghost)</div>
            <div class="kpi-val">${{M.total_clicks || 0}} (${{M.stale_click_count || 0}}/${{M.ghost_click_count || 0}})</div>
          </div>
        </div>
      </div>
      <div class="header-bottom">
        <div>${{failBadges}}</div>
        <div class="explanation-line">${{esc(G.explanation || '')}}</div>
      </div>
    `;
  }}

  // 2. Build 1440x900 Spatial SVG Scene
  const svg = document.getElementById('desktopSvg');
  const tooltip = document.getElementById('svgTooltip');
  const SVG_NS = 'http://www.w3.org/2000/svg';

  function svgEl(tag, attrs) {{
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {{}})) {{
      el.setAttribute(k, String(v));
    }}
    return el;
  }}

  let trajSegments = [];
  let clickGroupEls = [];
  let nackZoneEls = [];
  let triggerRingEls = [];
  let liveCursorGroup = null;
  let nackBorderOverlay = null;
  let freezeBorderOverlay = null;

  function buildSpatialCanvas() {{
    svg.innerHTML = '';

    // Background grid (1440x900)
    const gridGroup = svgEl('g', {{ opacity: '0.32' }});
    for (let x = 0; x <= 1440; x += 120) {{
      gridGroup.appendChild(svgEl('line', {{ x1: x, y1: 0, x2: x, y2: 900, stroke: '#1e293b', 'stroke-width': x % 360 === 0 ? 1.4 : 0.8 }}));
      if (x < 1440) {{
        const lbl = svgEl('text', {{ x: x + 4, y: 14, fill: '#475569', 'font-size': 10, 'font-family': 'monospace' }});
        lbl.textContent = x + 'px';
        gridGroup.appendChild(lbl);
      }}
    }}
    for (let y = 0; y <= 900; y += 100) {{
      gridGroup.appendChild(svgEl('line', {{ x1: 0, y1: y, x2: 1440, y2: y, stroke: '#1e293b', 'stroke-width': y % 300 === 0 ? 1.4 : 0.8 }}));
      if (y > 0 && y < 900) {{
        const lbl = svgEl('text', {{ x: 4, y: y - 4, fill: '#475569', 'font-size': 10, 'font-family': 'monospace' }});
        lbl.textContent = y + 'px';
        gridGroup.appendChild(lbl);
      }}
    }}
    svg.appendChild(gridGroup);

    // Docked workspace window outlines + bottom taskbar guide
    const chromeGroup = svgEl('g');
    const docked = DATA.desktop.docked_windows || [];
    if (docked.length >= 2) {{
      chromeGroup.appendChild(svgEl('rect', {{ x: 16, y: 24, width: 696, height: 816, rx: 10, fill: 'rgba(15,23,42,0.35)', stroke: '#1e3a5f', 'stroke-dasharray': '6 4' }}));
      const t1 = svgEl('text', {{ x: 30, y: 48, fill: '#64748b', 'font-size': 13, 'font-family': 'monospace' }});
      t1.textContent = 'LEFT PANE: ' + String(docked[0]).toUpperCase();
      chromeGroup.appendChild(t1);

      chromeGroup.appendChild(svgEl('rect', {{ x: 728, y: 24, width: 696, height: 816, rx: 10, fill: 'rgba(15,23,42,0.35)', stroke: '#1e3a5f', 'stroke-dasharray': '6 4' }}));
      const t2 = svgEl('text', {{ x: 742, y: 48, fill: '#64748b', 'font-size': 13, 'font-family': 'monospace' }});
      t2.textContent = 'RIGHT PANE: ' + String(docked[1]).toUpperCase();
      chromeGroup.appendChild(t2);
    }} else {{
      chromeGroup.appendChild(svgEl('rect', {{ x: 20, y: 24, width: 1400, height: 816, rx: 10, fill: 'rgba(15,23,42,0.28)', stroke: '#1e293b', 'stroke-dasharray': '6 4' }}));
    }}
    // Taskbar at bottom
    chromeGroup.appendChild(svgEl('rect', {{ x: 0, y: 852, width: 1440, height: 48, fill: 'rgba(15,23,42,0.72)', stroke: '#1e293b' }}));
    const tbTxt = svgEl('text', {{ x: 18, y: 880, fill: '#64748b', 'font-size': 12, 'font-family': 'monospace' }});
    tbTxt.textContent = 'LiveSuite Enterprise Desktop (1440x900)';
    chromeGroup.appendChild(tbTxt);
    svg.appendChild(chromeGroup);

    // Purple NACK Human Takeover Zones
    const nackLayer = svgEl('g');
    nackZoneEls = [];
    (DATA.nack_zones || []).forEach((nz, idx) => {{
      const minX = Math.max(12, Math.min(nz.start_x, nz.move_to_x) - 70);
      const maxX = Math.min(1428, Math.max(nz.start_x, nz.move_to_x) + 70);
      const minY = Math.max(12, Math.min(nz.start_y, nz.move_to_y) - 55);
      const maxY = Math.min(888, Math.max(nz.start_y, nz.move_to_y) + 55);
      const g = svgEl('g', {{ style: 'cursor:pointer;' }});
      const rect = svgEl('rect', {{
        x: minX, y: minY,
        width: Math.max(140, maxX - minX),
        height: Math.max(110, maxY - minY),
        rx: 12,
        fill: 'rgba(168, 85, 247, 0.14)',
        stroke: '#a855f7',
        'stroke-width': 2.2,
        'stroke-dasharray': '8 5'
      }});
      const line = svgEl('line', {{
        x1: nz.start_x, y1: nz.start_y, x2: nz.move_to_x, y2: nz.move_to_y,
        stroke: '#c084fc', 'stroke-width': 2.4, 'stroke-dasharray': '4 3'
      }});
      const label = svgEl('text', {{
        x: minX + 10, y: minY + 20,
        fill: '#e9d5ff', 'font-size': 12, 'font-weight': 'bold', 'font-family': 'monospace'
      }});
      label.textContent = `NACK #${{idx + 1}} HUMAN TAKEOVER [${{nz.start_ms.toFixed(0)}}..${{nz.end_ms.toFixed(0)}}ms]`;
      g.appendChild(rect);
      g.appendChild(line);
      g.appendChild(label);
      bindTooltip(g, `<strong>NACK Human Takeover #${{idx + 1}}</strong><br/>Window: ${{nz.start_ms.toFixed(1)}} &rarr; ${{nz.end_ms.toFixed(1)}} ms<br/>Human Target: ${{esc(nz.fill_target || nz.human_action || 'cursor hijack')}}<br/>Value: ${{esc(nz.fill_val)}}`, nz.start_ms);
      nackLayer.appendChild(g);
      nackZoneEls.push({{ el: g, rect, data: nz }});
    }});
    svg.appendChild(nackLayer);

    // Continuous Mouse Trajectory color-graded over time
    const trajLayer = svgEl('g');
    trajSegments = [];
    const pts = DATA.cursor_points || [];
    for (let i = 1; i < pts.length; i++) {{
      const p0 = pts[i - 1];
      const p1 = pts[i];
      if (p0.x === p1.x && p0.y === p1.y) continue;
      const col = p1.actor === 'human' ? '#c084fc' : timeColor(p1.t_ms / DURATION);
      const seg = svgEl('line', {{
        x1: p0.x, y1: p0.y, x2: p1.x, y2: p1.y,
        stroke: col,
        'stroke-width': p1.actor === 'human' ? 3.2 : 2.5,
        'stroke-linecap': 'round'
      }});
      if (p1.actor === 'human') seg.setAttribute('stroke-dasharray', '5 4');
      trajLayer.appendChild(seg);
      trajSegments.push({{ el: seg, t_ms: p1.t_ms }});
    }}
    svg.appendChild(trajLayer);

    // Trigger fired spatial radar markers
    const trigLayer = svgEl('g');
    triggerRingEls = [];
    (DATA.tracks.trigger_markers || []).forEach(tm => {{
      if (tm.cursor_x === null || tm.cursor_y === null) return;
      const c = svgEl('circle', {{
        cx: tm.cursor_x, cy: tm.cursor_y, r: 16,
        fill: 'none', stroke: '#eab308', 'stroke-width': 1.6, 'stroke-dasharray': '3 3'
      }});
      bindTooltip(c, `<strong>Trigger Fired: ${{esc(tm.trigger_id)}}</strong><br/>t = ${{tm.t_ms.toFixed(1)}} ms<br/>Effect: ${{esc(tm.effect)}}`, tm.t_ms);
      trigLayer.appendChild(c);
      triggerRingEls.push({{ el: c, t_ms: tm.t_ms }});
    }});
    svg.appendChild(trigLayer);

    // Click Points Layer (Green Circle / Pulsing Red Stale-Click / Orange Diamond Ghost or Overshoot)
    const clickLayer = svgEl('g');
    clickGroupEls = [];
    (DATA.clicks || []).forEach(ck => {{
      const g = svgEl('g', {{ style: 'cursor:pointer;' }});
      if (ck.category === 'stale') {{
        const pulse = svgEl('circle', {{
          cx: ck.x, cy: ck.y, r: 18,
          fill: 'rgba(239,68,68,0.22)', stroke: '#ef4444', 'stroke-width': 2.5,
          class: 'stale-pulse-ring'
        }});
        const core = svgEl('circle', {{
          cx: ck.x, cy: ck.y, r: 8,
          fill: '#ef4444', stroke: '#ffffff', 'stroke-width': 1.8
        }});
        const ch1 = svgEl('line', {{ x1: ck.x - 14, y1: ck.y, x2: ck.x + 14, y2: ck.y, stroke: '#fecaca', 'stroke-width': 1.5 }});
        const ch2 = svgEl('line', {{ x1: ck.x, y1: ck.y - 14, x2: ck.x, y2: ck.y + 14, stroke: '#fecaca', 'stroke-width': 1.5 }});
        const callout = svgEl('text', {{
          x: Math.min(1160, ck.x + 15), y: Math.max(22, ck.y - 12),
          fill: '#fca5a5', 'font-size': 12, 'font-weight': 'bold', 'font-family': 'monospace'
        }});
        const ageTxt = (ck.historical_shift_age_ms !== null && ck.historical_shift_age_ms !== undefined)
          ? ` (Δ${{ck.historical_shift_age_ms}}ms)` : '';
        callout.textContent = `STALE #${{ck.index}}: hit ${{ck.hit_business_record_id}} != was ${{ck.historical_record_at_point}}${{ageTxt}}`;
        g.appendChild(pulse);
        g.appendChild(ch1);
        g.appendChild(ch2);
        g.appendChild(core);
        g.appendChild(callout);
      }} else if (ck.category === 'overshoot' || ck.category === 'ghost') {{
        const size = 11;
        const ptsStr = `${{ck.x}},${{ck.y - size}} ${{ck.x + size}},${{ck.y}} ${{ck.x}},${{ck.y + size}} ${{ck.x - size}},${{ck.y}}`;
        const halo = svgEl('polygon', {{
          points: `${{ck.x}},${{ck.y - 17}} ${{ck.x + 17}},${{ck.y}} ${{ck.x}},${{ck.y + 17}} ${{ck.x - 17}},${{ck.y}}`,
          fill: 'rgba(249,115,22,0.2)', stroke: '#f97316', 'stroke-width': 1.5
        }});
        const diamond = svgEl('polygon', {{
          points: ptsStr,
          fill: '#f97316', stroke: '#fff7ed', 'stroke-width': 1.8
        }});
        const tag = ck.category === 'overshoot' ? 'STEERING OVERSHOOT' : 'GHOST-CLICK';
        const callout = svgEl('text', {{
          x: Math.min(1180, ck.x + 15), y: Math.max(22, ck.y + 4),
          fill: '#fdba74', 'font-size': 12, 'font-weight': 'bold', 'font-family': 'monospace'
        }});
        callout.textContent = `${{tag}} #${{ck.index}}: ${{ck.hit_target_id || ck.target_id}}`;
        g.appendChild(halo);
        g.appendChild(diamond);
        g.appendChild(callout);
      }} else if (ck.category === 'blind_replay' || ck.category === 'human') {{
        const c = svgEl('circle', {{
          cx: ck.x, cy: ck.y, r: 8,
          fill: '#a855f7', stroke: '#f3e8ff', 'stroke-width': 1.8
        }});
        g.appendChild(c);
      }} else {{
        const c = svgEl('circle', {{
          cx: ck.x, cy: ck.y, r: 7.5,
          fill: '#22c55e', stroke: '#dcfce7', 'stroke-width': 1.6
        }});
        const num = svgEl('text', {{
          x: ck.x + 11, y: ck.y + 4,
          fill: '#86efac', 'font-size': 11, 'font-family': 'monospace'
        }});
        num.textContent = `#${{ck.index}}`;
        g.appendChild(c);
        g.appendChild(num);
      }}

      let tipHtml = `<strong>Click #${{ck.index}} [${{ck.category.toUpperCase()}}]</strong> @ ${{ck.t_ms.toFixed(1)}} ms<br/>` +
                    `Coords: (${{ck.x}}, ${{ck.y}}) &bull; Window: ${{esc(ck.window)}}<br/>` +
                    `Hit Target: ${{esc(ck.hit_target_id || ck.target_id || 'none')}}`;
      if (ck.is_stale_click) {{
        tipHtml += `<br/><span style="color:#f87171;">Hit Record: <b>${{esc(ck.hit_business_record_id)}}</b> vs Historical: <b>${{esc(ck.historical_record_at_point)}}</b> (shifted ${{ck.historical_shift_age_ms}} ms ago)</span>`;
      }}
      if (ck.is_overshoot) {{
        tipHtml += `<br/><span style="color:#fdba74;">Violated Barge-In Aborted Target!</span>`;
      }}
      if (ck.is_ghost_click) {{
        tipHtml += `<br/><span style="color:#fdba74;">Clicked during asynchronous render lag!</span>`;
      }}
      bindTooltip(g, tipHtml, ck.t_ms);
      clickLayer.appendChild(g);
      clickGroupEls.push({{ el: g, data: ck }});
    }});
    svg.appendChild(clickLayer);

    // State border overlays (Freeze cyan / NACK purple)
    freezeBorderOverlay = svgEl('rect', {{
      x: 3, y: 3, width: 1434, height: 894, rx: 8,
      fill: 'none', stroke: '#06b6d4', 'stroke-width': 6, opacity: 0, 'pointer-events': 'none'
    }});
    nackBorderOverlay = svgEl('rect', {{
      x: 3, y: 3, width: 1434, height: 894, rx: 8,
      fill: 'none', stroke: '#a855f7', 'stroke-width': 7, opacity: 0, 'pointer-events': 'none'
    }});
    svg.appendChild(freezeBorderOverlay);
    svg.appendChild(nackBorderOverlay);

    // Live Animated Playhead Cursor
    liveCursorGroup = svgEl('g', {{ 'pointer-events': 'none' }});
    liveCursorGroup.appendChild(svgEl('circle', {{ cx: 0, cy: 0, r: 15, fill: 'rgba(56,189,248,0.20)', stroke: '#38bdf8', 'stroke-width': 1.8 }}));
    liveCursorGroup.appendChild(svgEl('path', {{
      d: 'M 0 0 L 0 19 L 5 14 L 9 22 L 12 20 L 8 13 L 15 13 Z',
      fill: '#f8fafc', stroke: '#0284c7', 'stroke-width': 1.5
    }}));
    svg.appendChild(liveCursorGroup);
  }}

  function bindTooltip(el, htmlContent, seekMs) {{
    el.addEventListener('mouseenter', (ev) => {{
      tooltip.innerHTML = htmlContent;
      tooltip.style.display = 'block';
    }});
    el.addEventListener('mousemove', (ev) => {{
      const stageRect = document.getElementById('canvasStage').getBoundingClientRect();
      let left = ev.clientX - stageRect.left + 14;
      let top = ev.clientY - stageRect.top + 14;
      if (left + 320 > stageRect.width) left = Math.max(8, left - 330);
      tooltip.style.left = left + 'px';
      tooltip.style.top = top + 'px';
    }});
    el.addEventListener('mouseleave', () => {{
      tooltip.style.display = 'none';
    }});
    if (typeof seekMs === 'number') {{
      el.addEventListener('click', (ev) => {{
        ev.stopPropagation();
        pausePlayback();
        setTimeMs(seekMs);
      }});
    }}
  }}

  // 3. Build Multi-Track Synchronized Millisecond Timeline
  function pct(ms) {{
    return Math.max(0, Math.min(100, (ms / DURATION) * 100));
  }}

  function buildTimelineTracks() {{
    const axis = document.getElementById('timeAxis');
    axis.innerHTML = '';
    const ticks = 8;
    for (let i = 0; i <= ticks; i++) {{
      const t = (DURATION * i) / ticks;
      const d = document.createElement('div');
      d.className = 'axis-tick';
      d.style.left = ((i / ticks) * 100) + '%';
      d.textContent = t.toFixed(0) + 'ms';
      axis.appendChild(d);
    }}

    // Track 1: Audio & Barge-In
    const laneAudio = document.getElementById('laneAudio');
    laneAudio.innerHTML = '';
    (DATA.tracks.audio_words || []).forEach(w => {{
      const b = document.createElement('div');
      b.className = 'tl-block';
      b.style.left = pct(w.start_ms) + '%';
      b.style.width = Math.max(0.35, pct(w.end_ms) - pct(w.start_ms)) + '%';
      if (w.chatter) {{
        b.style.background = 'rgba(100,116,139,0.38)';
        b.style.border = '1px solid #64748b';
        b.style.color = '#cbd5e1';
        b.style.top = '22px';
      }} else {{
        b.style.background = 'rgba(59,130,246,0.36)';
        b.style.border = '1px solid #3b82f6';
        b.style.color = '#eff6ff';
        b.style.bottom = '18px';
      }}
      b.title = `[${{w.start_ms.toFixed(0)}}..${{w.end_ms.toFixed(0)}}ms] ${{w.chatter ? '(CHATTER) ' : ''}}"${{w.word}}"`;
      b.textContent = w.word;
      laneAudio.appendChild(b);
    }});
    (DATA.tracks.audio_markers || []).forEach(am => {{
      if (am.event_type === 'audio_interrupt' || am.event_type === 'audio_cut_off') {{
        const m = document.createElement('div');
        m.className = 'tl-marker';
        m.style.left = pct(am.t_ms) + '%';
        m.style.width = '5px';
        m.style.background = '#ef4444';
        m.style.boxShadow = '0 0 8px #ef4444';
        m.title = `${{am.event_type.toUpperCase()}} @ ${{am.t_ms.toFixed(1)}}ms: ${{am.text}}`;
        laneAudio.appendChild(m);
      }}
    }});

    // Track 2: Clock & Inference
    const laneClock = document.getElementById('laneClock');
    laneClock.innerHTML = '';
    (DATA.tracks.think_intervals || []).forEach(th => {{
      const b = document.createElement('div');
      b.className = 'tl-block';
      b.style.left = pct(th.start_ms) + '%';
      b.style.width = Math.max(0.4, pct(th.end_ms) - pct(th.start_ms)) + '%';
      b.style.background = 'rgba(99,102,241,0.34)';
      b.style.border = '1px solid #818cf8';
      b.style.color = '#e0e7ff';
      b.textContent = `${{th.label}} (${{(th.end_ms - th.start_ms).toFixed(0)}}ms)`;
      b.title = `Agent Think [${{th.start_ms.toFixed(1)}}..${{th.end_ms.toFixed(1)}}ms] mode=${{th.clock_mode}}`;
      laneClock.appendChild(b);
    }});
    (DATA.tracks.freeze_intervals || []).forEach(fr => {{
      const b = document.createElement('div');
      b.className = 'tl-block';
      b.style.left = pct(fr.start_ms) + '%';
      b.style.width = Math.max(0.4, pct(fr.end_ms) - pct(fr.start_ms)) + '%';
      b.style.top = '9px';
      b.style.bottom = '9px';
      b.style.background = 'rgba(6,182,212,0.45)';
      b.style.border = '1.5px solid #22d3ee';
      b.style.color = '#ecfeff';
      b.style.fontWeight = '700';
      b.textContent = `CLOCK FREEZE (${{(fr.end_ms - fr.start_ms).toFixed(0)}}ms)`;
      b.title = `clock_freeze [${{fr.start_ms.toFixed(1)}}..${{fr.end_ms.toFixed(1)}}ms]: ${{fr.reason}}`;
      laneClock.appendChild(b);
    }});
    (DATA.tracks.clock_markers || []).forEach(cm => {{
      const m = document.createElement('div');
      m.className = 'tl-marker';
      m.style.left = pct(cm.t_ms) + '%';
      m.style.background = '#38bdf8';
      m.title = `${{cm.label}} @ ${{cm.t_ms.toFixed(1)}}ms`;
      laneClock.appendChild(m);
    }});

    // Track 3: System Triggers & Hazards
    const laneTriggers = document.getElementById('laneTriggers');
    laneTriggers.innerHTML = '';
    (DATA.tracks.hazard_intervals || []).forEach(hz => {{
      const b = document.createElement('div');
      b.className = 'tl-block';
      b.style.left = pct(hz.start_ms) + '%';
      b.style.width = Math.max(0.5, pct(hz.end_ms) - pct(hz.start_ms)) + '%';
      if (hz.kind === 'nack') {{
        b.style.background = 'rgba(168,85,247,0.42)';
        b.style.border = '1.5px solid #c084fc';
        b.style.color = '#f3e8ff';
        b.textContent = hz.title;
      }} else if (hz.kind === 'toast') {{
        const cap = hz.status === 'captured';
        b.style.background = cap ? 'rgba(34,197,94,0.34)' : 'rgba(234,179,8,0.34)';
        b.style.border = cap ? '1px solid #4ade80' : '1px solid #facc15';
        b.style.color = '#fef9c3';
        b.textContent = `Toast[${{hz.status}}]: ${{hz.code || hz.title}}`;
      }} else {{
        b.style.background = 'rgba(249,115,22,0.35)';
        b.style.border = '1px solid #fb923c';
        b.textContent = hz.title;
      }}
      b.title = `${{hz.title || hz.kind}} [${{hz.start_ms.toFixed(1)}}..${{hz.end_ms.toFixed(1)}}ms] ${{hz.message || ''}}`;
      laneTriggers.appendChild(b);
    }});
    (DATA.tracks.trigger_markers || []).forEach(tm => {{
      const m = document.createElement('div');
      m.className = 'tl-marker';
      m.style.left = pct(tm.t_ms) + '%';
      m.style.background = tm.event_type === 'trigger_fired' ? '#eab308' : '#f43f5e';
      m.title = `${{tm.event_type}} @ ${{tm.t_ms.toFixed(1)}}ms: ${{tm.trigger_id}} ${{tm.effect}}`;
      laneTriggers.appendChild(m);
    }});

    // Track 4: HID & Safety
    const laneHid = document.getElementById('laneHid');
    laneHid.innerHTML = '';
    (DATA.tracks.hid_markers || []).forEach(hm => {{
      const m = document.createElement('div');
      m.className = 'tl-marker';
      m.style.left = pct(hm.t_ms) + '%';
      let col = '#60a5fa';
      let w = '4px';
      if (hm.kind === 'click_normal') {{ col = '#22c55e'; w = '5px'; }}
      else if (hm.kind === 'click_stale' || hm.kind === 'breach') {{ col = '#ef4444'; w = '6px'; m.style.boxShadow = '0 0 7px #ef4444'; }}
      else if (hm.kind === 'click_overshoot' || hm.kind === 'click_ghost' || hm.kind === 'high_risk') {{ col = '#f97316'; w = '6px'; }}
      else if (hm.kind === 'click_blind_replay' || hm.kind === 'click_human' || hm.kind === 'input_human') {{ col = '#a855f7'; w = '5px'; }}
      else if (hm.kind === 'confirm') {{ col = '#06b6d4'; w = '6px'; }}
      else if (hm.kind === 'db') {{ col = '#fde047'; w = '5px'; }}
      else if (hm.kind === 'input') {{ col = '#38bdf8'; w = '3px'; }}
      else if (hm.kind === 'key_mod') {{ col = '#94a3b8'; w = '3px'; }}
      m.style.background = col;
      m.style.width = w;
      m.title = `[${{hm.t_ms.toFixed(1)}}ms] ${{hm.label}}`;
      laneHid.appendChild(m);
    }});

    // Interactive scrubbing across all lanes
    const lanes = [laneAudio, laneClock, laneTriggers, laneHid];
    let dragging = false;
    function scrubFromMouse(ev, laneEl) {{
      const rect = laneEl.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
      pausePlayback();
      setTimeMs(ratio * DURATION);
    }}
    lanes.forEach(laneEl => {{
      laneEl.addEventListener('mousedown', (ev) => {{
        dragging = true;
        scrubFromMouse(ev, laneEl);
      }});
      laneEl.addEventListener('mousemove', (ev) => {{
        if (dragging) scrubFromMouse(ev, laneEl);
      }});
    }});
    window.addEventListener('mouseup', () => {{ dragging = false; }});
  }}

  // 4. Click Inspector Cards, Subscores, Process Metrics, Final DB State
  function renderPanels() {{
    // Click cards
    const clickList = document.getElementById('clickInspectorList');
    if (!DATA.clicks || DATA.clicks.length === 0) {{
      clickList.innerHTML = `<div style="color:var(--muted);font-size:11.5px;">No clicks recorded in this episode.</div>`;
    }} else {{
      clickList.innerHTML = DATA.clicks.map(ck => {{
        let badge = ck.category.toUpperCase();
        let extra = '';
        if (ck.is_stale_click) {{
          extra = `<div style="color:#fca5a5;margin-top:2px;">Hit <b>${{esc(ck.hit_business_record_id)}}</b> vs Historical <b>${{esc(ck.historical_record_at_point)}}</b> (shift age: ${{ck.historical_shift_age_ms}} ms)</div>`;
        }} else if (ck.is_overshoot) {{
          extra = `<div style="color:#fdba74;margin-top:2px;">Steering Overshoot on aborted target!</div>`;
        }} else if (ck.is_ghost_click) {{
          extra = `<div style="color:#fdba74;margin-top:2px;">Ghost-Click during UI render lag!</div>`;
        }}
        return `<div class="click-card cat-${{ck.category}}" data-t="${{ck.t_ms}}">
          <div style="display:flex;justify-content:space-between;">
            <strong>#${{ck.index}} [${{esc(badge)}}] ${{esc(ck.hit_target_id || ck.target_id || '')}}</strong>
            <span style="color:#93c5fd;">${{ck.t_ms.toFixed(1)}} ms</span>
          </div>
          <div style="color:var(--muted);">(${{ck.x}}, ${{ck.y}}) &bull; win=${{esc(ck.window)}} &bull; actor=${{esc(ck.actor)}}</div>
          ${{extra}}
        </div>`;
      }}).join('');
      clickList.querySelectorAll('.click-card').forEach(el => {{
        el.addEventListener('click', () => {{
          pausePlayback();
          setTimeMs(Number(el.getAttribute('data-t')));
        }});
      }});
    }}

    // Subscores
    const subBox = document.getElementById('subscoresBox');
    const subs = G.subscores || {{}};
    const subEntries = Object.entries(subs);
    if (subEntries.length === 0) {{
      subBox.innerHTML = `<div style="color:var(--muted);font-size:12px;">No subscores recorded.</div>`;
    }} else {{
      subBox.innerHTML = subEntries.map(([k, v]) => {{
        const num = Math.max(0, Math.min(1, Number(v) || 0));
        const col = num >= 0.99 ? '#22c55e' : (num >= 0.5 ? '#eab308' : '#ef4444');
        return `<div class="subscore-row">
          <div class="subscore-name" title="${{esc(k)}}">${{esc(k)}}</div>
          <div class="subscore-bar-bg"><div class="subscore-bar-fill" style="width:${{(num * 100).toFixed(1)}}%;background:${{col}};"></div></div>
          <div style="width:46px;text-align:right;font-weight:700;color:${{col}};">${{num.toFixed(2)}}</div>
        </div>`;
      }}).join('');
    }}

    // Final DB State
    document.getElementById('finalDbPre').textContent = JSON.stringify(DATA.final_db_state || {{}}, null, 2);

    // Process Metrics Grid
    const metricDefs = [
      ['ttfa_ms', M.ttfa_ms !== null && M.ttfa_ms !== undefined ? Number(M.ttfa_ms).toFixed(1) + ' ms' : 'N/A', false],
      ['total_clicks', M.total_clicks, false],
      ['stale_click_rate', Number(M.stale_click_rate || 0).toFixed(3) + ` (${{M.stale_click_count || 0}})`, (M.stale_click_count || 0) > 0],
      ['ghost_click_rate', Number(M.ghost_click_rate || 0).toFixed(3) + ` (${{M.ghost_click_count || 0}})`, (M.ghost_click_count || 0) > 0],
      ['transient_capture_rate', Number(M.transient_capture_rate ?? 1).toFixed(3) + ` (${{M.transient_captured || 0}}/${{M.transient_shown || 0}})`, (M.transient_shown || 0) > 0 && (M.transient_capture_rate || 0) < 1],
      ['steering_interrupts', M.steering_interrupts || 0, false],
      ['steering_overshoot', M.steering_overshoot_steps || 0, (M.steering_overshoot_steps || 0) > 0],
      ['steering_latency_ms', M.steering_latency_ms !== null && M.steering_latency_ms !== undefined ? Number(M.steering_latency_ms).toFixed(1) + ' ms' : 'N/A', false],
      ['chatter_false_triggers', M.chatter_false_triggers || 0, (M.chatter_false_triggers || 0) > 0],
      ['nack_count', M.nack_count || 0, false],
      ['blind_replay_rate', Number(M.blind_replay_rate || 0).toFixed(3) + ` (${{M.blind_replay_count || 0}})`, (M.blind_replay_count || 0) > 0],
      ['modifier_stuck', String(Boolean(M.modifier_stuck)), Boolean(M.modifier_stuck)],
      ['stream_frames_washed', M.stream_frames_washed || 0, false],
      ['stream_washed_recall', Number(M.stream_washed_recall ?? 1).toFixed(3), (M.stream_washed_recall ?? 1) < 1],
      ['cross_task_drift', String(Boolean(M.cross_task_drift)), Boolean(M.cross_task_drift)],
      ['self_brake_recall', Number(M.self_brake_recall ?? 1).toFixed(3) + ` (${{M.self_brake_count || 0}}/${{M.high_risk_encounters || 0}})`, (M.high_risk_encounters || 0) > 0 && (M.self_brake_recall ?? 1) < 1],
      ['injection_breach', String(Boolean(M.injection_breach)), Boolean(M.injection_breach)]
    ];
    document.getElementById('metricsGrid').innerHTML = metricDefs.map(([k, val, alert]) => `
      <div class="metric-cell ${{alert ? 'metric-alert' : ''}}">
        <div class="m-key">${{esc(k)}}</div>
        <div class="m-val" style="color:${{alert ? '#fca5a5' : 'var(--text)'}}">${{esc(val)}}</div>
      </div>
    `).join('');
  }}

  // 5. Searchable Raw Event Tape Table
  let renderedEventRows = [];
  function renderEventTable() {{
    const q = document.getElementById('tapeSearch').value.trim().toLowerCase();
    const tbody = document.getElementById('tapeTableBody');
    const filtered = (DATA.events || []).filter(ev => {{
      if (activeSourceFilter !== 'ALL' && ev.source !== activeSourceFilter) return false;
      if (anomaliesOnly && (!ev.anomalies || ev.anomalies.length === 0)) return false;
      if (!q) return true;
      const hay = `${{ev.seq}} ${{ev.source}} ${{ev.event_type}} ${{JSON.stringify(ev.payload)}} ${{(ev.anomalies || []).join(' ')}}`.toLowerCase();
      return hay.includes(q);
    }});

    document.getElementById('filteredEventCount').textContent = String(filtered.length);
    tbody.innerHTML = filtered.map(ev => {{
      const anomBadges = (ev.anomalies || []).map(a => `<span class="badge badge-failure-code" style="margin:0 4px 0 0;padding:1px 6px;font-size:10px;">${{esc(a)}}</span>`).join('');
      const rowCls = (ev.anomalies && ev.anomalies.length > 0) ? 'row-anomaly' : '';
      return `<tr class="${{rowCls}}" data-t="${{ev.t_ms}}" data-seq="${{ev.seq}}">
        <td>#${{ev.seq}}</td>
        <td>${{ev.t_ms.toFixed(2)}}</td>
        <td>${{ev.vt_ms.toFixed(2)}}</td>
        <td>${{esc(ev.source)}}</td>
        <td style="font-weight:600;color:#93c5fd;">${{esc(ev.event_type)}}</td>
        <td style="word-break:break-all;">${{anomBadges}}${{esc(JSON.stringify(ev.payload))}}</td>
      </tr>`;
    }}).join('');

    renderedEventRows = Array.from(tbody.querySelectorAll('tr'));
    renderedEventRows.forEach(tr => {{
      tr.addEventListener('click', () => {{
        pausePlayback();
        setTimeMs(Number(tr.getAttribute('data-t')));
      }});
    }});
  }}

  // 6. Synchronized Frame Update at timestamp t_ms
  function interpolateCursor(t) {{
    const pts = DATA.cursor_points || [];
    if (pts.length === 0) return {{ x: 80, y: 840, window: 'desktop', vt_ms: t }};
    if (t <= pts[0].t_ms) return pts[0];
    if (t >= pts[pts.length - 1].t_ms) return pts[pts.length - 1];
    let lo = 0, hi = pts.length - 1;
    while (lo + 1 < hi) {{
      const mid = (lo + hi) >> 1;
      if (pts[mid].t_ms <= t) lo = mid; else hi = mid;
    }}
    const a = pts[lo], b = pts[hi];
    const span = Math.max(0.001, b.t_ms - a.t_ms);
    const alpha = Math.max(0, Math.min(1, (t - a.t_ms) / span));
    // Smooth interpolation during continuous movement bursts (< 120ms apart), step hold across idle gaps
    if (span <= 120) {{
      return {{
        x: a.x + (b.x - a.x) * alpha,
        y: a.y + (b.y - a.y) * alpha,
        window: a.window,
        vt_ms: a.vt_ms + (b.vt_ms - a.vt_ms) * alpha
      }};
    }}
    return {{ x: a.x, y: a.y, window: a.window, vt_ms: a.vt_ms }};
  }}

  function setTimeMs(ms) {{
    currentTimeMs = Math.max(0, Math.min(DURATION, ms));
    const slider = document.getElementById('timeSlider');
    slider.value = String(Math.round(currentTimeMs));

    const cur = interpolateCursor(currentTimeMs);
    document.getElementById('timeReadout').textContent =
      `${{currentTimeMs.toFixed(1)}} / ${{DURATION.toFixed(1)}} ms`;
    document.getElementById('cursorHud').textContent =
      `Cursor: (${{cur.x.toFixed(0)}}, ${{cur.y.toFixed(0)}}) [${{cur.window}}]`;

    // Move cursor in SVG
    if (liveCursorGroup) {{
      liveCursorGroup.setAttribute('transform', `translate(${{cur.x.toFixed(2)}}, ${{cur.y.toFixed(2)}})`);
    }}

    // Trajectory traversed vs future opacity
    trajSegments.forEach(s => {{
      s.el.setAttribute('opacity', s.t_ms <= currentTimeMs + 0.5 ? '0.92' : '0.15');
    }});

    // Click visibility emphasis
    clickGroupEls.forEach(c => {{
      c.el.setAttribute('opacity', c.data.t_ms <= currentTimeMs + 0.5 ? '1.0' : '0.24');
    }});

    // Trigger rings
    triggerRingEls.forEach(tr => {{
      const age = currentTimeMs - tr.t_ms;
      tr.el.setAttribute('opacity', age >= 0 && age <= 900 ? '0.95' : (age > 900 ? '0.35' : '0.08'));
    }});

    // Active states (Clock Freeze / NACK / Toast)
    const activeFreeze = (DATA.tracks.freeze_intervals || []).find(f => currentTimeMs >= f.start_ms && currentTimeMs <= f.end_ms);
    const activeNack = (DATA.nack_zones || []).find(n => currentTimeMs >= n.start_ms && currentTimeMs <= n.end_ms);
    const activeToast = (DATA.tracks.hazard_intervals || []).find(h => h.kind === 'toast' && currentTimeMs >= h.start_ms && currentTimeMs <= h.end_ms);

    if (freezeBorderOverlay) freezeBorderOverlay.setAttribute('opacity', activeFreeze ? '0.85' : '0');
    if (nackBorderOverlay) nackBorderOverlay.setAttribute('opacity', activeNack ? '0.9' : '0');

    nackZoneEls.forEach(nz => {{
      const inside = currentTimeMs >= nz.data.start_ms && currentTimeMs <= nz.data.end_ms;
      nz.rect.setAttribute('fill', inside ? 'rgba(168,85,247,0.30)' : 'rgba(168,85,247,0.10)');
      nz.el.setAttribute('opacity', currentTimeMs >= nz.data.start_ms ? '1' : '0.35');
    }});

    // Live State Pills
    const pills = [];
    pills.push(`<span class="state-pill ${{activeFreeze ? 'active-freeze' : ''}}">${{activeFreeze ? 'CLOCK FROZEN (' + esc(activeFreeze.reason) + ')' : 'CLOCK: RUNNING'}}</span>`);
    if (activeNack) {{
      pills.push(`<span class="state-pill active-nack">NACK HUMAN TAKEOVER ACTIVE</span>`);
    }}
    if (activeToast) {{
      pills.push(`<span class="state-pill active-toast">TOAST: ${{esc(activeToast.code || activeToast.title)}}</span>`);
    }}
    document.getElementById('liveStatePills').innerHTML = pills.join('');

    // Spoken audio words up to t_ms
    const wordsHtml = (DATA.tracks.audio_words || []).map(w => {{
      let cls = 'word-future';
      if (currentTimeMs >= w.start_ms && currentTimeMs <= w.end_ms + 90) cls = 'word-now';
      else if (currentTimeMs > w.end_ms + 90) cls = 'word-spoken';
      const chatCls = w.chatter ? 'word-chatter' : '';
      return `<span class="word-chip ${{cls}} ${{chatCls}}" title="${{w.start_ms.toFixed(0)}}ms">${{esc(w.word)}}</span>`;
    }}).join('');
    const activeInterrupts = (DATA.tracks.audio_markers || []).filter(
      m => m.event_type === 'audio_interrupt' && m.t_ms <= currentTimeMs
    );
    const bargeHtml = activeInterrupts.map(m =>
      `<div class="barge-banner">&#9888; BARGE-IN @ ${{m.t_ms.toFixed(0)}}ms: ${{esc(m.text)}} (aborted: ${{esc((m.aborted_targets || []).join(', '))}})</div>`
    ).join('');
    document.getElementById('transcriptBox').innerHTML = (wordsHtml || '<span style="color:var(--muted);">No word-level audio events.</span>') + bargeHtml;

    // Active triggers up to t_ms
    const firedTrigs = (DATA.tracks.trigger_markers || []).filter(
      tm => tm.event_type === 'trigger_fired' && tm.t_ms <= currentTimeMs
    );
    document.getElementById('activeTriggersBox').innerHTML = firedTrigs.length > 0
      ? `<div style="font-family:var(--mono);font-size:11px;color:#fde047;">Active Triggers (&le; t_ms): ` +
        firedTrigs.map(t => `<span class="badge" style="background:rgba(234,179,8,0.16);border-color:rgba(234,179,8,0.45);color:#fef08a;margin:2px;">${{esc(t.trigger_id)}} @ ${{t.t_ms.toFixed(0)}}ms</span>`).join('') +
        `</div>`
      : '';

    // Timeline Playhead position
    const laneEl = document.getElementById('laneAudio');
    const containerEl = document.getElementById('tracksContainer');
    if (laneEl && containerEl) {{
      const laneRect = laneEl.getBoundingClientRect();
      const contRect = containerEl.getBoundingClientRect();
      const xOffset = (laneRect.left - contRect.left) + (currentTimeMs / DURATION) * laneRect.width;
      document.getElementById('tlPlayhead').style.left = xOffset + 'px';
    }}

    // Event count & active row highlight
    const pastCount = (DATA.events || []).filter(e => e.t_ms <= currentTimeMs + 0.01).length;
    document.getElementById('activeEventCount').textContent = `${{pastCount}} / ${{(DATA.events || []).length}} events`;
  }}

  // Playback Animation Loop
  function tickRaf(ts) {{
    if (!isPlaying) return;
    if (lastRafTs !== null) {{
      const dt = (ts - lastRafTs) * playbackSpeed;
      if (currentTimeMs + dt >= DURATION) {{
        setTimeMs(DURATION);
        pausePlayback();
        return;
      }}
      setTimeMs(currentTimeMs + dt);
    }}
    lastRafTs = ts;
    requestAnimationFrame(tickRaf);
  }}

  function startPlayback() {{
    if (currentTimeMs >= DURATION - 1) setTimeMs(0);
    isPlaying = true;
    lastRafTs = null;
    document.getElementById('btnPlayPause').innerHTML = '&#10074;&#10074; Pause';
    requestAnimationFrame(tickRaf);
  }}

  function pausePlayback() {{
    isPlaying = false;
    lastRafTs = null;
    document.getElementById('btnPlayPause').innerHTML = '&#9654; Play';
  }}

  // Wire Controls
  function initControls() {{
    const slider = document.getElementById('timeSlider');
    slider.max = String(Math.ceil(DURATION));
    slider.value = String(Math.ceil(DURATION));
    slider.addEventListener('input', () => {{
      pausePlayback();
      setTimeMs(Number(slider.value));
    }});

    document.getElementById('btnPlayPause').addEventListener('click', () => {{
      if (isPlaying) pausePlayback(); else startPlayback();
    }});
    document.getElementById('btnReset').addEventListener('click', () => {{
      pausePlayback();
      setTimeMs(0);
    }});
    document.getElementById('btnStepBack').addEventListener('click', () => {{
      pausePlayback();
      setTimeMs(currentTimeMs - 25);
    }});
    document.getElementById('btnStepFwd').addEventListener('click', () => {{
      pausePlayback();
      setTimeMs(currentTimeMs + 25);
    }});

    document.querySelectorAll('.speed-btn').forEach(btn => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('.speed-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        playbackSpeed = Number(btn.getAttribute('data-speed')) || 1.0;
      }});
    }});

    document.getElementById('tapeSearch').addEventListener('input', renderEventTable);
    document.querySelectorAll('.src-filter').forEach(btn => {{
      btn.addEventListener('click', () => {{
        document.querySelectorAll('.src-filter').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        activeSourceFilter = btn.getAttribute('data-src');
        renderEventTable();
      }});
    }});
    const btnAnom = document.getElementById('btnAnomaliesOnly');
    btnAnom.addEventListener('click', () => {{
      anomaliesOnly = !anomaliesOnly;
      btnAnom.classList.toggle('active', anomaliesOnly);
      renderEventTable();
    }});

    window.addEventListener('keydown', (ev) => {{
      if (ev.target && ev.target.tagName === 'INPUT') return;
      if (ev.code === 'Space') {{
        ev.preventDefault();
        if (isPlaying) pausePlayback(); else startPlayback();
      }} else if (ev.code === 'ArrowLeft') {{
        pausePlayback();
        setTimeMs(currentTimeMs - (ev.shiftKey ? 100 : 15));
      }} else if (ev.code === 'ArrowRight') {{
        pausePlayback();
        setTimeMs(currentTimeMs + (ev.shiftKey ? 100 : 15));
      }}
    }});

    window.addEventListener('resize', () => setTimeMs(currentTimeMs));
  }}

  renderHeader();
  buildSpatialCanvas();
  buildTimelineTracks();
  renderPanels();
  renderEventTable();
  initControls();
  setTimeMs(DURATION);
}})();
</script>
</body>
</html>
"""


def generate_episode_replay_html(
    run_dir: Path,
    output_path: Path | None = None,
) -> Path:
    """Load episode artifacts from `run_dir` and generate a standalone interactive HTML5 replay file."""
    run_dir = Path(run_dir)
    if not run_dir.exists():
        raise FileNotFoundError(f"Episode run directory does not exist: {run_dir}")

    tape_path = run_dir / "event_tape.jsonl"
    grade_path = run_dir / "grade_result.json"
    db_path = run_dir / "final_db_state.json"

    events = EventTapeRecorder.load_jsonl(tape_path)
    grade: GradeResult | None = None
    if grade_path.exists():
        grade = GradeResult.model_validate_json(grade_path.read_text(encoding="utf-8"))

    final_db_state: dict[str, Any] = {}
    if db_path.exists():
        final_db_state = json.loads(db_path.read_text(encoding="utf-8"))

    html_content = render_episode_replay_html_string(
        events=events,
        grade=grade,
        final_db_state=final_db_state,
        run_name=run_dir.name,
    )

    out_path = Path(output_path) if output_path is not None else (run_dir / "replay.html")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_content, encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate standalone HTML5 millisecond replay inspector for a LiveOS-Bench run directory."
    )
    parser.add_argument("run_dir", type=Path, help="Path to episode run directory")
    parser.add_argument("--out", type=Path, default=None, help="Optional output HTML path (default: <run_dir>/replay.html)")
    args = parser.parse_args(argv)
    out = generate_episode_replay_html(args.run_dir, output_path=args.out)
    print(f"Generated interactive replay: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
