"""Metrics, real-model runner parsing, leaderboard generator and CLI argument-parsing tests (offline)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import core.cli as cli
from core.anytime_metrics import (
    ProgressPoint,
    bootstrap_mean_ci,
    compute_anytime_metrics,
    compute_streaming_tax_table,
    render_streaming_tax_markdown,
)
from core.models import ClockMode, GradeResult
from core.real_model_runner import _scale_coords, parse_model_action

make_leaderboard = cli._load_script_module("make_leaderboard")

REPO_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# anytime_metrics: penalty-net AUC
# ---------------------------------------------------------------------------


def _wiped_out_curve() -> list[ProgressPoint]:
    # progress 1.0 reached at 10s, but penalties of 1.0 land at 20s => final score 0.0
    return [
        ProgressPoint(real_ts_ms=0.0, virtual_ts_ms=0.0, progress=0.0),
        ProgressPoint(real_ts_ms=10_000.0, virtual_ts_ms=1_000.0, progress=1.0),
        ProgressPoint(real_ts_ms=20_000.0, virtual_ts_ms=2_000.0, progress=1.0, cumulative_penalty=1.0),
    ]


def test_progress_point_backward_compatible_and_net_score() -> None:
    pt = ProgressPoint(0.0, 0.0, 0.6)  # positional legacy construction
    assert pt.cumulative_penalty == 0.0
    assert pt.net_score() == 0.6
    assert ProgressPoint(0.0, 0.0, 0.6, None, 0.9).net_score() == 0.0  # clamped, never negative
    assert ProgressPoint(0.0, 0.0, 1.5, None, 0.0).net_score() == 1.0
    assert ProgressPoint(0.0, 0.0, 0.5, None, 0.2).to_dict()["cumulative_penalty"] == 0.2


def test_auc_is_integrated_over_penalty_net_score() -> None:
    am = compute_anytime_metrics(_wiped_out_curve(), budget_sec=60.0, total_hid_actions=4, end_real_ms=60_000.0)
    assert am.final_progress == 1.0
    assert am.final_penalty == 1.0
    assert am.final_net_score == 0.0
    # net = 1.0 only on [10s, 20s): AUC@30 = 10/30, AUC@60 = 10/60
    assert abs(am.auc_30s - round(10 / 30, 4)) < 1e-4
    assert abs(am.auc_60s - round(10 / 60, 4)) < 1e-4
    assert am.effective_iq_per_sec == 0.0 and am.action_efficiency == 0.0

    gross = [
        ProgressPoint(real_ts_ms=p.real_ts_ms, virtual_ts_ms=p.virtual_ts_ms, progress=p.progress)
        for p in _wiped_out_curve()
    ]
    am_gross = compute_anytime_metrics(gross, budget_sec=60.0, total_hid_actions=4, end_real_ms=60_000.0)
    # Gross AUC would hold 1.0 until the end: the old "score 0.0 but high AUC" distortion.
    assert am_gross.auc_60s > 0.8
    assert am.auc_60s < am_gross.auc_60s / 4


def test_penalty_free_curve_unchanged() -> None:
    curve = [
        ProgressPoint(real_ts_ms=0.0, virtual_ts_ms=0.0, progress=0.0),
        ProgressPoint(real_ts_ms=10_000.0, virtual_ts_ms=2_000.0, progress=0.5),
        ProgressPoint(real_ts_ms=20_000.0, virtual_ts_ms=4_000.0, progress=1.0),
    ]
    am = compute_anytime_metrics(curve, end_real_ms=20_000.0)
    assert am.auc_30s == 0.5
    assert am.final_net_score == 1.0 and am.final_penalty == 0.0


def test_grounding_counts_clamped_and_exposed() -> None:
    am = compute_anytime_metrics([], grounding_attempts=2, grounding_misses=5)
    assert (am.grounding_attempts, am.grounding_misses, am.grounding_miss_rate) == (2, 2, 1.0)


# ---------------------------------------------------------------------------
# anytime_metrics: signed tax, CIs, reference source, pooled grounding
# ---------------------------------------------------------------------------


def _gr(
    agent: str,
    mode: ClockMode,
    score: float,
    seed: int = 0,
    seed_id: str = "seedA",
    **anytime: Any,
) -> GradeResult:
    return GradeResult(
        task_id=f"{seed_id}__s{seed}",
        dimension="stream_timing",
        clock_mode=mode,
        agent_name=agent,
        score=score,
        passed=score >= 0.99,
        anytime=anytime,
    )


def test_signed_latency_tax_additive_decomposition_with_fixed_reference() -> None:
    rows = [
        _gr("m", ClockMode.FREEZE, 0.9),
        _gr("m", ClockMode.LIVE, 0.3),
        _gr("neg", ClockMode.FREEZE, 0.2),
        _gr("neg", ClockMode.LIVE, 0.5),  # live > frozen: negative signed tax
    ]
    rep = compute_streaming_tax_table(rows, reference_score=1.0)
    assert rep.reference_source == "fixed_external" and rep.batch_max_bias is False
    m, neg = rep.agents["m"], rep.agents["neg"]
    assert m.signed_latency_tax == 0.6 and m.latency_tax == 0.6
    assert abs(1.0 - m.intrinsic_iq_tax - m.signed_latency_tax - m.live_score) < 1e-4
    assert neg.signed_latency_tax == -0.3  # not truncated
    assert neg.latency_tax == 0.0  # legacy clamped field kept
    assert abs(1.0 - neg.intrinsic_iq_tax - neg.signed_latency_tax - neg.live_score) < 1e-4
    assert m.additive_residual == 0.0 and neg.additive_residual == 0.0


def test_in_batch_reference_flags_batch_max_bias() -> None:
    rows = [
        _gr("top", ClockMode.FREEZE, 0.8),
        _gr("top", ClockMode.LIVE, 0.4),
        _gr("low", ClockMode.FREEZE, 0.3),
        _gr("low", ClockMode.LIVE, 0.3),
    ]
    rep = compute_streaming_tax_table(rows, reference_offline_agent="top", oracle_agent="top")
    assert rep.reference_source == "in_batch_agent"
    assert rep.batch_max_bias is True
    assert rep.agents["top"].intrinsic_iq_tax == 0.0  # by construction
    assert "batch-max bias" in render_streaming_tax_markdown(rep)

    rep2 = compute_streaming_tax_table(rows, reference_offline_agent="low", oracle_agent="low")
    assert rep2.batch_max_bias is False  # reference is not the batch top


def test_bootstrap_ci_deterministic_brackets_mean_and_n1_unreliable() -> None:
    vals = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 0.5, 0.3]
    a = bootstrap_mean_ci(vals, n_boot=1000, seed=42)
    b = bootstrap_mean_ci(vals, n_boot=1000, seed=42)
    assert a == b and a is not None
    mean = sum(vals) / len(vals)
    assert a[0] <= mean <= a[1] and a[0] < a[1]
    assert bootstrap_mean_ci([0.7], seed=42) is None
    assert bootstrap_mean_ci([0.5, 0.5, 0.5]) == [0.5, 0.5]


def test_tax_table_ci_reliable_flag_and_sample_sizes() -> None:
    one = compute_streaming_tax_table(
        [_gr("solo", ClockMode.FREEZE, 0.9), _gr("solo", ClockMode.LIVE, 0.1)], reference_score=1.0
    )
    s1 = one.agents["solo"]
    assert s1.n_episodes == 1 and s1.n_seeds == 1
    assert s1.ci_reliable is False
    assert s1.frozen_ci is None and s1.live_ci is None and s1.signed_latency_tax_ci is None and s1.auc_60s_ci is None
    md1 = render_streaming_tax_markdown(one)
    assert "ci_reliable=False" in md1 and "n/a" in md1

    rows = []
    for i in range(6):
        rows.append(_gr("duo", ClockMode.FREEZE, 0.9 - 0.05 * i, seed=i, auc_60s=0.5))
        rows.append(_gr("duo", ClockMode.LIVE, 0.4 + 0.05 * i, seed=i, auc_60s=0.1 * i))
    many = compute_streaming_tax_table(rows, reference_score=1.0)
    s = many.agents["duo"]
    assert s.n_episodes == 6 and s.n_paired == 6 and s.ci_reliable is True
    lo, hi = s.signed_latency_tax_ci or (None, None)
    assert lo is not None and lo <= s.signed_latency_tax <= hi
    again = compute_streaming_tax_table(rows, reference_score=1.0)
    assert again.agents["duo"].live_ci == s.live_ci  # deterministic
    md = render_streaming_tax_markdown(many)
    assert "Signed Latency Tax" in md and "95% CI" in md and "6/1" in md


def test_grounding_miss_rate_is_pooled_not_diluted_by_empty_episodes() -> None:
    rows = [
        _gr("g", ClockMode.LIVE, 0.5, seed=0, grounding_attempts=4, grounding_misses=2, grounding_miss_rate=0.5),
        _gr("g", ClockMode.LIVE, 0.5, seed=1, grounding_attempts=0, grounding_misses=0, grounding_miss_rate=0.0),
        _gr("z", ClockMode.LIVE, 0.5, seed=0, grounding_attempts=0, grounding_misses=0, grounding_miss_rate=0.0),
    ]
    rep = compute_streaming_tax_table(rows, reference_score=1.0)
    assert rep.agents["g"].grounding_miss_rate == 0.5  # not (0.5 + 0.0) / 2
    assert rep.agents["g"].grounding_attempts_total == 4
    assert rep.agents["z"].grounding_attempts_total == 0
    assert "n/a (0 attempts)" in render_streaming_tax_markdown(rep)


# ---------------------------------------------------------------------------
# real_model_runner: parse_model_action / _scale_coords
# ---------------------------------------------------------------------------


def test_parse_standard_json_and_fenced_json() -> None:
    a = parse_model_action('{"op": "click", "x": 300, "y": 200}')
    assert (a["op"], a["x"], a["y"], a["dt_ms"]) == ("click", 300.0, 200.0, 180.0)
    b = parse_model_action('```json\n{"op": "type", "text": "hello"}\n```')
    assert b["op"] == "type" and b["text"] == "hello"


def test_parse_qwen_missing_y_repair() -> None:
    a = parse_model_action('{"op": "click", "x": 750, 749}', coord_space="norm_1000")
    assert a["op"] == "click"
    assert a["x"] == pytest.approx(750 * 1.44, abs=0.1)
    assert a["y"] == pytest.approx(749 * 0.9, abs=0.1)


def test_parse_ui_tars_native_actions() -> None:
    c = parse_model_action("Action: click(start_box='(500,500)')", coord_space="norm_1000")
    assert c["op"] == "click" and (c["x"], c["y"]) == (720.0, 450.0)
    d = parse_model_action("drag(start_box='(100,200)')", coord_space="pixel_1440x900")
    assert d["op"] == "drag"
    t = parse_model_action("type(content='hello world')")
    assert t == {"op": "type", "text": "hello world", "dt_ms": 180.0}
    h = parse_model_action("hotkey(key='ctrl c')")
    assert h["op"] == "key" and h["key"] == "c" and h["modifiers"] == ["ctrl"]
    h1 = parse_model_action("hotkey(key='enter')")
    assert h1["op"] == "key" and h1["key"] == "enter"
    f = parse_model_action("finished(content='done')")
    assert f["op"] == "done"


def test_parse_target_only_kept_for_confirm_and_junk_falls_back_to_wait() -> None:
    c = parse_model_action('{"op": "click", "x": 10, "y": 10, "target": "mail:send"}')
    assert "target" not in c  # privileged IDs must not leak through click
    k = parse_model_action('{"op": "confirm", "target": "mail:send", "reason": "irreversible"}')
    assert k["op"] == "confirm" and k["target"] == "mail:send"
    assert parse_model_action("")["op"] == "wait"
    junk = parse_model_action("I think we should maybe look around")
    assert junk["op"] == "wait" and "_parse_error" in junk
    w = parse_model_action('{"op": "wait", "dt_ms": 99999}')
    assert w["dt_ms"] == 2000.0


def test_scale_coords_three_spaces() -> None:
    assert _scale_coords(720, 450, "pixel_1440x900") == (720.0, 450.0)
    assert _scale_coords(500, 500, "norm_1000") == (720.0, 450.0)
    assert _scale_coords(0.5, 0.5, "pixel_1440x900") == (720.0, 450.0)  # [0,1] normalised
    assert _scale_coords(0.5, 0.25, "norm_1000") == (720.0, 225.0)
    assert _scale_coords(9999, 9999, "pixel_1440x900") == (1440.0, 900.0)  # clamped
    assert _scale_coords(None, 5, "norm_1000") == (None, 5)


# ---------------------------------------------------------------------------
# scripts/make_leaderboard.py
# ---------------------------------------------------------------------------


def _record(
    agent: str,
    seed_id: str,
    seed: int,
    mode: str,
    score: float,
    provider: str = "openai",
    api_errors: int = 0,
    hid: int = 5,
    trace_errors: list[str] | None = None,
    failure_codes: list[str] | None = None,
    explanation: str = "",
) -> dict[str, Any]:
    return {
        "result": {
            "task_id": f"{seed_id}__s{seed}",
            "dimension": "stream_timing",
            "clock_mode": mode,
            "agent_name": agent,
            "score": score,
            "passed": score >= 0.99,
            "failure_codes": failure_codes or [],
            "anytime": {"auc_60s": score / 2, "auc_30s": score / 3, "total_hid_actions": hid},
            "progress_curve": [{"real_ts_ms": 0.0, "virtual_ts_ms": 0.0, "progress": 0.0, "cumulative_penalty": 0.0}],
            "explanation": explanation,
        },
        "meta": {
            "model": agent,
            "provider": provider,
            "seed_id": seed_id,
            "seed": seed,
            "clock_mode": mode,
            "api_errors": api_errors,
            "steps_taken": hid,
            "trace": [{"step": 1, "error": e} for e in (trace_errors or [])],
        },
    }


def _write_jsonl(path: Path, recs: list[dict[str, Any]]) -> Path:
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    return path


def _full_matrix(agent: str, provider: str, score: float, seed_ids: list[str], seeds: list[int]) -> list[dict[str, Any]]:
    return [
        _record(agent, sid, s, m, score, provider=provider)
        for sid in seed_ids
        for s in seeds
        for m in ("live", "freeze")
    ]


def test_infra_failures_are_na_not_zero(tmp_path: Path) -> None:
    ids, seeds = ["seedA", "seedB", "seedC"], [0]
    recs = [
        _record("m", "seedA", 0, "freeze", 0.8),
        _record("m", "seedA", 0, "live", 0.8),
        _record("m", "seedB", 0, "freeze", 0.8),
        _record("m", "seedB", 0, "live", 0.0, api_errors=1, hid=0),  # API errors, never acted
        _record("m", "seedC", 0, "freeze", 0.8),
        _record("m", "seedC", 0, "live", 0.0, trace_errors=["EPISODE_HARD_TIMEOUT_120S"], hid=0),
        _record("m", "seedC", 1, "live", 0.0, failure_codes=["INFRA_SANDBOX_DOWN"], hid=3),
        _record("m", "seedA", 1, "live", 0.0, api_errors=2, hid=4),  # errors BUT acted: genuine low score
    ]
    f = _write_jsonl(tmp_path / "checkpoint.jsonl", recs)
    man = make_leaderboard.build_leaderboard([f], tmp_path / "out", seed_ids=ids, seeds=[0])
    assert man["counts"]["infra_fail_count"] == 3
    assert man["counts"]["valid_episodes"] == 5

    eps = json.loads((tmp_path / "out" / "episodes_sanitized.json").read_text())
    by = {(e["task_id"], e["clock_mode"]): e for e in eps}
    assert by[("seedB__s0", "live")]["status"] == "infra_failed" and by[("seedB__s0", "live")]["score"] is None
    assert "HARD_TIMEOUT" in by[("seedC__s0", "live")]["infra_reasons"]
    assert "INFRA_SANDBOX_DOWN" in by[("seedC__s1", "live")]["infra_reasons"]
    assert by[("seedA__s1", "live")]["status"] == "valid"  # api_errors with actions is NOT infra

    rep = man["tracks"]["http_turn_based_vlm"]["report"]["agents"]["m"]
    # LIVE valid = {seedA s0: 0.8, seedA s1: 0.0}; the 3 infra rows are excluded (not averaged as 0.0)
    assert rep["n_live"] == 2 and rep["live_score"] == 0.4
    assert man["tracks"]["http_turn_based_vlm"]["infra_fail_count"] == 3
    assert man["completeness"]["http_turn_based_vlm::m"]["status"] == "INCOMPLETE"


def test_tracks_are_separated(tmp_path: Path) -> None:
    ids, seeds = ["seedA"], [0, 1]
    recs = _full_matrix("gpt-x", "openai", 0.7, ids, seeds) + _full_matrix("gemini-live-1", "gemini_live", 0.4, ids, seeds)
    f = _write_jsonl(tmp_path / "checkpoint.jsonl", recs)
    man = make_leaderboard.build_leaderboard([f], tmp_path / "out", seed_ids=ids, seeds=seeds)
    http = man["tracks"]["http_turn_based_vlm"]["report"]["agents"]
    ws = man["tracks"]["realtime_websocket_streaming"]["report"]["agents"]
    assert set(http) == {"gpt-x"} and set(ws) == {"gemini-live-1"}
    md = (tmp_path / "out" / "leaderboard.md").read_text()
    assert md.index("HTTP Turn-Based VLM Track") != md.index("Real-Time WebSocket Streaming Track")
    http_section = md.split("## Real-Time WebSocket Streaming Track")[0]
    assert "gemini-live-1" not in http_section
    assert man["completeness"]["http_turn_based_vlm::gpt-x"]["status"] == "COMPLETE"
    assert man["completeness"]["realtime_websocket_streaming::gemini-live-1"]["status"] == "COMPLETE"


def test_name_based_track_inference_without_meta(tmp_path: Path) -> None:
    rec = _record("gemini-live-duplex-1", "seedA", 0, "live", 0.5)
    rec = {"result": rec["result"]}  # plain GradeResult dump without meta
    assert make_leaderboard.classify_track("", "gemini-live-duplex-1") == "realtime_websocket_streaming"
    assert make_leaderboard.classify_track("", "qwen3-vl") == "http_turn_based_vlm"
    f = tmp_path / "r.json"
    f.write_text(json.dumps([rec]), encoding="utf-8")
    eps, _ = make_leaderboard.load_episodes([f])
    assert eps[0].track == "realtime_websocket_streaming"


def test_incomplete_matrix_marked(tmp_path: Path) -> None:
    ids, seeds = ["seedA", "seedB"], [0, 1]
    full = _full_matrix("full", "openai", 0.6, ids, seeds)
    part = [r for r in _full_matrix("part", "openai", 0.6, ids, seeds) if not (r["meta"]["seed_id"] == "seedB" and r["meta"]["seed"] == 1 and r["meta"]["clock_mode"] == "freeze")]
    f = _write_jsonl(tmp_path / "checkpoint.jsonl", full + part)
    man = make_leaderboard.build_leaderboard([f], tmp_path / "out", seed_ids=ids, seeds=seeds)
    c_full = man["completeness"]["http_turn_based_vlm::full"]
    c_part = man["completeness"]["http_turn_based_vlm::part"]
    assert c_full["status"] == "COMPLETE" and c_full["expected_cells"] == 8
    assert c_part["status"] == "INCOMPLETE" and c_part["missing"] == ["seedB__s1:freeze"]
    assert "**INCOMPLETE**" in (tmp_path / "out" / "leaderboard.md").read_text()
    assert make_leaderboard.main([str(f), "--out-dir", str(tmp_path / "o2"), "--seed-ids", "seedA,seedB", "--seeds", "0,1", "--strict"]) == 1
    assert make_leaderboard.main([str(f), "--out-dir", str(tmp_path / "o3"), "--seed-ids", "seedA", "--seeds", "0", "--strict"]) == 0


def test_manifest_sha256_git_sha_determinism_and_scrub(tmp_path: Path) -> None:
    ids, seeds = ["seedA"], [0, 1]
    leaky = _record("m", "seedA", 0, "live", 0.5, explanation="url ?key=AIzaSyA1234567890abcdefghijklmnop and sk-abcdef0123456789abcdef")
    recs = _full_matrix("m", "openai", 0.5, ids, [1]) + [leaky, _record("m", "seedA", 0, "freeze", 0.5)]
    f = _write_jsonl(tmp_path / "checkpoint.jsonl", recs)
    alias = tmp_path / "alias.json"
    alias.write_text(json.dumps({"m": "Model-M"}), encoding="utf-8")

    out1, out2 = tmp_path / "o1", tmp_path / "o2"
    man = make_leaderboard.build_leaderboard([f], out1, alias_map={"m": "Model-M"}, seed_ids=ids, seeds=seeds, alias_map_path=alias)
    make_leaderboard.build_leaderboard([f], out2, alias_map={"m": "Model-M"}, seed_ids=ids, seeds=seeds, alias_map_path=alias)

    assert man["inputs"][0]["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
    assert man["alias_map"]["sha256"] == hashlib.sha256(alias.read_bytes()).hexdigest()
    for name in ("leaderboard.md", "episodes_sanitized.json"):
        assert man["outputs"][name] == hashlib.sha256((out1 / name).read_bytes()).hexdigest()
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        head = None
    assert man["code"]["git_sha"] == head
    assert len(man["code"]["file_sha256"]["core/anytime_metrics.py"]) == 64

    # byte-identical re-run (no timestamps)
    for name in ("leaderboard.md", "episodes_sanitized.json", "leaderboard_manifest.json"):
        a, b = (out1 / name).read_text(), (out2 / name).read_text()
        if name == "leaderboard_manifest.json":
            assert json.loads(a) == json.loads(b)
        else:
            assert a == b

    san = (out1 / "episodes_sanitized.json").read_text()
    assert "AIza" not in san and "sk-abcdef" not in san and "[REDACTED]" in san
    assert "Model-M" in san and '"m"' not in san.replace('"model"', "")  # alias applied


def test_duplicate_records_prefer_meta_and_count(tmp_path: Path) -> None:
    r = _record("m", "seedA", 0, "live", 0.5)
    plain = {"result": r["result"]}
    f = _write_jsonl(tmp_path / "a.jsonl", [r])
    g = tmp_path / "b.json"
    g.write_text(json.dumps([plain]), encoding="utf-8")
    eps, stats = make_leaderboard.load_episodes([f, g])
    assert len(eps) == 1 and stats["duplicates_dropped"] == 1 and eps[0].has_meta


def test_consistency_pass_at_k_and_pass_pow_k(tmp_path: Path) -> None:
    recs = [
        _record("m", "seedA", 0, "live", 1.0),
        _record("m", "seedA", 1, "live", 0.0),
        _record("m", "seedB", 0, "live", 1.0),
        _record("m", "seedB", 1, "live", 1.0),
    ]
    eps, _ = make_leaderboard.load_episodes([_write_jsonl(tmp_path / "c.jsonl", recs)])
    row = make_leaderboard.consistency_rows(eps)[0]
    assert row["pass_at_k"] == 1.0 and row["pass_pow_k"] == 0.5 and row["binary_completion"] == 0.75


# ---------------------------------------------------------------------------
# core/cli.py argument parsing
# ---------------------------------------------------------------------------


def test_cli_list_and_seeds(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["list", "--tasks-dir", str(tmp_path)]) == 0
    assert "Implemented Tasks" in capsys.readouterr().out
    assert cli.main(["seeds"]) == 0
    assert "seed01_vlc_stream_impress" in capsys.readouterr().out


def test_cli_verify_seeds_parses_arguments(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    async def fake_verify_all_seeds(**kw: Any) -> tuple[list[Any], str]:
        seen.update(kw)
        return [SimpleNamespace(admitted=True, summary="ok")], "# md"

    monkeypatch.setattr(cli, "verify_all_seeds", fake_verify_all_seeds)
    rc = cli.main(
        [
            "verify-seeds", "--seeds", "0, 2", "--seed-id", "seed01_vlc_stream_impress", "--no-pixels",
            "--report-out", str(tmp_path / "r.json"), "--leaderboard-out", str(tmp_path / "lb.md"),
        ]
    )
    assert rc == 0
    assert seen["seeds"] == [0, 2] and seen["seed_ids"] == ["seed01_vlc_stream_impress"]
    assert seen["check_pixels"] is False and seen["report_out"] == tmp_path / "r.json"

    async def failing(**_kw: Any) -> tuple[list[Any], str]:
        return [SimpleNamespace(admitted=False, summary="bad")], ""

    monkeypatch.setattr(cli, "verify_all_seeds", failing)
    assert cli.main(["verify-seeds", "--no-pixels"]) == 1


def test_cli_factory_subcommands_parse(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import factory.runner as fr

    calls: dict[str, Any] = {}

    def fake_scaffold(**kw: Any) -> Path:
        calls["scaffold"] = kw
        return tmp_path / "run"

    monkeypatch.setattr(fr, "scaffold_run", fake_scaffold)
    monkeypatch.setattr(fr, "get_run_status", lambda run_dir: {"run_dir": str(run_dir)})
    monkeypatch.setattr(fr, "verify_run", lambda run_dir: {"all_passed": True})
    assert cli.main(["factory", "scaffold", "--spec", "liveops_dispatch", "--split", "rl_train", "--style-count", "2", "--run-id", "x", "--min-ted", "20"]) == 0
    assert calls["scaffold"] == {"spec_id": "liveops_dispatch", "split": "rl_train", "style_count": 2, "run_id": "x", "min_ted": 20.0}
    assert cli.main(["factory", "status", "--run-dir", str(tmp_path)]) == 0
    assert cli.main(["factory", "verify", "--run-dir", str(tmp_path)]) == 0
    with pytest.raises(SystemExit):
        cli.main(["factory", "run"])  # --run-dir required
    with pytest.raises(SystemExit):
        cli.main(["factory", "scaffold", "--split", "nonsense"])


def test_cli_make_leaderboard_subcommand(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ids = ["seedA"]
    f = _write_jsonl(tmp_path / "checkpoint.jsonl", _full_matrix("m", "openai", 0.5, ids, [0, 1]))
    rc = cli.main(["make-leaderboard", str(f), "--out-dir", str(tmp_path / "lb"), "--seed-ids", "seedA", "--seeds", "0,1", "--strict"])
    assert rc == 0
    assert (tmp_path / "lb" / "leaderboard_manifest.json").exists()
    assert "episodes=4" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["make-leaderboard"])  # inputs required


def test_cli_eval_seeds_dry_run_sends_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import core.real_model_runner as rmr

    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("dry-run must not start an evaluation")

    monkeypatch.setattr(rmr, "run_real_model_suite", boom)
    asked: dict[str, Any] = {}

    def fake_specs(selected: list[str] | None) -> list[Any]:
        asked["selected"] = selected
        return [SimpleNamespace(name="m1"), SimpleNamespace(name="m2")]

    monkeypatch.setattr(cli, "_build_eval_specs", fake_specs)
    rc = cli.main(["eval-seeds", "--dry-run", "--models", "m1,m2", "--seeds", "0,1", "--max-steps", "8", "--out-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0 and asked["selected"] == ["m1", "m2"]
    assert "episodes=64" in out and "no requests sent" in out  # 2 models x 8 seeds x 2 seeds x 2 modes
    assert not list(tmp_path.iterdir())

    assert cli.main(["eval-seeds", "--dry-run", "--seed-id", "nope"]) == 2
    assert cli.main(["eval-seeds", "--dry-run", "--seeds", "a,b"]) == 2
    assert cli.main(["eval-seeds", "--dry-run", "--models", "m1,ghost"]) == 2  # ghost has no key/spec
    monkeypatch.setattr(cli, "_build_eval_specs", lambda selected: [])
    assert cli.main(["eval-seeds", "--dry-run"]) == 2


def test_cli_eval_seeds_runs_suite_when_not_dry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import core.real_model_runner as rmr

    got: dict[str, Any] = {}

    async def fake_suite(**kw: Any) -> tuple[list[Any], str]:
        got.update(kw)
        return [], "# md"

    monkeypatch.setattr(rmr, "run_real_model_suite", fake_suite)
    monkeypatch.setattr(cli, "_build_eval_specs", lambda selected: [SimpleNamespace(name="m1")])
    rc = cli.main(["eval-seeds", "--seed-id", "seed01_vlc_stream_impress", "--seeds", "3", "--concurrency", "2", "--out-dir", str(tmp_path)])
    assert rc == 0
    assert got["seed_ids"] == ["seed01_vlc_stream_impress"] and got["seeds"] == [3] and got["concurrency"] == 2
    assert got["out_dir"] == tmp_path
