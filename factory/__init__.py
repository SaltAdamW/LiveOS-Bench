"""LiveOS-Factory: SoftwareGym-inspired synthesis pipeline for real-time full-duplex desktop environments."""

from factory.cost import CostLedger, StageCostEntry
from factory.diversity import (
    BUILTIN_BLUEPRINTS,
    DiversityReport,
    PairwiseDiversity,
    evaluate_blueprint_diversity,
    normalized_tree_edit_distance,
    select_diverse_blueprints,
    svg_structural_signature,
    validate_icon_diversity,
)
from factory.manifest import RunnerEventLog, SplitManifest, resolve_output_root
from factory.spec import (
    BUILTIN_SPECS,
    FunctionContract,
    IconAsset,
    LayoutNode,
    SoftwareSpec,
    SplitType,
    StyleBlueprint,
)

__all__ = [
    "BUILTIN_BLUEPRINTS",
    "BUILTIN_SPECS",
    "CostLedger",
    "DiversityReport",
    "FunctionContract",
    "IconAsset",
    "LayoutNode",
    "PairwiseDiversity",
    "RunnerEventLog",
    "SoftwareSpec",
    "SplitManifest",
    "SplitType",
    "StageCostEntry",
    "StyleBlueprint",
    "evaluate_blueprint_diversity",
    "normalized_tree_edit_distance",
    "resolve_output_root",
    "select_diverse_blueprints",
    "svg_structural_signature",
    "validate_icon_diversity",
]
