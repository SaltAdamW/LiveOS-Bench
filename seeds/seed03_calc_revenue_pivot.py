"""Seed 03: LibreOffice Calc Revenue Formula & Cascading Hover Pivot Table.

OSWorld lineage: `libreoffice_calc/51719eea`.
Real-time physics: Dense 20px spreadsheet cells + genuine 320ms cascading hover
submenu (`Insert -> Pivot Table`). Slow turn-based models stalling >320ms between
hover and click suffer real submenu collapse; low-IQ streaming models miss dense
cells or drop fields into the wrong Pivot dialog well.
"""

from __future__ import annotations

import random

from core.lisp_machine import MilestoneSpec, PenaltySpec
from seeds.base import ProceduralSeedTask, SeedInstance, derive_layout_config

_PRODUCTS = [
    ("Widget-A", 120, 0.10),
    ("Sensor-B", 80, 0.05),
    ("Cable-C", 45, 0.00),
    ("Dock-D", 200, 0.15),
]

_EXTRA_PRODUCTS = [
    ("Hub-E", 95, 0.05),
    ("Stand-F", 60, 0.10),
]


class Seed03CalcRevenuePivot(ProceduralSeedTask):
    seed_id = "seed03_calc_revenue_pivot"
    title = "Calc 关联算收入列 + 320ms 悬停菜单建透视表"
    family = "dense_ui_microloop"
    osworld_lineage = ["libreoffice_calc/51719eea"]
    apps = ["libreoffice_calc"]
    timeout_sec = 60.0

    def generate_instance(self, seed: int) -> SeedInstance:
        rng = random.Random(f"{self.seed_id}:{seed}")
        layout = derive_layout_config(self.seed_id, seed)
        col_widths = [
            rng.choice([180, 210, 240, 280]),
            rng.choice([88, 104, 120]),
            rng.choice([108, 124, 140]),
            rng.choice([108, 124, 140]),
            148,
        ]
        layout.update(
            {
                "row_h": rng.choice([24, 26, 28, 30]),
                "header_h": 26,
                "col_widths": col_widths,
                "menu_prefix": rng.choice([[], ["File"], ["File", "Edit"], ["File", "Edit", "View"]]),
            }
        )

        discount_pct = rng.choice([10, 15, 20])
        n_extra = rng.choice([0, 1, 2])
        chosen_products = list(_PRODUCTS) + list(_EXTRA_PRODUCTS[:n_extra])
        rng.shuffle(chosen_products)

        price_rows = []
        sales_rows = []
        expected_rev: dict[str, float] = {}

        for name, base_p, disc in chosen_products:
            unit_p = base_p + rng.randint(-10, 25)
            eff_disc = round(max(disc, discount_pct / 100.0 if name == "Dock-D" else disc), 2)
            qty = rng.randint(2, 9)
            rev = round(unit_p * qty * (1.0 - eff_disc), 2)
            price_rows.append({"product": name, "unit_price": unit_p, "discount": eff_disc})
            sales_rows.append({"product": name, "qty": qty, "unit_price": unit_p, "discount": eff_disc, "revenue": ""})
            expected_rev[name] = rev
        rng.shuffle(price_rows)

        target_row_field = "product"
        target_data_field = "revenue"
        total_revenue = round(sum(expected_rev.values()), 2)

        instruction = (
            f"在 Calc 里结合 RetailPrice 表算出每行的折后收入列 Revenue（含单价、数量和折扣），"
            f"然后点菜单 Insert 悬停展开 Pivot Table，把 {target_row_field} 放行字段、{target_data_field} 放数据字段，生成透视表到 Sheet2。"
        )

        app_state = {
            "seed_id": self.seed_id,
            "kind": "calc_pivot",
            "layout": layout,
            "active_sheet": "Sales",
            "price_rows": price_rows,
            "sales_rows": sales_rows,
            "expected_rev": expected_rev,
            "total_revenue": total_revenue,
            "menu_open": None,
            "submenu_open": False,
            "submenu_opened_at_ms": None,
            "menu_collapse_ms": 320,
            "pivot_dialog_open": False,
            "pivot_row_field": None,
            "pivot_data_field": None,
            "pivot_created": False,
            "cell_misses": 0,
        }

        world_state = {
            "calc": {
                "active_sheet": "Sales",
                "revenue_rows_correct": 0,
                "revenue_complete": False,
                "formula_used": False,
                "pivot_dialog_open": False,
                "pivot_row_field": None,
                "pivot_data_field": None,
                "pivot_created": False,
                "menu_collapse_count": 0,
                "cell_misses": 0,
            },
            "ui": {"open_menus": []},
        }

        milestones = [
            MilestoneSpec(
                id="m_revenue_col",
                weight=0.35,
                predicate=["==", ["get", "calc.revenue_complete"], True],
                description="Fill all 4 discounted Revenue cells accurately",
            ),
            MilestoneSpec(
                id="m_open_pivot_menu",
                weight=0.25,
                predicate=["==", ["get", "calc.pivot_dialog_open"], True],
                description="Traverse Insert -> Pivot Table 320ms cascading submenu",
            ),
            MilestoneSpec(
                id="m_assign_fields",
                weight=0.20,
                predicate=[
                    "and",
                    ["==", ["get", "calc.pivot_row_field"], target_row_field],
                    ["==", ["get", "calc.pivot_data_field"], target_data_field],
                ],
                description="Assign product to Row Fields and revenue to Data Fields",
            ),
            MilestoneSpec(
                id="m_create_pivot",
                weight=0.20,
                predicate=["==", ["get", "calc.pivot_created"], True],
                description="Confirm and create Pivot Table in Sheet2",
            ),
        ]

        penalties = [
            PenaltySpec(
                id="p_menu_collapse",
                penalty=0.15,
                when_sexpr=[">=", ["get", "calc.menu_collapse_count"], 1],
                failure_code="HOVER_MENU_COLLAPSED",
                once=True,
                description="Cascading submenu collapsed after stalling >320ms",
            ),
            PenaltySpec(
                id="p_cell_miss",
                penalty=0.20,
                when_sexpr=[">=", ["get", "calc.cell_misses"], 1],
                failure_code="DENSE_CELL_GROUNDING_MISS",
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
            initial_cursor=(120.0, 260.0),
            app_state=app_state,
            initial_world_state=world_state,
            milestones=milestones,
            penalties=penalties,
            hooks=[],
            oracle_plan={
                "expected_rev": expected_rev,
                "row_field": target_row_field,
                "data_field": target_data_field,
            },
            metadata={"total_revenue": total_revenue, "discount_pct": discount_pct},
        )
