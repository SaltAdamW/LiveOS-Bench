"""LiveOS-Factory: SoftwareGym-inspired synthesis pipeline for real-time full-duplex desktop environments."""

from factory.cost import CostLedger, StageCostEntry
from factory.diversity import (
    BUILTIN_BLUEPRINTS,
    DiversityReport,
    PairwiseDiversity,
    RenderedDiversityReport,
    RenderedPairDiversity,
    evaluate_blueprint_diversity,
    evaluate_rendered_diversity,
    normalized_tree_edit_distance,
    rendered_tree_to_layout_node,
    select_diverse_blueprints,
    svg_structural_signature,
    validate_icon_diversity,
)
from factory.manifest import RunnerEventLog, SplitManifest, derive_hosted_private_seed, resolve_output_root
from factory.spec import (
    BUILTIN_SPECS,
    FunctionContract,
    IconAsset,
    LayoutNode,
    SoftwareSpec,
    SplitType,
    StyleBlueprint,
    build_compliance_approval_desk_spec,
    build_incident_triage_console_spec,
    build_liveops_dispatch_spec,
)
from factory.static_analysis import SourceFinding, analyze_app_source

__all__ = [
    "BUILTIN_BLUEPRINTS",
    "BUILTIN_SPECS",
    "CostLedger",
    "DiversityReport",
    "FunctionContract",
    "IconAsset",
    "LayoutNode",
    "PairwiseDiversity",
    "RenderedDiversityReport",
    "RenderedPairDiversity",
    "RunnerEventLog",
    "SoftwareSpec",
    "SourceFinding",
    "SplitManifest",
    "SplitType",
    "StageCostEntry",
    "StyleBlueprint",
    "analyze_app_source",
    "build_compliance_approval_desk_spec",
    "build_incident_triage_console_spec",
    "build_liveops_dispatch_spec",
    "derive_hosted_private_seed",
    "evaluate_blueprint_diversity",
    "evaluate_rendered_diversity",
    "normalized_tree_edit_distance",
    "rendered_tree_to_layout_node",
    "resolve_output_root",
    "select_diverse_blueprints",
    "svg_structural_signature",
    "validate_icon_diversity",
]
