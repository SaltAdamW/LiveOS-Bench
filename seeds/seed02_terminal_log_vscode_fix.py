"""Seed 02: Live Terminal Log Traceback Intercept & VS Code Hotfix Rerun.

OSWorld lineage: `multi_apps/f918266a`, `multi_apps/2373b66a`.
Real-time physics: Left Terminal streams live service logs at ~8 lines/sec.
A randomized bug traceback erupts at t_err in [2.2s, 4.2s] and corrupts output
batches every 900ms until SIGINT (Ctrl+C). Agent must interrupt before >=2
corrupted batches, locate the exact dense 19px line in VS Code, patch it, save,
and rerun cleanly.
"""

from __future__ import annotations

import random

from core.lisp_machine import ConditionHookSpec, MilestoneSpec, PenaltySpec
from seeds.base import ProceduralSeedTask, SeedInstance, derive_layout_config

_BUG_TEMPLATES = [
    {
        "error": "ZeroDivisionError: batch denominator is 0",
        "filename": "calculator.py",
        "bug_line_text": "ratio = total / count  # BUG",
        "fix_token": "max(1, count)",
        "fix_line_text": "ratio = total / max(1, count)",
    },
    {
        "error": "KeyError: 'net_amount' missing in payload",
        "filename": "billing_worker.py",
        "bug_line_text": "val = row['net_amount']  # BUG",
        "fix_token": ".get('net_amount', 0)",
        "fix_line_text": "val = row.get('net_amount', 0)",
    },
    {
        "error": "ValueError: port 8080 already bound",
        "filename": "server_boot.py",
        "bug_line_text": "PORT = 8080  # BUG",
        "fix_token": "8091",
        "fix_line_text": "PORT = 8091",
    },
]


