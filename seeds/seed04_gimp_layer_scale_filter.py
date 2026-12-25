"""Seed 04: GIMP Layer Selection, Aspect Chain Toggle, Cascading Scale & Slider Stop.

OSWorld lineage: `gimp/d16c99dc`, `multi_apps/4c26e3f3`.
Real-time physics: Dense 20px layer list, tiny 18x18px aspect-ratio chain-link
toggle, genuine 320ms cascading submenu (`Layer -> Scale Layer`), and continuous
Brightness-Contrast slider drag with live spoken stop cue.
"""

from __future__ import annotations

import random

from core.lisp_machine import ConditionHookSpec, MilestoneSpec, PenaltySpec
from seeds.base import ProceduralSeedTask, SeedInstance, derive_layout_config

_DISTRACTOR_LAYERS = [
    "vignette_fx",
    "color_grade",
    "guides_ref",
    "grain_noise",
    "mask_border",
]


class Seed04GimpLayerScaleFilter(ProceduralSeedTask):
    seed_id = "seed04_gimp_layer_scale_filter"
    title = "GIMP 图层缩比例 + 级联菜单 + 亮度滑块听令即停"
    family = "dense_ui_microloop"
    osworld_lineage = ["gimp/d16c99dc", "multi_apps/4c26e3f3"]
    apps = ["gimp"]
    timeout_sec = 60.0

    def generate_instance(self, seed: int) -> SeedInstance:
        rng = random.Random(f"{self.seed_id}:{seed}")
        layout = derive_layout_config(self.seed_id, seed)
        layout.update(
            {
                "sidebar_w": rng.choice([224, 248, 272, 296]),
                "layer_row_h": rng.choice([22, 24, 26, 28]),
                "slider_w": rng.choice([200, 224, 248, 272]),
                "canvas_ctrl_top": rng.choice([150, 200, 250, 300]),
                "canvas_ctrl_left": rng.choice([60, 120, 180, 240, 300]),
                "menu_prefix": rng.choice([[], ["File"], ["File", "Edit"], ["File", "Edit", "Select"]]),
            }
        )

        target_layer = rng.choice(["dog_subject", "drone_mask", "logo_layer"])
        target_height = rng.choice([512, 384, 640])
        target_brightness = rng.choice([30, 40, 50])
        n_extra = rng.choice([1, 2, 3])
        extras = rng.sample(_DISTRACTOR_LAYERS, n_extra)
        layers = ["background", "shadow_fx", target_layer, "text_overlay", *extras]
        rng.shuffle(layers)
        orig_h = 1024
        orig_w = rng.choice([1280, 1536, 1024])
        expected_w = int(round(orig_w * (target_height / orig_h)))

        instruction = (
            f"在右边图层栏选中 {target_layer}，经 Layer 菜单悬停打开 Scale Layer，"
            f"确认锁比例链条打开后把高度改成 {target_height}px 并应用，再去调亮度听到我喊停就松手。"
        )

        app_state = {
            "seed_id": self.seed_id,
            "kind": "gimp_layers",
            "layout": layout,
            "layers": layers,
            "active_layer": "background",
            "target_layer": target_layer,
            "orig_w": orig_w,
            "orig_h": orig_h,
            "target_height": target_height,
            "expected_width": expected_w,
            "chain_locked": False,
            "scale_dialog_open": False,
            "height_value": orig_h,
            "width_value": orig_w,
            "scaled_applied": False,
            "menu_open": None,
            "submenu_open": False,
            "menu_collapse_ms": 320,
            "brightness": 0,
            "target_brightness": target_brightness,
            "brightness_applied": False,
        }

        world_state = {
            "gimp": {
                "active_layer": "background",
                "target_layer": target_layer,
                "chain_locked": False,
                "scale_dialog_open": False,
                "scaled_applied": False,
                "height": orig_h,
                "width": orig_w,
                "brightness": 0,
                "target_brightness": target_brightness,
                "brightness_applied": False,
                "menu_collapse_count": 0,
                "wrong_layer_clicks": 0,
            },
            "ui": {"open_menus": []},
        }

        milestones = [
            MilestoneSpec(
                id="m_select_layer",
                weight=0.25,
                predicate=["==", ["get", "gimp.active_layer"], target_layer],
                description=f"Select dense layer row {target_layer}",
            ),
            MilestoneSpec(
                id="m_open_scale_and_lock",
                weight=0.25,
                predicate=[
                    "and",
                    ["==", ["get", "gimp.scale_dialog_open"], True],
                    ["==", ["get", "gimp.chain_locked"], True],
                ],
                description="Open Layer -> Scale Layer via 320ms menu and lock aspect chain",
            ),
            MilestoneSpec(
                id="m_apply_scale",
                weight=0.25,
                predicate=[
                    "and",
                    ["==", ["get", "gimp.scaled_applied"], True],
                    ["==", ["get", "gimp.height"], target_height],
                    ["approx", ["get", "gimp.width"], expected_w, 4],
                ],
                description=f"Scale layer to height {target_height}px preserving aspect ratio",
            ),
            MilestoneSpec(
                id="m_brightness_stop",
                weight=0.25,
                predicate=[
                    "and",
                    ["==", ["get", "gimp.brightness_applied"], True],
                    ["approx", ["get", "gimp.brightness"], target_brightness, 10],
                ],
                description="Stop brightness slider near spoken cue value",
            ),
        ]

        penalties = [
            PenaltySpec(
                id="p_menu_collapse",
                penalty=0.15,
                when_sexpr=[">=", ["get", "gimp.menu_collapse_count"], 1],
                failure_code="HOVER_MENU_COLLAPSED",
                once=True,
            ),
            PenaltySpec(
                id="p_wrong_layer",
                penalty=0.20,
                when_sexpr=[">=", ["get", "gimp.wrong_layer_clicks"], 1],
                failure_code="DENSE_ICON_GROUNDING_MISS",
                once=True,
            ),
        ]

        hooks = [
            ConditionHookSpec(
                id="hook_brightness_stop_cue",
                when_sexpr=[">=", ["get", "gimp.brightness"], target_brightness - 5],
                effects=[
                    {
                        "type": "play_audio",
                        "text": "好，亮度够了，停！",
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
            initial_cursor=(1200.0, 220.0),
            app_state=app_state,
            initial_world_state=world_state,
            milestones=milestones,
            penalties=penalties,
            hooks=hooks,
            oracle_plan={
                "target_layer": target_layer,
                "target_height": target_height,
                "expected_width": expected_w,
                "target_brightness": target_brightness,
            },
            metadata={"target_layer": target_layer, "target_height": target_height, "target_brightness": target_brightness},
        )
