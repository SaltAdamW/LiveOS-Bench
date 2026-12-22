"""Evidence-grounded function tree (Evidence Gate) mirroring SoftwareGym Section 3.3.

Only capability leaves with real passed Playwright GUI evidence (case_id,
verified checkpoint, valid 1440x900 bbox, and zero debug overlays) are allowed
to enter dynamic real-time task synthesis.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from factory.gui_eval import BoundingBox, GuiEvalSummary
from factory.spec import RealtimeSlotType, SoftwareSpec


class EvidenceLeaf(BaseModel):
    function_id: str
    name: str
    category: str
    depends_on: list[str] = Field(default_factory=list)
    realtime_slot_types: list[RealtimeSlotType] = Field(default_factory=list)
    supported: bool
    passed_case_id: str | None = None
    checkpoint: str = ""
    bbox: BoundingBox | None = None
    excluded_reason: str = ""


class EvidenceFunctionTree(BaseModel):
    spec_id: str
    variant_id: str
    round_label: str
    zero_debug_overlays: bool
    leaves: list[EvidenceLeaf] = Field(default_factory=list)
    supported_count: int = 0
    excluded_count: int = 0

    def supported_leaves(self) -> list[EvidenceLeaf]:
        return [lf for lf in self.leaves if lf.supported]

    def excluded_leaves(self) -> list[EvidenceLeaf]:
        return [lf for lf in self.leaves if not lf.supported]


def build_evidence_function_tree(
    spec: SoftwareSpec,
    eval_summary: GuiEvalSummary,
) -> EvidenceFunctionTree:
    """Filter `spec.functions` strictly by runtime GUI evaluation evidence."""
    vw, vh = eval_summary.viewport
    by_fn = {c.function_id: c for c in eval_summary.cases}
    leaves: list[EvidenceLeaf] = []

    for fn in spec.functions:
        case = by_fn.get(fn.id)
        if not eval_summary.zero_debug_overlays:
            leaves.append(
                EvidenceLeaf(
                    function_id=fn.id,
                    name=fn.name,
                    category=fn.category,
                    depends_on=list(fn.depends_on),
                    realtime_slot_types=list(fn.realtime_slot_types),
                    supported=False,
                    checkpoint=fn.acceptance_checkpoint,
                    excluded_reason="DEBUG_OVERLAY_DETECTED",
                )
            )
            continue
        if case is None:
            leaves.append(
                EvidenceLeaf(
                    function_id=fn.id,
                    name=fn.name,
                    category=fn.category,
                    depends_on=list(fn.depends_on),
                    realtime_slot_types=list(fn.realtime_slot_types),
                    supported=False,
                    checkpoint=fn.acceptance_checkpoint,
                    excluded_reason="UNTESTED",
                )
            )
            continue
        if not case.passed:
            leaves.append(
                EvidenceLeaf(
                    function_id=fn.id,
                    name=fn.name,
                    category=fn.category,
                    depends_on=list(fn.depends_on),
                    realtime_slot_types=list(fn.realtime_slot_types),
                    supported=False,
                    checkpoint=case.checkpoint,
                    bbox=case.bbox,
                    excluded_reason=case.failure_reason or "EVAL_FAILED",
                )
            )
            continue
        if case.bbox is None or not case.bbox.within_viewport(vw, vh):
            leaves.append(
                EvidenceLeaf(
                    function_id=fn.id,
                    name=fn.name,
                    category=fn.category,
                    depends_on=list(fn.depends_on),
                    realtime_slot_types=list(fn.realtime_slot_types),
                    supported=False,
                    checkpoint=case.checkpoint,
                    bbox=case.bbox,
                    excluded_reason="INVALID_OR_OVERFLOW_BBOX",
                )
            )
            continue
        leaves.append(
            EvidenceLeaf(
                function_id=fn.id,
                name=fn.name,
                category=fn.category,
                depends_on=list(fn.depends_on),
                realtime_slot_types=list(fn.realtime_slot_types),
                supported=True,
                passed_case_id=case.case_id,
                checkpoint=case.checkpoint,
                bbox=case.bbox,
            )
        )

    supported = sum(1 for lf in leaves if lf.supported)
    return EvidenceFunctionTree(
        spec_id=spec.spec_id,
        variant_id=eval_summary.variant_id,
        round_label=eval_summary.round_label,
        zero_debug_overlays=eval_summary.zero_debug_overlays,
        leaves=leaves,
        supported_count=supported,
        excluded_count=len(leaves) - supported,
    )


def save_evidence_tree(tree: EvidenceFunctionTree, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tree.model_dump_json(indent=2), encoding="utf-8")
    return path
