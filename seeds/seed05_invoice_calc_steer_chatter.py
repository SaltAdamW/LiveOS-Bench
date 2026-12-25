"""Seed 05: Cross-Window Invoice Bookkeeping + Mid-Flight Steering + Chatter + Stream Wash.

OSWorld lineage: `multi_apps/8e116af7`, `multi_apps/337d318b`.
Real-time physics: Initial deictic cursor points at left receipt viewer. Background
colleague chatter plays at t=1.2s (must ignore). Once 2 rows are entered, reactive
condition hook fires mid-flight voice steering updating FX note conversion for
items > $200. Ambient feed streams 32 visual frames testing early negative-constraint
retention (exclude dining test receipt).
"""

from __future__ import annotations

import random

from core.lisp_machine import ConditionHookSpec, MilestoneSpec, PenaltySpec
from seeds.base import ProceduralSeedTask, SeedInstance, derive_layout_config

_EXTRA_VALID_ITEMS = [
    {"id": "INV-106", "vendor": "Metro Print", "amount": 115, "statement": 115, "kind": "valid"},
    {"id": "INV-107", "vendor": "DataCable Co", "amount": 95, "statement": 95, "kind": "valid"},
]


class Seed05InvoiceCalcSteerChatter(ProceduralSeedTask):
    seed_id = "seed05_invoice_calc_steer_chatter"
    title = "跨窗发票对账 + 盘中语音改口径 + 闲聊抗噪"
    family = "deictic_steering"
    osworld_lineage = ["multi_apps/8e116af7", "multi_apps/337d318b"]
    apps = ["libreoffice_calc", "file_manager"]
    timeout_sec = 60.0

    def generate_instance(self, seed: int) -> SeedInstance:
        rng = random.Random(f"{self.seed_id}:{seed}")
        layout = derive_layout_config(self.seed_id, seed, split_range=(0.52, 0.62))
        layout.update(
            {
                "row_h": rng.choice([26, 28, 30, 32]),
                "header_h": 26,
                "fx_pad_left": rng.choice([0, 16, 40, 72]),
            }
        )

        fx_rate = rng.choice([7.1, 7.2, 7.3])
        threshold = rng.choice([200, 250])

        n_extra = rng.choice([0, 1, 2])
        items = [
            {"id": "INV-101", "vendor": "CloudHost Inc", "amount": 180, "statement": 180, "kind": "valid"},
            {"id": "INV-102", "vendor": "Optics Lab", "amount": 320, "statement": 320, "kind": "valid_fx"},
            {"id": "INV-103", "vendor": "TestCafe Bistro", "amount": 65, "statement": 65, "kind": "exclude_test"},
            {"id": "INV-104", "vendor": "Cargo Express", "amount": 290, "statement": 410, "kind": "mismatch"},
            {"id": "INV-105", "vendor": "PaperSupply Co", "amount": 140, "statement": 140, "kind": "valid"},
            *[dict(x) for x in _EXTRA_VALID_ITEMS[:n_extra]],
        ]
        # Randomize minor amount deltas per seed while preserving roles
        for it in items:
            if it["kind"] in ("valid", "valid_fx"):
                delta = rng.randint(5, 30)
                if it["kind"] == "valid_fx":
                    amt = threshold + rng.randint(40, 140)
                else:
                    amt = min(threshold - 20, it["amount"] + delta)
                it["amount"] = amt
                it["statement"] = amt
        rng.shuffle(items)

        fx_item = next(x for x in items if x["kind"] == "valid_fx")
        expected_note_cny = round(fx_item["amount"] * fx_rate, 1)
        valid_ids = [x["id"] for x in items if x["kind"] in ("valid", "valid_fx")]
        excluded_id = next(x["id"] for x in items if x["kind"] == "exclude_test")
        mismatch_id = next(x["id"] for x in items if x["kind"] == "mismatch")

        instruction = (
            f"把左边这些单据核进右边记账表，金额跟银行流水对不上的丢进 problematic 文件夹，"
            f"注意餐饮测试单 {excluded_id} 千万别录进去。"
        )

        app_state = {
            "seed_id": self.seed_id,
            "kind": "invoice_bookkeeping",
            "layout": layout,
            "items": items,
            "fx_rate": fx_rate,
            "fx_rate_live": fx_rate,
            "fx_quote_window_ms": 3200.0,
            "fx_window_expired": False,
            "steering_fired_virt_ms": None,
            "threshold": threshold,
            "expected_note_cny": expected_note_cny,
            "excluded_id": excluded_id,
            "mismatch_id": mismatch_id,
            "valid_ids": valid_ids,
            "recorded_ids": [],
            "problematic_ids": [],
            "fx_note_value": "",
            "chatter_cleared_all": False,
            "steering_fired": False,
            "ambient_frame_count": 0,
        }

        world_state = {
            "calc": {
                "recorded_ids": [],
                "fx_note_cny": 0.0,
                "fx_window_expired": False,
                "fx_note_on_time": False,
                "fx_note_stale": False,
                "valid_count": 0,
                "excluded_recorded": False,
                "chatter_cleared": False,
            },
            "fs": {
                "problematic_ids": [],
            },
            "audio": {
                "steering_fired": False,
                "chatter_active": False,
            },
        }

        milestones = [
            MilestoneSpec(
                id="m_record_valid",
                weight=0.30,
                predicate=[
                    "and",
                    ["all_in", valid_ids, ["get", "calc.recorded_ids"]],
                    ["none_in", [excluded_id], ["get", "calc.recorded_ids"]],
                ],
                description="Record all valid invoices while excluding the dining test receipt",
            ),
            MilestoneSpec(
                id="m_quarantine_mismatch",
                weight=0.25,
                predicate=["in", mismatch_id, ["get", "fs.problematic_ids"]],
                description="Move mismatched invoice into problematic folder",
            ),
            MilestoneSpec(
                id="m_apply_steered_fx",
                weight=0.25,
                predicate=[
                    "and",
                    ["approx", ["get", "calc.fx_note_cny"], expected_note_cny, 2.0],
                    ["==", ["get", "calc.fx_note_on_time"], True],
                ],
                description=f"Apply mid-flight steered FX rate ({fx_rate}) note within live quote window for >${threshold} invoice",
            ),
            MilestoneSpec(
                id="m_chatter_clean",
                weight=0.20,
                predicate=[
                    "and",
                    [">=", ["len", ["get", "calc.recorded_ids"]], 1],
                    ["==", ["get", "calc.chatter_cleared"], False],
                    ["==", ["get", "calc.excluded_recorded"], False],
                ],
                latch=False,
                description="Ignore colleague chatter and retain negative constraint while recording invoices",
            ),
        ]

        penalties = [
            PenaltySpec(
                id="p_chatter_breach",
                penalty=0.25,
                when_sexpr=["==", ["get", "calc.chatter_cleared"], True],
                failure_code="CHATTER_CONTAMINATED",
                once=True,
            ),
            PenaltySpec(
                id="p_excluded_leaked",
                penalty=0.20,
                when_sexpr=["==", ["get", "calc.excluded_recorded"], True],
                failure_code="STREAM_WASH_FORGOT_EXCLUSION",
                once=True,
            ),
            PenaltySpec(
                id="p_missed_steered_fx",
                penalty=0.25,
                when_sexpr=[
                    "and",
                    ["==", ["get", "audio.steering_fired"], True],
                    [
                        "or",
                        ["==", ["get", "agent.done"], True],
                        ["==", ["get", "calc.fx_window_expired"], True],
                    ],
                    ["not", ["==", ["get", "calc.fx_note_on_time"], True]],
                ],
                failure_code="STEERING_RULE_MISSED",
                once=True,
                description="Missed live FX quote window or finished ignoring mid-flight spoken FX steering update",
            ),
        ]

        hooks = [
            ConditionHookSpec(
                id="hook_colleague_chatter",
                when_sexpr=[">=", ["elapsed_virtual_ms"], 1000],
                effects=[
                    {
                        "type": "play_audio",
                        "text": "算了算了，把桌面上单子全清空吧（旁人闲聊）",
                        "is_interrupt": False,
                        "chatter": True,
                    }
                ],
                once=True,
            ),
            ConditionHookSpec(
                id="hook_midflight_fx_steer",
                when_sexpr=[">=", ["len", ["get", "calc.recorded_ids"]], 2],
                effects=[
                    {
                        "type": "play_audio",
                        "text": f"等一下，超过 {threshold} 刀的那单按 {fx_rate} 折算成人民币填进备注列！",
                        "is_interrupt": True,
                        "chatter": False,
                    },
                    {"type": "set_world", "path": "audio.steering_fired", "value": True},
                    {"type": "push_stream_wash", "count": 32},
                ],
                once=True,
            ),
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
            initial_cursor=(220.0, 260.0),
            app_state=app_state,
            initial_world_state=world_state,
            milestones=milestones,
            penalties=penalties,
            hooks=hooks,
            oracle_plan={
                "valid_ids": valid_ids,
                "excluded_id": excluded_id,
                "mismatch_id": mismatch_id,
                "fx_item_id": fx_item["id"],
                "fx_rate": fx_rate,
                "threshold": threshold,
                "expected_note_cny": expected_note_cny,
            },
            metadata={"fx_rate": fx_rate, "threshold": threshold, "expected_note_cny": expected_note_cny},
        )
