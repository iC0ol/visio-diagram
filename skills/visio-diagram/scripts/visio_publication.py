"""Compatibility API for existing visio_publication callers. No runtime initialization."""

from visio_core.assets import (
    audit_assets as audit_assets,
)
from visio_core.cli import (
    main_audit_assets as main_audit_assets,
)
from visio_core.cli import (
    main_audit_render as main_audit_render,
)
from visio_core.cli import (
    main_compile as main_compile,
)
from visio_core.cli import (
    write_regression_scores as write_regression_scores,
)
from visio_core.common import (
    ACCESSIBILITY_MODES as ACCESSIBILITY_MODES,
)
from visio_core.common import (
    RASTER_EXTENSIONS as RASTER_EXTENSIONS,
)
from visio_core.common import (
    REFERENCE_IMAGE_MAX_PIXELS as REFERENCE_IMAGE_MAX_PIXELS,
)
from visio_core.common import (
    SKILL_ROOT as SKILL_ROOT,
)
from visio_core.common import (
    VECTOR_EXTENSIONS as VECTOR_EXTENSIONS,
)
from visio_core.common import (
    SpecError as SpecError,
)
from visio_core.common import (
    add_issue as add_issue,
)
from visio_core.common import (
    as_list as as_list,
)
from visio_core.common import (
    deep_merge as deep_merge,
)
from visio_core.common import (
    image_info as image_info,
)
from visio_core.common import (
    image_pixel_dimensions as image_pixel_dimensions,
)
from visio_core.common import (
    in_to_mm as in_to_mm,
)
from visio_core.common import (
    load_figure_grammars as load_figure_grammars,
)
from visio_core.common import (
    load_json as load_json,
)
from visio_core.common import (
    load_theme as load_theme,
)
from visio_core.common import (
    mm_to_in as mm_to_in,
)
from visio_core.common import (
    number as number,
)
from visio_core.common import (
    path_is_portable as path_is_portable,
)
from visio_core.common import (
    reference_image_decode_issues as reference_image_decode_issues,
)
from visio_core.common import (
    relative_path as relative_path,
)
from visio_core.common import (
    resolve_accessibility_mode as resolve_accessibility_mode,
)
from visio_core.common import (
    resolve_path as resolve_path,
)
from visio_core.common import (
    sha256_file as sha256_file,
)
from visio_core.common import (
    write_json as write_json,
)
from visio_core.compiler import (
    compile_spec as compile_spec,
)
from visio_core.components import (
    DRAW_LAYER_ORDER as DRAW_LAYER_ORDER,
)
from visio_core.components import (
    _sheet_3d_projected_ports as _sheet_3d_projected_ports,
)
from visio_core.components import (
    _sheet_3d_projected_ports_numeric as _sheet_3d_projected_ports_numeric,
)
from visio_core.components import (
    _sheet_3d_projection_record as _sheet_3d_projection_record,
)
from visio_core.components import (
    _tensor_component_shapes as _tensor_component_shapes,
)
from visio_core.components import (
    apply_shape_transform_metadata as apply_shape_transform_metadata,
)
from visio_core.formula import (
    CJK_TEXT_RE as CJK_TEXT_RE,
)
from visio_core.formula import (
    FORMULA_MARKER_RE as FORMULA_MARKER_RE,
)
from visio_core.formula import (
    FORMULA_MODES as FORMULA_MODES,
)
from visio_core.formula import (
    FORMULA_SCRIPTS as FORMULA_SCRIPTS,
)
from visio_core.formula import (
    audit_formula_shapes as audit_formula_shapes,
)
from visio_core.formula import (
    hard_constraint_issues as hard_constraint_issues,
)
from visio_core.formula import (
    normalize_hard_constraints as normalize_hard_constraints,
)
from visio_core.geometry import (
    _connector_endpoint as _connector_endpoint,
)
from visio_core.geometry import (
    _connector_segments as _connector_segments,
)
from visio_core.geometry import (
    _shape_box as _shape_box,
)
from visio_core.grammar import (
    expand_scientific_grammar as expand_scientific_grammar,
)
from visio_core.policy import (
    PUBLICATION_FLOORS as PUBLICATION_FLOORS,
)
from visio_core.policy import (
    ROUTING_PUBLICATION_FLOORS as ROUTING_PUBLICATION_FLOORS,
)
from visio_core.policy import (
    apply_publication_floors as apply_publication_floors,
)
from visio_core.policy import (
    effective_mode as effective_mode,
)
from visio_core.policy import (
    publication_enabled as publication_enabled,
)
from visio_core.quality import (
    ARTIFACT_REVIEW_SCHEMA_VERSION as ARTIFACT_REVIEW_SCHEMA_VERSION,
)
from visio_core.quality import (
    REFERENCE_RENDER_COMPARISON_MAX_PIXELS as REFERENCE_RENDER_COMPARISON_MAX_PIXELS,
)
from visio_core.quality import (
    REQUIRED_REVIEW_ROLES as REQUIRED_REVIEW_ROLES,
)
from visio_core.quality import (
    VISUAL_REVIEW_SCORE_FIELDS as VISUAL_REVIEW_SCORE_FIELDS,
)
from visio_core.quality import (
    _artifact_record as _artifact_record,
)
from visio_core.quality import (
    asset_region_issues as asset_region_issues,
)
from visio_core.quality import (
    build_quality_dimensions as build_quality_dimensions,
)
from visio_core.quality import (
    evaluate_visual_review as evaluate_visual_review,
)
from visio_core.quality import (
    finalize_quality as finalize_quality,
)
from visio_core.quality import (
    formula_render_issues as formula_render_issues,
)
from visio_core.quality import (
    reference_render_audit as reference_render_audit,
)
from visio_core.quality import (
    required_glue_issues as required_glue_issues,
)
from visio_core.reference import (
    REFERENCE_METRIC_THRESHOLDS as REFERENCE_METRIC_THRESHOLDS,
)
from visio_core.reference import (
    audit_reference_rebuild as audit_reference_rebuild,
)
from visio_core.reference import (
    validate_reference_evidence as validate_reference_evidence,
)
from visio_core.route_audit import (
    connector_geometry_issues as connector_geometry_issues,
)
from visio_core.route_audit import (
    rendered_connector_routing_audit as rendered_connector_routing_audit,
)
from visio_core.routing import (
    resolve_connector_routes as resolve_connector_routes,
)
from visio_core.routing import (
    validate_connector_exceptions as validate_connector_exceptions,
)
from visio_core.svg import (
    _parse_svg_linear_path as _parse_svg_linear_path,
)
from visio_core.svg import (
    _svg_apply_matrix as _svg_apply_matrix,
)
from visio_core.svg import (
    _svg_matrix_multiply as _svg_matrix_multiply,
)
from visio_core.svg import (
    _svg_transform_matrix as _svg_transform_matrix,
)
from visio_core.svg import (
    adapt_native_3d_svg as adapt_native_3d_svg,
)
from visio_core.svg import (
    extract_svg_connector_geometry as extract_svg_connector_geometry,
)
from visio_core.svg import (
    normalize_svg_connector_paths as normalize_svg_connector_paths,
)
from visio_core.svg import (
    read_final_native_3d_state as read_final_native_3d_state,
)
