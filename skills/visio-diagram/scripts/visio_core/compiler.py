"""Translate v2 specifications into a native v1 plan and audit sidecars."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .assets import audit_assets
from .common import (
    SpecError,
    _round,
    add_issue,
    as_list,
    load_json,
    load_theme,
    mm_to_in,
    number,
    resolve_accessibility_mode,
    resolve_path,
    write_json,
)
from .components import (
    _compile_components,
    _compile_connectors,
    _compile_groups,
    _compile_shapes,
    _order_shapes_for_render,
    _resolve_named_ports,
    _resolve_projected_side_anchors,
    apply_shape_transform_metadata,
)
from .formula import (
    audit_formula_shapes,
    hard_constraint_issues,
    normalize_hard_constraints,
)
from .grammar import (
    _apply_theme_to_connector,
    _apply_theme_to_shape,
    expand_scientific_grammar,
)
from .outputs import plan_outputs
from .policy import apply_publication_floors, effective_mode
from .reference import audit_reference_rebuild
from .routing import resolve_connector_routes, validate_connector_exceptions


def compile_spec(
    spec_path: Path, out_path: Path | None = None, *, publication_pdf: bool = False
) -> dict[str, Any]:
    spec_path = spec_path.resolve()
    base_dir = spec_path.parent
    source = load_json(spec_path)
    version = int(source.get("version", 1))
    if version == 1:
        if out_path:
            write_json(out_path, source)
            compiled_path = out_path
        else:
            compiled_path = spec_path
        return {
            "status": "compiled",
            "source_spec": str(spec_path),
            "compiled_spec": str(compiled_path),
            "version": 1,
            "mode": "native",
            "asset_manifest": None,
            "asset_audit": None,
            "render_audit": None,
        }
    if version != 2:
        raise SpecError("version must be 1 or 2.")

    issues: list[dict[str, Any]] = []
    mode = effective_mode(source)
    if publication_pdf:
        source.setdefault("quality", {})["profile"] = "publication"
    elif source.get("hard_constraints"):
        source.setdefault("quality", {})["enabled"] = True
    policy = apply_publication_floors(source, issues)
    accessibility_mode = resolve_accessibility_mode(source)
    theme = load_theme(source.get("theme"), source.get("theme_tokens") or {})
    theme["_accessibility_mode"] = accessibility_mode
    grammar_result = expand_scientific_grammar(source, theme)
    if grammar_result:
        source = grammar_result
    hard_constraints = normalize_hard_constraints(source.get("hard_constraints"))
    paths = plan_outputs(spec_path, source, out_path, publication_pdf=publication_pdf)
    output_path = paths["output"]
    out_path = paths["compiled-v1"]

    compiled = {
        key: value
        for key, value in source.items()
        if key
        not in {
            "version",
            "mode",
            "accessibility_mode",
            "assets",
            "asset_instances",
            "components",
            "groups",
            "grammar",
            "theme_tokens",
            "delete_ids",
            "hide_ids",
            "canvas",
            "reference_image",
            "reference_structure",
        }
    }
    compiled["version"] = 1
    compiled["accessibility_mode"] = accessibility_mode
    compiled["output"] = str(output_path)
    compiled["hard_constraints"] = hard_constraints
    if compiled.get("input"):
        compiled["input"] = str(resolve_path(base_dir, str(compiled["input"])))
    if compiled.get("template"):
        compiled["template"] = str(resolve_path(base_dir, str(compiled["template"])))
    if compiled.get("exports"):
        compiled["exports"] = [
            str(resolve_path(base_dir, str(export))) for export in as_list(compiled.get("exports"))
        ]
    if isinstance(compiled.get("quality"), dict) and compiled["quality"].get("report"):
        compiled["quality"]["report"] = str(resolve_path(base_dir, str(compiled["quality"]["report"])))
    compiled.setdefault("overwrite", False)
    compiled["shapes"] = []
    compiled["connectors"] = []
    compiled["_mode"] = mode
    compiled["_source_spec"] = str(spec_path)
    compiled["_quality_policy"] = policy
    compiled["_visual_review_path"] = str(paths["visual-review"])
    # Rendering comparison needs the actual source pixels after Visio exports.
    # Keep this private resolved path out of the editable drawing schema.
    if source.get("reference_image"):
        compiled["_reference_image_path"] = str(resolve_path(base_dir, str(source["reference_image"])))
    compiled_quality = compiled.get("quality")
    if isinstance(compiled_quality, dict) and compiled_quality.pop("visual_review", None) is not None:
        compiled["_ignored_spec_visual_review"] = True
        add_issue(
            issues,
            "visual-review-in-spec-ignored",
            "info",
            "quality.visual_review in the drawing spec is ignored; confirmation must come from the artifact-bound visual-review file.",
        )
    if source.get("_grammar"):
        compiled["_grammar"] = source["_grammar"]

    page = compiled.setdefault("page", {})
    publication = compiled.get("publication") or {}
    if "width" not in page:
        width_mm = publication.get("width_mm")
        if width_mm is None and publication.get("column") == "single":
            width_mm = 85
        elif width_mm is None and publication.get("column") == "double":
            width_mm = 180
        if width_mm is not None:
            page["width"] = _round(mm_to_in(number(width_mm)), 4)
    if "height" not in page and publication.get("height_mm") is not None:
        page["height"] = _round(mm_to_in(number(publication["height_mm"])), 4)

    compiled["shapes"].extend(_compile_components(source.get("components") or []))
    compiled["shapes"].extend(_compile_shapes(source.get("shapes") or []))
    # Stable identity and paint order are separate concerns. Component
    # expansion used to run before ordinary shapes, which meant a later opaque
    # panel could cover token chips emitted by a component. Normalize every
    # native shape onto an explicit draw layer, then sort backgrounds before
    # content. Larger nested backgrounds are painted first.
    compiled["shapes"] = _order_shapes_for_render(compiled["shapes"])
    compiled["shapes"] = [apply_shape_transform_metadata(shape) for shape in compiled["shapes"]]
    compiled["shapes"] = [_apply_theme_to_shape(shape, theme) for shape in compiled["shapes"]]
    compiled["connectors"].extend(_compile_connectors(source.get("connectors") or []))
    compiled["connectors"] = _resolve_named_ports(compiled["connectors"], compiled["shapes"])
    compiled["connectors"] = _resolve_projected_side_anchors(compiled["connectors"], compiled["shapes"])
    compiled["connectors"] = [
        _apply_theme_to_connector(connector, theme) for connector in compiled["connectors"]
    ]
    formula_audit, formula_issues = audit_formula_shapes(compiled["shapes"], hard_constraints)
    declared_shapes = [dict(shape) for shape in as_list(source.get("shapes")) if isinstance(shape, dict)] + [
        dict(component) for component in as_list(source.get("components")) if isinstance(component, dict)
    ]
    hard_issues = hard_constraint_issues(
        compiled["shapes"],
        declared_shapes,
        compiled["connectors"],
        hard_constraints,
        formula_audit,
    )
    issues.extend(formula_issues)
    issues.extend(hard_issues)
    issues.extend(
        validate_connector_exceptions(
            compiled["connectors"],
            compiled["shapes"],
            publication=policy.get("profile") == "publication",
        )
    )
    resolved_routes_path = paths["resolved-routes"]
    resolved_routes = resolve_connector_routes(
        compiled,
        publication=policy.get("profile") == "publication",
    )
    issues.extend(resolved_routes["issues"])
    write_json(resolved_routes_path, resolved_routes)
    compiled["_resolved_routes"] = str(resolved_routes_path)
    groups, group_issues = _compile_groups(source, compiled)
    compiled["_groups"] = groups
    compiled["_group_validation"] = {
        "status": "fail" if any(issue.get("severity") == "critical" for issue in group_issues) else "pass",
        "issue_count": len(group_issues),
        "issues": group_issues,
    }
    issues.extend(group_issues)

    asset_manifest_path = paths["asset-manifest"]
    asset_audit_path = paths["asset-audit"]
    formula_audit_path = paths["formula-audit"]
    hard_constraints_audit_path = paths["hard-constraints-audit"]
    render_audit_path = paths["render-audit"]
    connector_visibility_path = paths["connector-visibility"]
    connector_routing_path = paths["connector-routing"]
    reference_audit_path = paths["reference-audit"]
    reference_audit = audit_reference_rebuild(source, spec_path, compiled, reference_audit_path)
    if reference_audit:
        write_json(reference_audit_path, reference_audit)
        compiled["_reference_audit"] = str(reference_audit_path)
        compiled["_reference_evidence_sha256"] = (reference_audit.get("reference_structure") or {}).get(
            "sha256"
        )
        compiled["_reference_evidence_path"] = (reference_audit.get("reference_structure") or {}).get(
            "resolved_path"
        )
        compiled["_reference_evidence_schema_version"] = (reference_audit.get("evidence") or {}).get(
            "schema_version"
        )
        for issue in reference_audit.get("issues", []):
            issues.append(issue)
    asset_audit, manifest = audit_assets(
        source,
        spec_path,
        manifest_path=asset_manifest_path,
        publication_policy=policy,
        theme=theme,
    )
    asset_audit.setdefault("editability_summary", {})["native"] = len(compiled["shapes"])
    if issues:
        asset_audit["issues"] = issues + asset_audit.get("issues", [])
        asset_audit["issue_count"] = len(asset_audit["issues"])
        asset_audit["status"] = (
            "fail"
            if any(issue.get("severity") == "critical" for issue in asset_audit["issues"])
            else asset_audit.get("status", "pass")
        )
    write_json(asset_manifest_path, manifest)
    write_json(asset_audit_path, asset_audit)
    compiled["_asset_manifest"] = str(asset_manifest_path)
    compiled["_asset_audit"] = str(asset_audit_path)
    compiled["_formula_audit"] = str(formula_audit_path)
    compiled["_hard_constraints_audit"] = str(hard_constraints_audit_path)
    compiled["_render_audit"] = str(render_audit_path)
    compiled["_connector_visibility_audit"] = str(connector_visibility_path)
    compiled["_connector_routing_audit"] = str(connector_routing_path)
    compiled["_editability_summary"] = asset_audit.get("editability_summary", {})
    compiled["_provenance_summary"] = asset_audit.get("provenance_summary", {})
    hard_constraints_audit = {
        "schema_version": 1,
        "status": "fail" if any(issue.get("severity") == "critical" for issue in hard_issues) else "pass",
        "constraints": hard_constraints,
        "issues": hard_issues,
        "issue_count": len(hard_issues),
    }
    write_json(formula_audit_path, formula_audit)
    write_json(hard_constraints_audit_path, hard_constraints_audit)
    write_json(out_path, compiled)
    return {
        "status": "compiled",
        "source_spec": str(spec_path),
        "compiled_spec": str(out_path),
        "version": 2,
        "mode": mode,
        "asset_manifest": str(asset_manifest_path),
        "asset_audit": str(asset_audit_path),
        "formula_audit": str(formula_audit_path),
        "hard_constraints_audit": str(hard_constraints_audit_path),
        "render_audit": str(render_audit_path),
        "resolved_routes": str(resolved_routes_path),
        "quality_policy": policy,
    }
