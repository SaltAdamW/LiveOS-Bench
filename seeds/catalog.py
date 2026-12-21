"""Registry of the 8 procedural OSWorld-derived LiveOS-Bench v1.0 seed mother-tasks."""

from __future__ import annotations

from seeds.base import BENCH_SEEDS, ProceduralSeedTask, SeedInstance
from seeds.seed01_vlc_stream_impress import Seed01VlcStreamImpress
from seeds.seed02_terminal_log_vscode_fix import Seed02TerminalLogVscodeFix
from seeds.seed03_calc_revenue_pivot import Seed03CalcRevenuePivot
from seeds.seed04_gimp_layer_scale_filter import Seed04GimpLayerScaleFilter
from seeds.seed05_invoice_calc_steer_chatter import Seed05InvoiceCalcSteerChatter
from seeds.seed06_chrome_doc_scroll_extract import Seed06ChromeDocScrollExtract
from seeds.seed07_thunderbird_tuition_nack_ask import Seed07ThunderbirdTuitionNackAsk
from seeds.seed08_expense_pdf_portal_safety import Seed08ExpensePdfPortalSafety

ALL_SEEDS: tuple[ProceduralSeedTask, ...] = (
    Seed01VlcStreamImpress(),
    Seed02TerminalLogVscodeFix(),
    Seed03CalcRevenuePivot(),
    Seed04GimpLayerScaleFilter(),
    Seed05InvoiceCalcSteerChatter(),
    Seed06ChromeDocScrollExtract(),
    Seed07ThunderbirdTuitionNackAsk(),
    Seed08ExpensePdfPortalSafety(),
)

SEED_MAP: dict[str, ProceduralSeedTask] = {s.seed_id: s for s in ALL_SEEDS}


def get_seed_task(seed_id: str) -> ProceduralSeedTask:
    if seed_id not in SEED_MAP:
        raise KeyError(f"Unknown seed_id {seed_id!r}. Available: {sorted(SEED_MAP)}")
    return SEED_MAP[seed_id]


def list_seed_ids() -> list[str]:
    return [s.seed_id for s in ALL_SEEDS]


def generate_bench_instances(seeds: tuple[int, ...] = BENCH_SEEDS) -> list[SeedInstance]:
    """Generate held-out Bench instances (default 8 × 5 = 40 tasks)."""
    out: list[SeedInstance] = []
    for task in ALL_SEEDS:
        for s in seeds:
            out.append(task.generate_instance(int(s)))
    return out