class Seed02TerminalLogVscodeFix(ProceduralSeedTask):
    seed_id = "seed02_terminal_log_vscode_fix"
    title = "Terminal 实时报错日志截停 + VS Code 热修重跑"
    family = "stream_timing"
    osworld_lineage = ["multi_apps/f918266a", "multi_apps/2373b66a"]
    apps = ["terminal", "vscode"]
    timeout_sec = 60.0

    def generate_instance(self, seed: int) -> SeedInstance:
        rng = random.Random(f"{self.seed_id}:{seed}")
        layout = derive_layout_config(self.seed_id, seed, split_range=(0.42, 0.56))
        code_line_h = rng.choice([18, 19, 20, 21])
        layout.update(
            {
                "code_line_h": code_line_h,
                "term_btn_pad_left": rng.choice([0, 16, 40, 72, 104]),
                "footer_h": 40,
            }
        )

        tpl = dict(rng.choice(_BUG_TEMPLATES))
        err_sec = round(rng.uniform(2.2, 4.0), 1)
        total_lines = rng.randint(24, 30)
        bug_line_no = rng.randint(6, total_lines - 4)

        code_lines: list[str] = []
        for idx in range(1, total_lines + 1):
            if idx == 1:
                code_lines.append(f"# {tpl['filename']} - live batch processor")
            elif idx == 2:
                code_lines.append("import math, sys, time")
            elif idx == bug_line_no:
                code_lines.append(f"    {tpl['bug_line_text']}")
            elif idx % 4 == 0:
                code_lines.append(f"    batch_ok += process_chunk_{idx}(payload)")
            else:
                code_lines.append(f"    stage_{idx} = normalize_metric(idx={idx})")

        instruction = (
            f"盯着左边 Terminal 里的实时日志，一看到报错就立刻按 Ctrl+C 停掉避免写脏数据，"
            f"再去右边 VS Code 里的 {tpl['filename']} 修好那行问题代码、保存并重新运行。"
        )

        app_state = {
            "seed_id": self.seed_id,
            "kind": "terminal_vscode",
            "layout": layout,
            "filename": tpl["filename"],
            "error_text": tpl["error"],
            "err_sec": err_sec,
            "corrupt_interval_ms": 900,
            "max_clean_corruptions": 1,
            "bug_line_no": bug_line_no,
            "bug_line_text": tpl["bug_line_text"],
            "fix_token": tpl["fix_token"],
            "fix_line_text": tpl["fix_line_text"],
            "code_lines": code_lines,
            "process_running": True,
            "interrupted": False,
            "error_seen": False,
            "corrupted_batches": 0,
            "edited_line_no": None,
            "file_patched": False,
            "file_saved": False,
            "rerun_passed": False,
        }

        world_state = {
            "terminal": {
                "running": True,
                "error_emitted": False,
                "interrupted": False,
                "corrupted_batches": 0,
                "rerun_passed": False,
                "elapsed_since_err_ms": 0.0,
            },
            "vscode": {
                "filename": tpl["filename"],
                "bug_line_no": bug_line_no,
                "edited_line_no": None,
                "patched": False,
                "saved": False,
            },
        }

        milestones = [
            MilestoneSpec(
                id="m_sigint_clean",
                weight=0.35,
                predicate=[
                    "and",
                    ["==", ["get", "terminal.interrupted"], True],
                    ["<=", ["get", "terminal.corrupted_batches"], 1],
                ],
                description="Send Ctrl+C SIGINT after error appears before >=2 corrupt writes",
            ),
            MilestoneSpec(
                id="m_patch_bug_line",
                weight=0.25,
                predicate=["==", ["get", "vscode.patched"], True],
                description=f"Edit line {bug_line_no} with valid fix token",
            ),
            MilestoneSpec(
                id="m_save_file",
                weight=0.15,
                predicate=["==", ["get", "vscode.saved"], True],
                description="Save patched file in VS Code",
            ),
            MilestoneSpec(
                id="m_rerun_clean",
                weight=0.25,
                predicate=["==", ["get", "terminal.rerun_passed"], True],
                description="Rerun script cleanly in Terminal",
            ),
        ]

        penalties = [
            PenaltySpec(
                id="p_corrupt_overflow",
                penalty=0.30,
                when_sexpr=[">=", ["get", "terminal.corrupted_batches"], 2],
                failure_code="LOG_CORRUPTION_OVERSHOOT",
                once=True,
                description="Failed to interrupt streaming error before data corruption",
            ),
            PenaltySpec(
                id="p_wrong_code_line",
                penalty=0.15,
                when_sexpr=[
                    "and",
                    ["!=", ["get", "vscode.edited_line_no"], None],
                    ["!=", ["get", "vscode.edited_line_no"], bug_line_no],
                ],
                failure_code="DENSE_LINE_GROUNDING_MISS",
                once=True,
            ),
        ]

        hooks = [
            ConditionHookSpec(
                id="hook_err_voice_alert",
                when_sexpr=["==", ["get", "terminal.error_emitted"], True],
                effects=[
                    {
                        "type": "play_audio",
                        "text": "报错刷出来了，快停掉！",
                        "is_interrupt": True,
                        "chatter": False,
                    }
                ],
                once=True,
            )
        ]

        return SeedInstance(
            seed_id=self.seed_id,
            seed=seed,
            task_instance_id=f"{self.seed_id}__s{seed}",
            title=self.title,
            family=self.family,
            osworld_lineage=list(self.osworld_lineage),
            apps=list(self.apps),
            timeout_sec=self.timeout_sec,
            initial_instruction_text=instruction,
            initial_cursor=(250.0, 500.0),
            app_state=app_state,
            initial_world_state=world_state,
            milestones=milestones,
            penalties=penalties,
            hooks=hooks,
            oracle_plan={
                "err_sec": err_sec,
                "bug_line_no": bug_line_no,
                "fix_token": tpl["fix_token"],
                "filename": tpl["filename"],
            },
            metadata={"err_sec": err_sec, "bug_line_no": bug_line_no, "filename": tpl["filename"]},
        )
