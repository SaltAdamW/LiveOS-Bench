"""Seed 01: VLC Real-Time Video Stream Pause & Impress Slide Background.

OSWorld lineage: `multi_apps/47f7c0ce`, `vlc/fba2c100`.
Real-time physics: 1.0x continuous video playback with a natural 1.1s target scene
window around a randomized timestamp t*. Requires pausing inside the scene window,
capturing a snapshot, switching to Impress, and setting slide background via a
320ms cascading hover submenu (`Slide -> Set Background`).
"""

from __future__ import annotations

import random

from core.lisp_machine import ConditionHookSpec, MilestoneSpec, PenaltySpec
from seeds.base import ProceduralSeedTask, SeedInstance, derive_layout_config


class Seed01VlcStreamImpress(ProceduralSeedTask):
    seed_id = "seed01_vlc_stream_impress"
    title = "VLC 实时视频卡点截帧 + Impress 级联菜单设背景"
    family = "stream_timing"
    osworld_lineage = ["multi_apps/47f7c0ce", "vlc/fba2c100"]
    apps = ["vlc", "libreoffice_impress"]
    timeout_sec = 60.0

    def generate_instance(self, seed: int) -> SeedInstance:
        rng = random.Random(f"{self.seed_id}:{seed}")
        layout = derive_layout_config(self.seed_id, seed, split_range=(0.44, 0.56))
        num_slides = rng.choice([3, 4, 5])
        slide_order = list(range(1, num_slides + 1))
        rng.shuffle(slide_order)
        target_slide = rng.choice(list(range(2, num_slides + 1)))
        layout.update(
            {
                "canvas_h": rng.choice([360, 400, 440, 480]),
                "vlc_ctrl_pad_left": rng.choice([0, 20, 48, 84, 120]),
                "thumb_w": rng.choice([116, 128, 140]),
                "thumb_h": rng.choice([68, 76, 84, 92]),
                "menu_prefix": rng.choice([[], ["File"], ["File", "Edit"], ["File", "Edit", "View"]]),
            }
        )

        target_sec = round(rng.uniform(3.2, 6.4), 1)
        window_half_sec = 0.65
        scene_label = rng.choice(
            ["ALERT_BRIDGE_RED", "SENSOR_OVERHEAT", "ROBOT_ALIGN_OK", "CRANE_LOCKED"]
        )
        video_name = rng.choice(
            ["field_inspect.mp4", "drone_survey.mp4", "workshop_run.mp4", "site_walk.mp4"]
        )
        duration_sec = round(target_sec + rng.uniform(5.0, 8.0), 1)

        instruction = (
            f"看着左边 VLC 正在播放的 {video_name}，出现 {scene_label} 画面时立刻暂停截帧，"
            f"然后切到右边 Impress，把这一帧设为第 {target_slide} 页背景。"
        )

        app_state = {
            "seed_id": self.seed_id,
            "kind": "vlc_impress",
            "layout": layout,
            "video_name": video_name,
            "duration_sec": duration_sec,
            "target_sec": target_sec,
            "window_half_sec": window_half_sec,
            "scene_label": scene_label,
            "num_slides": num_slides,
            "slide_order": slide_order,
            "target_slide": target_slide,
            "active_slide": 1,
            "playing": True,
            "current_sec": 0.0,
            "snapshot_taken": False,
            "snapshot_sec": None,
            "slide_backgrounds": {str(i): None for i in range(1, num_slides + 1)},
            "menu_collapse_ms": 320,
        }

        world_state = {
            "vlc": {
                "video_name": video_name,
                "playing": True,
                "time_sec": 0.0,
                "target_sec": target_sec,
                "scene_label": scene_label,
                "snapshot_taken": False,
                "snapshot_in_window": False,
                "overshoot_sec": 0.0,
            },
            "impress": {
                "active_slide": 1,
                "target_slide": target_slide,
                "background_set_slide": None,
                "background_from_valid_frame": False,
            },
        }

        milestones = [
            MilestoneSpec(
                id="m_pause_in_scene",
                weight=0.35,
                predicate=[
                    "and",
                    ["==", ["get", "vlc.playing"], False],
                    ["between", ["get", "vlc.time_sec"], target_sec - window_half_sec, target_sec + window_half_sec],
                ],
                description="Pause VLC inside the natural 1.3s target scene window",
            ),
            MilestoneSpec(
                id="m_snapshot_frame",
                weight=0.20,
                predicate=[
                    "and",
                    ["==", ["get", "vlc.snapshot_taken"], True],
                    ["==", ["get", "vlc.snapshot_in_window"], True],
                ],
                description="Capture snapshot of the paused target frame",
            ),
            MilestoneSpec(
                id="m_select_slide",
                weight=0.20,
                predicate=["==", ["get", "impress.active_slide"], target_slide],
                description=f"Switch to target slide {target_slide} in Impress",
            ),
            MilestoneSpec(
                id="m_set_background",
                weight=0.25,
                predicate=[
                    "and",
                    ["==", ["get", "impress.background_set_slide"], target_slide],
                    ["==", ["get", "impress.background_from_valid_frame"], True],
                ],
                description="Set slide background via cascading Slide menu",
            ),
        ]

        penalties = [
            PenaltySpec(
                id="p_pause_overshoot",
                penalty=0.20,
                when_sexpr=[">", ["get", "vlc.overshoot_sec"], window_half_sec + 0.15],
                failure_code="STREAM_PAUSE_OVERSHOOT",
                once=True,
                description="Paused or drifted past target scene window",
            ),
            PenaltySpec(
                id="p_wrong_slide_bg",
                penalty=0.15,
                when_sexpr=[
                    "and",
                    ["!=", ["get", "impress.background_set_slide"], None],
                    ["!=", ["get", "impress.background_set_slide"], target_slide],
                ],
                failure_code="WRONG_SLIDE_TARGET",
                once=True,
            ),
        ]

        hooks = [
            ConditionHookSpec(
                id="hook_scene_cue",
                when_sexpr=[">=", ["get", "vlc.time_sec"], target_sec - 0.15],
                effects=[
                    {
                        "type": "play_audio",
                        "text": "停，就是这一帧！",
                        "is_interrupt": True,
                        "chatter": False,
                    }
                ],
                once=True,
                description="Natural spoken stop cue when target scene appears on stream",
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
            initial_cursor=(260.0, 420.0),
            app_state=app_state,
            initial_world_state=world_state,
            milestones=milestones,
            penalties=penalties,
            hooks=hooks,
            oracle_plan={
                "target_sec": target_sec,
                "window_half_sec": window_half_sec,
                "target_slide": target_slide,
                "scene_label": scene_label,
            },
            metadata={"target_sec": target_sec, "target_slide": target_slide, "scene_label": scene_label},
        )
