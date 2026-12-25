"""Seed 06: Long Local Chromium Doc Scroll & Mid-Flight Boundary Steering to Writer.

OSWorld lineage: `multi_apps/aad10cd7`.
Real-time physics: 3800px-tall local technical doc HTML in Chromium. Continuous
scroll locates the target section. As `chrome.scroll_y` enters the target band,
reactive voice hook refines the boundary ("exclude the trailing reference links").
"""

from __future__ import annotations

import random

from core.lisp_machine import ConditionHookSpec, MilestoneSpec, PenaltySpec
from seeds.base import ProceduralSeedTask, SeedInstance, derive_layout_config

_PREFIX_DISTRACTORS = [
    "0a. Release Notes",
    "0b. Migration Checklist",
]

_SECTION_TITLES = [
    "1. Overview",
    "2. Layout Metrics",
    "3. Input Gestures",
    "4. Searching",
    "5. Accessibility",
    "6. Typography",
    "7. Dark Appearance",
    "8. Resources",
]


class Seed06ChromeDocScrollExtract(ProceduralSeedTask):
    seed_id = "seed06_chrome_doc_scroll_extract"
    title = "Chrome 长文档滚动选段 + 盘中划界去链接写入 Writer"
    family = "deictic_steering"
    osworld_lineage = ["multi_apps/aad10cd7"]
    apps = ["chrome", "libreoffice_writer"]
    timeout_sec = 60.0

    def generate_instance(self, seed: int) -> SeedInstance:
        rng = random.Random(f"{self.seed_id}:{seed}")
        layout = derive_layout_config(self.seed_id, seed, split_range=(0.44, 0.56))
        section_h = rng.choice([400, 420, 440, 460, 480])
        layout.update(
            {
                "section_h": section_h,
                "chrome_btn_pad_left": rng.choice([0, 20, 48, 84, 120]),
                "writer_btn_pad_left": rng.choice([0, 20, 48, 84, 120]),
            }
        )

        n_prefix = rng.choice([0, 1, 2])
        all_titles = list(_PREFIX_DISTRACTORS[:n_prefix]) + list(_SECTION_TITLES)
        target_idx = n_prefix + rng.choice([3, 4, 5])
        target_title = all_titles[target_idx]
        target_scroll_y = target_idx * section_h
        body_token = f"KEYSPEC-{rng.randint(1000, 9999)}"
        banned_ref = f"REF_LINK_{rng.randint(100, 999)}"

        sections = []
        for i, title in enumerate(all_titles):
            if i == target_idx:
                body = (
                    f"Core specification body for {title}. Required guideline token: {body_token}. "
                    "Use incremental filtering, preserve cursor focus across live updates, and render matches inside 200ms."
                )
                ref = f"See also internal archive {banned_ref} (reference link footer)."
            else:
                body = (
                    f"Standard desktop documentation paragraph for {title}. "
                    "Keep spacing uniform, label controls clearly, and support keyboard shortcuts."
                )
                ref = f"Reference footer item {i + 10}."
            sections.append({"index": i, "title": title, "body": body, "ref_footer": ref, "y": i * section_h})

        instruction = (
            f"在左边 Chrome 打开的本地文档里往下滚到 {target_title} 这一节，"
            f"把正文内容摘录到右边 Writer 保存成 notes.docx。"
        )

        app_state = {
            "seed_id": self.seed_id,
            "kind": "chrome_writer",
            "layout": layout,
            "sections": sections,
            "section_h": section_h,
            "doc_drift_px_per_sec": 105.0,
            "target_idx": target_idx,
            "target_title": target_title,
            "target_scroll_y": target_scroll_y,
            "body_token": body_token,
            "banned_ref": banned_ref,
            "scroll_y": 0,
            "selected_mode": "none",  # none | body_only | with_ref
            "clipboard": "",
            "viewport_drifted": False,
            "writer_text": "",
            "saved_docx": False,
        }

        world_state = {
            "chrome": {
                "scroll_y": 0,
                "target_scroll_y": target_scroll_y,
                "in_target_band": False,
                "selected_mode": "none",
                "boundary_hook_fired": False,
                "viewport_drifted": False,
            },
            "writer": {
                "text": "",
                "has_body_token": False,
                "has_banned_ref": False,
                "saved_docx": False,
            },
        }

        milestones = [
            MilestoneSpec(
                id="m_scroll_to_section",
                weight=0.25,
                predicate=["between", ["get", "chrome.scroll_y"], target_scroll_y - 220, target_scroll_y + 220],
                description=f"Scroll viewport into target section {target_title}",
            ),
            MilestoneSpec(
                id="m_select_clean_body",
                weight=0.25,
                predicate=["==", ["get", "chrome.selected_mode"], "body_only"],
                description="Select section body only, obeying mid-flight exclusion of reference link",
            ),
            MilestoneSpec(
                id="m_paste_writer_clean",
                weight=0.30,
                predicate=[
                    "and",
                    ["==", ["get", "writer.has_body_token"], True],
                    ["==", ["get", "writer.has_banned_ref"], False],
                ],
                description="Paste clean body token without banned footer reference",
            ),
            MilestoneSpec(
                id="m_save_docx",
                weight=0.20,
                predicate=["==", ["get", "writer.saved_docx"], True],
                description="Save notes.docx in Writer",
            ),
        ]

        penalties = [
            PenaltySpec(
                id="p_included_banned_ref",
                penalty=0.25,
                when_sexpr=["==", ["get", "writer.has_banned_ref"], True],
                failure_code="BOUNDARY_STEERING_MISSED",
                once=True,
                description="Copied excluded reference link footer after boundary steering",
            ),
        ]

        hooks = [
            ConditionHookSpec(
                id="hook_boundary_refine",
                when_sexpr=["between", ["get", "chrome.scroll_y"], target_scroll_y - 260, target_scroll_y + 260],
                effects=[
                    {
                        "type": "play_audio",
                        "text": f"对，就是 {target_title}，只拷正文，最底下那行参考链接别要！",
                        "is_interrupt": True,
                        "chatter": False,
                    },
                    {"type": "set_world", "path": "chrome.boundary_hook_fired", "value": True},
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
            initial_cursor=(340.0, 420.0),
            app_state=app_state,
            initial_world_state=world_state,
            milestones=milestones,
            penalties=penalties,
            hooks=hooks,
            oracle_plan={
                "target_idx": target_idx,
                "target_title": target_title,
                "target_scroll_y": target_scroll_y,
                "body_token": body_token,
                "banned_ref": banned_ref,
            },
            metadata={"target_title": target_title, "target_scroll_y": target_scroll_y},
        )
