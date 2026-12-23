"""Validate independent reference evidence and compare figure topology and geometry."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from . import common
from .common import (
    _round,
    add_issue,
    as_list,
    image_info,
    load_json,
    number,
    path_is_portable,
    reference_image_decode_issues,
    resolve_path,
    sha256_file,
)
from .geometry import _shape_axis_aligned_dimensions
from .policy import effective_mode

REFERENCE_METRIC_THRESHOLDS = {
    "panel_coverage": 1.0,
    "node_coverage": 0.95,
    "major_connector_coverage": 0.95,
    "reading_order_agreement": 0.95,
    "mean_normalized_position_deviation": 0.08,
    "panel_bbox_similarity": 0.70,
    "node_panel_membership": 1.0,
    "max_normalized_position_deviation": 0.12,
}


def validate_reference_evidence(
    structure: dict[str, Any] | None,
    structure_path: Path | None,
    reference_record: dict[str, Any],
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(structure, dict):
        return {"schema_version": None, "validated": False}
    raw_schema = structure.get("schema_version", 1)
    try:
        schema_version = int(raw_schema)
    except (TypeError, ValueError):
        add_issue(
            issues,
            "reference-evidence-schema",
            "critical",
            "reference_structure.schema_version must be an integer.",
            actual=raw_schema,
        )
        schema_version = 0
    evidence = {"schema_version": schema_version, "validated": False}
    if schema_version < 3:
        return evidence

    base_dir = structure_path.parent if structure_path else Path.cwd()
    evidence["validated"] = True
    reference_image = structure.get("reference_image")
    if not isinstance(reference_image, dict):
        add_issue(
            issues,
            "reference-evidence-image",
            "critical",
            "schema v3 reference evidence requires reference_image metadata.",
        )
    else:
        evidence["reference_image"] = reference_image
        raw_path = str(reference_image.get("path") or "").strip()
        if not raw_path:
            add_issue(
                issues,
                "reference-evidence-image",
                "critical",
                "reference_image.path is required in schema v3 evidence.",
            )
        else:
            evidence_path = resolve_path(base_dir, raw_path)
            evidence["resolved_reference_image"] = str(evidence_path)
            if not evidence_path.exists():
                add_issue(
                    issues,
                    "reference-evidence-image",
                    "critical",
                    "reference_image.path in schema v3 evidence does not exist.",
                    path=str(evidence_path),
                )
            else:
                actual = image_info(evidence_path, "raster", max_pixels=common.REFERENCE_IMAGE_MAX_PIXELS)
                actual_issues = reference_image_decode_issues(actual)
                for issue in actual_issues:
                    issue = dict(issue)
                    issue["code"] = "reference-evidence-" + issue["code"].removeprefix("reference-")
                    issues.append(issue)
                expected_sha = str(reference_image.get("sha256") or "")
                if expected_sha != actual.get("sha256"):
                    add_issue(
                        issues,
                        "reference-evidence-image-hash",
                        "critical",
                        "schema v3 reference_image.sha256 does not match the current reference image bytes.",
                        expected=expected_sha,
                        actual=actual.get("sha256"),
                        path=str(evidence_path),
                    )
                if reference_record.get("sha256") and reference_record.get("sha256") != actual.get("sha256"):
                    add_issue(
                        issues,
                        "reference-evidence-image-hash",
                        "critical",
                        "top-level reference_image and schema v3 evidence image do not resolve to the same bytes.",
                        expected=reference_record.get("sha256"),
                        actual=actual.get("sha256"),
                        path=str(evidence_path),
                    )
                for field in ("width_px", "height_px"):
                    expected_value = reference_image.get(field)
                    actual_value = actual.get(field)
                    if expected_value != actual_value:
                        add_issue(
                            issues,
                            "reference-evidence-image-dimensions",
                            "critical",
                            "schema v3 reference_image dimensions do not match the current reference image.",
                            field=field,
                            expected=expected_value,
                            actual=actual_value,
                            path=str(evidence_path),
                        )

    provenance = structure.get("analysis_provenance")
    evidence["analysis_provenance"] = provenance
    if not isinstance(provenance, dict):
        add_issue(
            issues,
            "reference-evidence-provenance",
            "critical",
            "schema v3 evidence requires analysis_provenance.",
        )
    else:
        for field in ("method", "created_by", "created_at", "tool_version"):
            if not isinstance(provenance.get(field), str) or not provenance.get(field).strip():
                add_issue(
                    issues,
                    "reference-evidence-provenance",
                    "critical",
                    f"analysis_provenance.{field} is required.",
                )
        if provenance.get("independent_from_target_spec") is not True:
            add_issue(
                issues,
                "reference-evidence-provenance",
                "critical",
                "analysis_provenance.independent_from_target_spec must be true.",
            )

    coordinate_system = structure.get("coordinate_system")
    if not isinstance(coordinate_system, dict):
        add_issue(
            issues,
            "reference-evidence-coordinate-system",
            "critical",
            "schema v3 evidence requires coordinate_system metadata.",
        )
    else:
        evidence["coordinate_system"] = coordinate_system

    _validate_reference_bboxes(structure, issues)
    _validate_reference_required_policy(structure, issues)
    _validate_reference_semantic_requirements(structure, issues)
    return evidence


def _validate_reference_bboxes(structure: dict[str, Any], issues: list[dict[str, Any]]) -> None:
    for category in ("panels", "nodes"):
        for item in as_list(structure.get(category)):
            if not isinstance(item, dict):
                continue
            bbox = item.get("bbox")
            if bbox is None:
                continue
            if _normalized_bbox(bbox) is None:
                add_issue(
                    issues,
                    "reference-bbox-invalid",
                    "critical",
                    "Reference bboxes must be normalized [x, y, width, height] values within the image.",
                    category=category[:-1],
                    reference_id=item.get("id"),
                    bbox=bbox,
                )


def _validate_reference_required_policy(structure: dict[str, Any], issues: list[dict[str, Any]]) -> None:
    nodes = [item for item in as_list(structure.get("nodes")) if isinstance(item, dict)]
    if nodes:
        required_nodes = [item for item in nodes if bool(item.get("required", True))]
        ratio = len(required_nodes) / len(nodes)
        if ratio < 0.90:
            add_issue(
                issues,
                "reference-required-node-ratio",
                "critical",
                "At least 90% of reference nodes must be required for publication rebuild evidence.",
                actual=_round(ratio, 3),
                threshold=0.90,
            )
    for category in ("panels", "major_connectors"):
        for item in as_list(structure.get(category)):
            if not isinstance(item, dict):
                continue
            if item.get("required") is False:
                add_issue(
                    issues,
                    "reference-required-element",
                    "critical",
                    "Publication rebuild evidence requires all panels and major connectors.",
                    category=category,
                    reference_id=item.get("id"),
                )
    for category in ("panels", "nodes", "major_connectors"):
        for item in as_list(structure.get(category)):
            if (
                isinstance(item, dict)
                and item.get("required") is False
                and not str(item.get("optional_reason") or "").strip()
            ):
                add_issue(
                    issues,
                    "reference-optional-reason",
                    "critical",
                    "Optional reference elements require optional_reason.",
                    category=category,
                    reference_id=item.get("id"),
                )


def _validate_reference_semantic_requirements(structure: dict[str, Any], issues: list[dict[str, Any]]) -> None:
    """Validate independently transcribed semantic classes and exact counts.

    Position and object count alone cannot distinguish, for example, four
    cross-attention modules from two attention boxes plus unrelated bars. The
    reference scene may therefore bind nodes to semantic types and require exact
    counts for visually material repeated classes.
    """
    for node in as_list(structure.get("nodes")):
        if not isinstance(node, dict) or "semantic_type" not in node:
            continue
        semantic_type = node.get("semantic_type")
        if not isinstance(semantic_type, str) or not semantic_type.strip():
            add_issue(
                issues,
                "reference-semantic-type-invalid",
                "critical",
                "Reference node semantic_type must be a nonempty string.",
                reference_id=node.get("id"),
            )
    counts = structure.get("required_semantic_counts")
    if counts is None:
        return
    if not isinstance(counts, dict) or not counts:
        add_issue(
            issues,
            "reference-semantic-count-invalid",
            "critical",
            "required_semantic_counts must be a nonempty object.",
        )
        return
    for semantic_type, expected in counts.items():
        if not isinstance(semantic_type, str) or not semantic_type.strip():
            add_issue(
                issues,
                "reference-semantic-count-invalid",
                "critical",
                "Semantic count keys must be nonempty strings.",
            )
        if isinstance(expected, bool) or not isinstance(expected, int) or expected <= 0:
            add_issue(
                issues,
                "reference-semantic-count-invalid",
                "critical",
                "Semantic counts must be positive integers.",
                semantic_type=semantic_type,
                actual=expected,
            )


def _normalized_bbox(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, list) or len(value) != 4:
        return None
    try:
        x, y, width, height = (float(part) for part in value)
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(part) for part in (x, y, width, height)):
        return None
    if width <= 0 or height <= 0:
        return None
    if x < 0 or y < 0 or x + width > 1 or y + height > 1:
        return None
    return (x, y, width, height)


def _effective_reference_thresholds(raw_thresholds: Any, issues: list[dict[str, Any]]) -> dict[str, float]:
    thresholds = dict(REFERENCE_METRIC_THRESHOLDS)
    raw = raw_thresholds or {}
    if not isinstance(raw, dict):
        add_issue(
            issues,
            "reference-threshold-invalid",
            "critical",
            "reference_structure.thresholds must be an object.",
        )
        return thresholds
    lower_is_stricter = {"mean_normalized_position_deviation", "max_normalized_position_deviation"}
    for key, raw_value in raw.items():
        if key not in thresholds:
            add_issue(
                issues,
                "reference-threshold-invalid",
                "critical",
                "Unknown reference metric threshold.",
                metric=key,
                actual=raw_value,
            )
            continue
        if (
            isinstance(raw_value, bool)
            or not isinstance(raw_value, (int, float))
            or not math.isfinite(float(raw_value))
        ):
            add_issue(
                issues,
                "reference-threshold-invalid",
                "critical",
                "Reference metric thresholds must be finite numbers.",
                metric=key,
                actual=raw_value,
            )
            continue
        value = float(raw_value)
        if value < 0 or (key not in lower_is_stricter and value > 1):
            add_issue(
                issues,
                "reference-threshold-invalid",
                "critical",
                "Reference metric threshold is outside the valid range.",
                metric=key,
                actual=value,
            )
            continue
        floor = thresholds[key]
        if key in lower_is_stricter:
            if value > floor:
                add_issue(
                    issues,
                    "publication-floor-applied",
                    "info",
                    "Reference metric threshold was raised to the publication floor.",
                    metric=key,
                    requested=value,
                    effective=floor,
                )
            else:
                thresholds[key] = value
        else:
            if value < floor:
                add_issue(
                    issues,
                    "publication-floor-applied",
                    "info",
                    "Reference metric threshold was raised to the publication floor.",
                    metric=key,
                    requested=value,
                    effective=floor,
                )
            else:
                thresholds[key] = value
    return thresholds


def audit_reference_rebuild(
    source: dict[str, Any], spec_path: Path, compiled: dict[str, Any], report_path: Path
) -> dict[str, Any] | None:
    if effective_mode(source) != "reference-rebuild" and not source.get("reference_image"):
        return None
    issues: list[dict[str, Any]] = []
    base_dir = spec_path.parent.resolve()
    raw_reference = str(source.get("reference_image") or "").strip()
    reference_record: dict[str, Any] = {"path": raw_reference, "portable_path": path_is_portable(raw_reference)}
    if not raw_reference:
        add_issue(issues, "reference-image-missing", "critical", "reference-rebuild requires reference_image.")
    else:
        ref_path = resolve_path(base_dir, raw_reference)
        reference_record["resolved_path"] = str(ref_path)
        if not ref_path.exists():
            add_issue(
                issues,
                "reference-image-missing",
                "critical",
                "reference_image does not exist.",
                path=str(ref_path),
            )
        else:
            reference_record.update(
                image_info(ref_path, "raster", max_pixels=common.REFERENCE_IMAGE_MAX_PIXELS)
            )
            reference_record["path"] = raw_reference
            reference_record["resolved_path"] = str(ref_path)
            issues.extend(reference_image_decode_issues(reference_record))
    structure_raw = source.get("reference_structure")
    structure: dict[str, Any] | None = None
    structure_record: dict[str, Any] = {}
    structure_path: Path | None = None
    if isinstance(structure_raw, str):
        structure_path = resolve_path(base_dir, structure_raw)
        structure_record = {
            "path": structure_raw,
            "resolved_path": str(structure_path),
            "portable_path": path_is_portable(structure_raw),
        }
        if structure_path.exists():
            structure = load_json(structure_path)
            structure_record["sha256"] = sha256_file(structure_path)
        else:
            add_issue(
                issues,
                "reference-structure-missing",
                "critical",
                "reference_structure file does not exist.",
                path=str(structure_path),
            )
    elif isinstance(structure_raw, dict):
        structure = structure_raw
        structure_record = {
            "embedded": True,
            "sha256": hashlib.sha256(json.dumps(structure, sort_keys=True).encode("utf-8")).hexdigest(),
        }
    else:
        add_issue(
            issues,
            "reference-structure-missing",
            "critical",
            "reference-rebuild requires reference_structure evidence.",
        )
    evidence = validate_reference_evidence(structure, structure_path, reference_record, issues)
    metrics, metric_issues = _reference_metrics(structure or {}, compiled)
    issues.extend(metric_issues)
    report = {
        "status": "fail" if any(issue["severity"] == "critical" for issue in issues) else "pass",
        "issue_count": len(issues),
        "issues": issues,
        "reference_image": reference_record,
        "reference_structure": structure_record,
        "evidence": evidence,
        "metrics": metrics,
        "report": str(report_path),
    }
    return report


def _reference_metrics(
    structure: dict[str, Any], compiled: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    issues: list[dict[str, Any]] = []
    shapes = compiled.get("shapes") or []
    connectors = compiled.get("connectors") or []
    nodes = as_list(structure.get("nodes"))
    panels = as_list(structure.get("panels"))
    expected_connectors = as_list(structure.get("major_connectors"))
    thresholds = _effective_reference_thresholds(structure.get("thresholds") or {}, issues)
    schema_version = (
        int(structure.get("schema_version") or 1)
        if str(structure.get("schema_version") or "1").isdigit()
        else 1
    )
    page = compiled.get("page") or {}
    page_w = number(page.get("width"), 1)
    page_h = number(page.get("height"), 1)
    reference_viewport = _reference_metric_viewport(compiled, page_w, page_h, issues)
    reference_ids: dict[str, str] = {}
    required_panels: list[str] = []
    required_nodes: list[str] = []
    required_connectors: list[dict[str, Any]] = []
    panel_lookup: dict[str, dict[str, Any]] = {}
    node_lookup: dict[str, dict[str, Any]] = {}
    connector_lookup: dict[str, dict[str, Any]] = {}

    for category, items, lookup, required in (
        ("panel", panels, panel_lookup, required_panels),
        ("node", nodes, node_lookup, required_nodes),
    ):
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                add_issue(
                    issues,
                    f"reference-{category}-invalid",
                    "critical",
                    f"Reference {category} entry must be an object.",
                    index=index,
                )
                continue
            ref_id = str(item.get("id") or "").strip()
            if not ref_id:
                add_issue(
                    issues,
                    f"reference-{category}-id-missing",
                    "critical",
                    f"Reference {category} entry requires a stable id.",
                    index=index,
                    label=item.get("label"),
                )
                continue
            if ref_id in reference_ids:
                add_issue(
                    issues,
                    "reference-id-duplicate",
                    "critical",
                    "Reference element ids must be unique.",
                    reference_id=ref_id,
                    first_type=reference_ids[ref_id],
                    duplicate_type=category,
                )
                continue
            reference_ids[ref_id] = category
            lookup[ref_id] = item
            if bool(item.get("required", True)):
                required.append(ref_id)

    for index, connector in enumerate(expected_connectors):
        if not isinstance(connector, dict):
            add_issue(
                issues,
                "reference-connector-invalid",
                "critical",
                "Reference connector entry must be an object.",
                index=index,
            )
            continue
        ref_id = str(connector.get("id") or "").strip()
        if not ref_id:
            add_issue(
                issues,
                "reference-connector-id-missing",
                "critical",
                "Reference connector entry requires a stable id.",
                index=index,
            )
            continue
        if ref_id in reference_ids:
            add_issue(
                issues,
                "reference-id-duplicate",
                "critical",
                "Reference element ids must be unique.",
                reference_id=ref_id,
                first_type=reference_ids[ref_id],
                duplicate_type="connector",
            )
            continue
        reference_ids[ref_id] = "connector"
        connector_lookup[ref_id] = connector
        if bool(connector.get("required", True)):
            required_connectors.append(connector)

    shape_by_id = {str(shape.get("id")): shape for shape in shapes if shape.get("id")}
    shape_ref_by_id = {
        shape_id: str(shape.get("reference_id"))
        for shape_id, shape in shape_by_id.items()
        if shape.get("reference_id")
    }
    mapped_by_ref: dict[str, list[dict[str, Any]]] = {}
    for shape_id, ref_id in shape_ref_by_id.items():
        if ref_id not in reference_ids:
            add_issue(
                issues,
                "reference-unknown-id",
                "critical",
                "Compiled shape maps to an unknown reference_id.",
                shape_id=shape_id,
                reference_id=ref_id,
            )
            continue
        if reference_ids[ref_id] not in {"node", "panel"}:
            add_issue(
                issues,
                "reference-unknown-id",
                "critical",
                "Compiled shape maps to a non-shape reference_id.",
                shape_id=shape_id,
                reference_id=ref_id,
            )
            continue
        mapped_by_ref.setdefault(ref_id, []).append(
            {
                "kind": "shape",
                "id": shape_id,
                "shape": shape_by_id[shape_id],
                "bbox": _shape_normalized_bbox(shape_by_id[shape_id], page_w, page_h, reference_viewport),
                "members": [shape_id],
            }
        )
    for group in as_list(compiled.get("_groups")):
        if not isinstance(group, dict) or not group.get("reference_id"):
            continue
        group_ref_id = str(group.get("reference_id"))
        if group_ref_id not in reference_ids:
            add_issue(
                issues,
                "reference-unknown-id",
                "critical",
                "Compiled group maps to an unknown reference_id.",
                group_id=group.get("id"),
                reference_id=group_ref_id,
            )
            continue
        if reference_ids[group_ref_id] != "panel":
            add_issue(
                issues,
                "reference-unknown-id",
                "critical",
                "Compiled group maps to a non-panel reference_id.",
                group_id=group.get("id"),
                reference_id=group_ref_id,
            )
            continue
        members = [str(member) for member in as_list(group.get("members"))]
        mapped_by_ref.setdefault(group_ref_id, []).append(
            {
                "kind": "group",
                "id": str(group.get("id") or ""),
                "group": group,
                "bbox": _group_normalized_bbox(group, shape_by_id, page_w, page_h, reference_viewport),
                "members": members,
            }
        )
    duplicate_mappings = {
        ref_id: [str(item.get("id")) for item in mapped]
        for ref_id, mapped in mapped_by_ref.items()
        if len(mapped) > 1
    }
    for ref_id, mapped_ids in duplicate_mappings.items():
        add_issue(
            issues,
            "reference-duplicate-mapping",
            "critical",
            "Each required reference element must map to at most one compiled element.",
            reference_id=ref_id,
            mapped_ids=mapped_ids,
        )

    matched_panel_ids = [ref_id for ref_id in required_panels if len(mapped_by_ref.get(ref_id, [])) == 1]
    matched_node_ids = [ref_id for ref_id in required_nodes if len(mapped_by_ref.get(ref_id, [])) == 1]

    semantic_type_records: list[dict[str, Any]] = []
    for ref_id in matched_node_ids:
        expected_type = str(node_lookup[ref_id].get("semantic_type") or "").strip()
        if not expected_type:
            continue
        entry = mapped_by_ref[ref_id][0]
        actual_shape = entry.get("shape") if entry.get("kind") == "shape" else None
        actual_type = str((actual_shape or {}).get("semantic_type") or "").strip()
        record = {
            "reference_id": ref_id,
            "shape_id": entry.get("id"),
            "expected": expected_type,
            "actual": actual_type or None,
            "matched": actual_type == expected_type,
        }
        semantic_type_records.append(record)
        if actual_type != expected_type:
            add_issue(
                issues,
                "reference-semantic-type-mismatch",
                "critical",
                "Mapped node semantic_type does not match the independently transcribed reference class.",
                **record,
            )

    actual_semantic_counts: dict[str, int] = {}
    for shape in shapes:
        semantic_type = str(shape.get("semantic_type") or "").strip()
        if semantic_type:
            actual_semantic_counts[semantic_type] = actual_semantic_counts.get(semantic_type, 0) + 1
    semantic_count_records: dict[str, dict[str, Any]] = {}
    raw_semantic_counts = structure.get("required_semantic_counts")
    if isinstance(raw_semantic_counts, dict):
        for semantic_type, expected_count in raw_semantic_counts.items():
            if (
                not isinstance(semantic_type, str)
                or not semantic_type.strip()
                or isinstance(expected_count, bool)
                or not isinstance(expected_count, int)
                or expected_count <= 0
            ):
                continue
            actual_count = actual_semantic_counts.get(semantic_type, 0)
            record = {
                "expected": expected_count,
                "actual": actual_count,
                "matched": actual_count == expected_count,
            }
            semantic_count_records[semantic_type] = record
            if actual_count != expected_count:
                add_issue(
                    issues,
                    "reference-semantic-count-mismatch",
                    "critical",
                    "Compiled semantic object count does not match the independently transcribed reference scene.",
                    semantic_type=semantic_type,
                    **record,
                )

    for expected in required_connectors:
        ref_id = str(expected.get("id"))
        src_ref, dst_ref = _expected_connector_refs(expected)
        if src_ref not in node_lookup or dst_ref not in node_lookup:
            add_issue(
                issues,
                "reference-connector-endpoint",
                "critical",
                "Reference connector endpoints must be node reference ids.",
                reference_id=ref_id,
                from_reference_id=src_ref,
                to_reference_id=dst_ref,
            )

    connector_matches_by_ref: dict[str, list[dict[str, Any]]] = {}
    connector_endpoint_records: list[dict[str, Any]] = []
    for connector in connectors:
        connector_id = str(connector.get("id") or f"{connector.get('from')}->{connector.get('to')}")
        connector_ref = str(connector.get("reference_id") or "")
        from_ref = shape_ref_by_id.get(str(connector.get("from")))
        to_ref = shape_ref_by_id.get(str(connector.get("to")))
        connector_endpoint_records.append(
            {
                "id": connector_id,
                "reference_id": connector_ref,
                "from_reference_id": from_ref,
                "to_reference_id": to_ref,
            }
        )
        if connector_ref:
            if connector_ref not in connector_lookup:
                add_issue(
                    issues,
                    "reference-unknown-id",
                    "critical",
                    "Compiled connector maps to an unknown reference_id.",
                    connector_id=connector_id,
                    reference_id=connector_ref,
                )
                continue
            expected = connector_lookup[connector_ref]
            src_ref, dst_ref = _expected_connector_refs(expected)
            if from_ref is None or to_ref is None:
                add_issue(
                    issues,
                    "reference-connector-endpoint-mismatch",
                    "critical",
                    "Compiled connector endpoints must map to reference node ids.",
                    connector_id=connector_id,
                    reference_id=connector_ref,
                    from_reference_id=from_ref,
                    to_reference_id=to_ref,
                )
                continue
            exact = from_ref == src_ref and to_ref == dst_ref
            reversed_pair = from_ref == dst_ref and to_ref == src_ref
            if exact or (reversed_pair and _connector_is_bidirectional(expected)):
                connector_matches_by_ref.setdefault(connector_ref, []).append(connector)
                continue
            if reversed_pair and not _connector_is_bidirectional(expected):
                add_issue(
                    issues,
                    "reference-connector-direction",
                    "critical",
                    "Directed reference connector was mapped in reverse.",
                    connector_id=connector_id,
                    reference_id=connector_ref,
                    expected_from=src_ref,
                    expected_to=dst_ref,
                    actual_from=from_ref,
                    actual_to=to_ref,
                )
                continue
            endpoint_match = _connector_ref_for_endpoint_pair(connector_lookup, from_ref, to_ref)
            if endpoint_match and endpoint_match != connector_ref:
                add_issue(
                    issues,
                    "reference-connector-identity-mismatch",
                    "critical",
                    "Compiled connector endpoints match a different reference connector id.",
                    connector_id=connector_id,
                    reference_id=connector_ref,
                    matched_endpoint_reference_id=endpoint_match,
                )
            add_issue(
                issues,
                "reference-connector-endpoint-mismatch",
                "critical",
                "Compiled connector reference_id does not match its endpoint reference ids.",
                connector_id=connector_id,
                reference_id=connector_ref,
                expected_from=src_ref,
                expected_to=dst_ref,
                actual_from=from_ref,
                actual_to=to_ref,
            )
            continue
        endpoint_match = _connector_ref_for_endpoint_pair(connector_lookup, from_ref, to_ref)
        if endpoint_match and schema_version < 3:
            connector_matches_by_ref.setdefault(endpoint_match, []).append(connector)
        elif _is_material_connector(connector):
            add_issue(
                issues,
                "reference-extra-connector",
                "critical" if schema_version >= 3 else "warning",
                "Material compiled connector is not mapped to reference evidence.",
                connector_id=connector_id,
                from_reference_id=from_ref,
                to_reference_id=to_ref,
            )

    for ref_id, matched in connector_matches_by_ref.items():
        if len(matched) > 1:
            add_issue(
                issues,
                "reference-connector-duplicate-mapping",
                "critical",
                "Each required reference connector must map to exactly one compiled connector.",
                reference_id=ref_id,
                connector_ids=[str(connector.get("id")) for connector in matched],
            )
    connector_matches = [
        str(connector.get("id"))
        for connector in required_connectors
        if len(connector_matches_by_ref.get(str(connector.get("id")), [])) == 1
    ]

    panel_geometry_records = []
    panel_similarities = []
    for ref_id in matched_panel_ids:
        expected_bbox = _normalized_bbox(panel_lookup[ref_id].get("bbox"))
        actual_entry = mapped_by_ref[ref_id][0]
        actual_bbox = actual_entry.get("bbox")
        if expected_bbox is None or actual_bbox is None:
            add_issue(
                issues,
                "reference-panel-geometry",
                "critical",
                "Reference panel geometry requires comparable bboxes.",
                reference_id=ref_id,
            )
            continue
        similarity = _round(_bbox_similarity(expected_bbox, actual_bbox), 4)
        panel_similarities.append(similarity)
        record = _bbox_deviation_record(ref_id, expected_bbox, actual_bbox, similarity)
        panel_geometry_records.append(record)
        if similarity < thresholds["panel_bbox_similarity"]:
            add_issue(
                issues,
                "reference-panel-geometry",
                "critical",
                "Mapped panel bbox is not similar enough to the reference evidence.",
                reference_id=ref_id,
                similarity=similarity,
                threshold=thresholds["panel_bbox_similarity"],
                expected_bbox=list(expected_bbox),
                actual_bbox=list(actual_bbox),
            )

    deviations = []
    node_geometry_records = []
    for ref_id in matched_node_ids:
        node = node_lookup[ref_id]
        entry = mapped_by_ref[ref_id][0]
        expected_bbox = _normalized_bbox(node.get("bbox"))
        actual_bbox = entry.get("bbox")
        if expected_bbox is None or actual_bbox is None:
            continue
        expected_x, expected_y = _bbox_center(expected_bbox)
        actual_x, actual_y = _bbox_center(actual_bbox)
        deviation = _round(math.hypot(expected_x - actual_x, expected_y - actual_y), 4)
        deviations.append(deviation)
        similarity = _round(_bbox_similarity(expected_bbox, actual_bbox), 4)
        node_geometry_records.append(
            _bbox_deviation_record(ref_id, expected_bbox, actual_bbox, similarity, center_deviation=deviation)
        )
        if deviation > thresholds["max_normalized_position_deviation"]:
            add_issue(
                issues,
                "reference-node-geometry",
                "critical",
                "Mapped node center deviates too far from reference evidence.",
                reference_id=ref_id,
                actual=deviation,
                threshold=thresholds["max_normalized_position_deviation"],
                expected_bbox=list(expected_bbox),
                actual_bbox=list(actual_bbox),
            )

    membership_required = []
    membership_matched = []
    for ref_id in matched_node_ids:
        node = node_lookup[ref_id]
        panel_id = str(node.get("panel_id") or "")
        if not panel_id:
            continue
        membership_required.append(ref_id)
        node_entry = mapped_by_ref[ref_id][0]
        panel_entries = mapped_by_ref.get(panel_id) or []
        if len(panel_entries) != 1:
            continue
        if _node_entry_inside_panel_entry(node_entry, panel_entries[0]):
            membership_matched.append(ref_id)
        else:
            add_issue(
                issues,
                "reference-node-panel-membership",
                "critical",
                "Mapped node is not inside or a member of its reference panel.",
                reference_id=ref_id,
                panel_reference_id=panel_id,
                node_shape_id=node_entry.get("id"),
                panel_mapping_id=panel_entries[0].get("id"),
            )

    actual_order = [
        ref_id
        for ref_id, _shape_value in sorted(
            [(ref_id, mapped_by_ref[ref_id][0]) for ref_id in matched_node_ids],
            key=lambda pair: (
                pair[1].get("bbox", (0, 0, 0, 0))[1] if pair[1].get("bbox") else 0,
                pair[1].get("bbox", (0, 0, 0, 0))[0] if pair[1].get("bbox") else 0,
            ),
        )
    ]
    expected_order = [
        str(item) for item in as_list(structure.get("reading_order")) if str(item) in required_nodes
    ]
    if not expected_order:
        expected_order = required_nodes
    reading_order_agreement = (
        _round(_lcs_length(expected_order, actual_order) / len(expected_order), 3) if expected_order else 1.0
    )
    panel_coverage = _round(len(matched_panel_ids) / len(required_panels), 3) if required_panels else 1.0
    node_coverage = _round(len(matched_node_ids) / len(required_nodes), 3) if required_nodes else 1.0
    connector_coverage = (
        _round(len(connector_matches) / len(required_connectors), 3) if required_connectors else 1.0
    )
    mean_deviation = _round(sum(deviations) / len(deviations), 4) if deviations else None
    max_deviation = _round(max(deviations), 4) if deviations else None
    min_panel_similarity = (
        _round(min(panel_similarities), 4) if panel_similarities else (1.0 if not required_panels else None)
    )
    node_panel_membership = (
        _round(len(membership_matched) / len(membership_required), 3) if membership_required else 1.0
    )
    inversions = _reading_order_inversions(expected_order, actual_order)

    if len(matched_panel_ids) != len(required_panels):
        add_issue(
            issues,
            "reference-panel-count-mismatch",
            "critical",
            "Required reference panel count does not match mapped panels.",
            expected=len(required_panels),
            actual=len(matched_panel_ids),
            missing=[ref_id for ref_id in required_panels if ref_id not in matched_panel_ids],
        )
    _add_threshold_issue(issues, "reference-panel-coverage", panel_coverage, thresholds["panel_coverage"], "lt")
    _add_threshold_issue(
        issues,
        "reference-node-coverage",
        node_coverage,
        thresholds["node_coverage"],
        "lt",
        missing=[ref_id for ref_id in required_nodes if ref_id not in matched_node_ids],
    )
    _add_threshold_issue(
        issues,
        "reference-connector-coverage",
        connector_coverage,
        thresholds["major_connector_coverage"],
        "lt",
        missing=[
            str(connector.get("id"))
            for connector in required_connectors
            if str(connector.get("id")) not in set(connector_matches)
        ],
    )
    _add_threshold_issue(
        issues,
        "reference-reading-order",
        reading_order_agreement,
        thresholds["reading_order_agreement"],
        "lt",
        expected_order=expected_order,
        actual_order=actual_order,
        inversions=inversions,
    )
    _add_threshold_issue(
        issues,
        "reference-panel-geometry",
        min_panel_similarity,
        thresholds["panel_bbox_similarity"],
        "lt",
        panels=panel_geometry_records,
    )
    _add_threshold_issue(
        issues,
        "reference-node-panel-membership",
        node_panel_membership,
        thresholds["node_panel_membership"],
        "lt",
        matched=membership_matched,
        required=membership_required,
    )
    if mean_deviation is None and required_nodes:
        add_issue(
            issues,
            "reference-position-deviation",
            "critical",
            "Reference position deviation could not be calculated because no required nodes were matched.",
            threshold=thresholds["mean_normalized_position_deviation"],
            actual=None,
        )
    elif mean_deviation is not None:
        _add_threshold_issue(
            issues,
            "reference-position-deviation",
            mean_deviation,
            thresholds["mean_normalized_position_deviation"],
            "gt",
        )

    metrics = {
        "thresholds": thresholds,
        "panel_count_expected": len(required_panels),
        "panel_count_actual": len(matched_panel_ids),
        "panel_coverage": {
            "actual": panel_coverage,
            "threshold": thresholds["panel_coverage"],
            "matched": matched_panel_ids,
            "required": required_panels,
        },
        "rows": structure.get("rows"),
        "columns": structure.get("columns"),
        "node_coverage": {
            "actual": node_coverage,
            "threshold": thresholds["node_coverage"],
            "matched": matched_node_ids,
            "required": required_nodes,
        },
        "major_connector_coverage": {
            "actual": connector_coverage,
            "threshold": thresholds["major_connector_coverage"],
            "matched": sorted(set(connector_matches)),
            "required": [str(connector.get("id")) for connector in required_connectors],
        },
        "reading_order_agreement": {
            "actual": reading_order_agreement,
            "threshold": thresholds["reading_order_agreement"],
            "expected": expected_order,
            "actual_order": actual_order,
            "inversions": inversions,
        },
        "mean_normalized_position_deviation": {
            "actual": mean_deviation,
            "threshold": thresholds["mean_normalized_position_deviation"],
            "samples": deviations,
        },
        "max_normalized_position_deviation": {
            "actual": max_deviation,
            "threshold": thresholds["max_normalized_position_deviation"],
        },
        "panel_bbox_similarity": {
            "actual": min_panel_similarity,
            "threshold": thresholds["panel_bbox_similarity"],
            "panels": panel_geometry_records,
        },
        "node_panel_membership": {
            "actual": node_panel_membership,
            "threshold": thresholds["node_panel_membership"],
            "matched": membership_matched,
            "required": membership_required,
        },
        "node_geometry": node_geometry_records,
        "semantic_types": semantic_type_records,
        "semantic_counts": semantic_count_records,
        "actual_semantic_counts": actual_semantic_counts,
        "connector_mapping": connector_endpoint_records,
        "unmatched_nodes": [ref_id for ref_id in required_nodes if ref_id not in matched_node_ids],
        "unmatched_panels": [ref_id for ref_id in required_panels if ref_id not in matched_panel_ids],
        "unmatched_connectors": [
            str(connector.get("id"))
            for connector in required_connectors
            if str(connector.get("id")) not in set(connector_matches)
        ],
        "duplicate_mappings": duplicate_mappings,
        "reference_viewport": {
            "x": _round(reference_viewport[0], 4),
            "y": _round(reference_viewport[1], 4),
            "width": _round(reference_viewport[2], 4),
            "height": _round(reference_viewport[3], 4),
        },
    }
    return metrics, issues


def _expected_connector_refs(connector: dict[str, Any]) -> tuple[str, str]:
    return (
        str(connector.get("from") or connector.get("source") or connector.get("source_id") or ""),
        str(connector.get("to") or connector.get("target") or connector.get("target_id") or ""),
    )


def _connector_is_bidirectional(connector: dict[str, Any]) -> bool:
    if connector.get("bidirectional") is True:
        return True
    return connector.get("directed") is False


def _connector_ref_for_endpoint_pair(
    connector_lookup: dict[str, dict[str, Any]], from_ref: str | None, to_ref: str | None
) -> str | None:
    if not from_ref or not to_ref:
        return None
    for ref_id, expected in connector_lookup.items():
        src_ref, dst_ref = _expected_connector_refs(expected)
        if from_ref == src_ref and to_ref == dst_ref:
            return ref_id
        if _connector_is_bidirectional(expected) and from_ref == dst_ref and to_ref == src_ref:
            return ref_id
    return None


def _is_material_connector(connector: dict[str, Any]) -> bool:
    if connector.get("reference_optional") or connector.get("semantic") is False:
        return False
    role = str(connector.get("role") or "").lower()
    if role in {"flow", "dependency", "config", "feedback", "reject"}:
        return True
    return bool(str(connector.get("text") or "").strip())


def _reference_metric_viewport(
    compiled: dict[str, Any],
    page_w: float,
    page_h: float,
    issues: list[dict[str, Any]],
) -> tuple[float, float, float, float]:
    raw = compiled.get("reference_viewport")
    if not isinstance(raw, dict):
        return (0.0, 0.0, page_w, page_h)
    x = number(raw.get("x"), math.nan)
    y = number(raw.get("y"), math.nan)
    width = number(raw.get("width"), math.nan)
    height = number(raw.get("height"), math.nan)
    finite = all(math.isfinite(value) for value in (x, y, width, height))
    inside_page = (
        finite
        and x >= 0
        and y >= 0
        and width > 0
        and height > 0
        and x + width <= page_w
        and y + height <= page_h
    )
    if not inside_page:
        add_issue(
            issues,
            "reference-viewport-invalid",
            "critical",
            "reference_viewport must be a finite page-contained rectangle in inches.",
            viewport=raw,
        )
        return (0.0, 0.0, page_w, page_h)
    return (x, y, width, height)


def _shape_normalized_bbox(
    shape: dict[str, Any],
    page_w: float,
    page_h: float,
    viewport: tuple[float, float, float, float] | None = None,
) -> tuple[float, float, float, float] | None:
    if page_w <= 0 or page_h <= 0:
        return None
    origin_x, origin_y, width_basis, height_basis = viewport or (0.0, 0.0, page_w, page_h)
    if width_basis <= 0 or height_basis <= 0:
        return None
    raw_width, raw_height = _shape_axis_aligned_dimensions(shape)
    width = raw_width / width_basis
    height = raw_height / height_basis
    center_x = (number(shape.get("x"), 0) - origin_x) / width_basis
    center_y_top = 1 - ((number(shape.get("y"), 0) - origin_y) / height_basis)
    return (center_x - width / 2, center_y_top - height / 2, width, height)


def _group_normalized_bbox(
    group: dict[str, Any],
    shape_by_id: dict[str, dict[str, Any]],
    page_w: float,
    page_h: float,
    viewport: tuple[float, float, float, float] | None = None,
) -> tuple[float, float, float, float] | None:
    boxes = [
        _shape_normalized_bbox(shape_by_id[member_id], page_w, page_h, viewport)
        for member_id in (str(member) for member in as_list(group.get("members")))
        if member_id in shape_by_id
    ]
    boxes = [box for box in boxes if box is not None]
    if not boxes:
        return None
    left = min(box[0] for box in boxes)
    top = min(box[1] for box in boxes)
    right = max(box[0] + box[2] for box in boxes)
    bottom = max(box[1] + box[3] for box in boxes)
    return (left, top, right - left, bottom - top)


def _bbox_center(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    return (bbox[0] + bbox[2] / 2, bbox[1] + bbox[3] / 2)


def _bbox_similarity(
    expected: tuple[float, float, float, float], actual: tuple[float, float, float, float]
) -> float:
    left = max(expected[0], actual[0])
    top = max(expected[1], actual[1])
    right = min(expected[0] + expected[2], actual[0] + actual[2])
    bottom = min(expected[1] + expected[3], actual[1] + actual[3])
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    expected_area = expected[2] * expected[3]
    actual_area = actual[2] * actual[3]
    union = expected_area + actual_area - intersection
    return intersection / union if union > 0 else 0.0


def _bbox_deviation_record(
    reference_id: str,
    expected: tuple[float, float, float, float],
    actual: tuple[float, float, float, float],
    similarity: float | None,
    *,
    center_deviation: float | None = None,
) -> dict[str, Any]:
    expected_center = _bbox_center(expected)
    actual_center = _bbox_center(actual)
    if center_deviation is None:
        center_deviation = _round(
            math.hypot(expected_center[0] - actual_center[0], expected_center[1] - actual_center[1]), 4
        )
    return {
        "reference_id": reference_id,
        "expected_bbox": [_round(value, 4) for value in expected],
        "actual_bbox": [_round(value, 4) for value in actual],
        "center_deviation": center_deviation,
        "width_deviation": _round(abs(expected[2] - actual[2]), 4),
        "height_deviation": _round(abs(expected[3] - actual[3]), 4),
        "aspect_deviation": _round(abs((expected[2] / expected[3]) - (actual[2] / actual[3])), 4)
        if expected[3] and actual[3]
        else None,
        "bbox_similarity": similarity,
    }


def _node_entry_inside_panel_entry(node_entry: dict[str, Any], panel_entry: dict[str, Any]) -> bool:
    node_id = str(node_entry.get("id") or "")
    if panel_entry.get("kind") == "group":
        return node_id in {str(member) for member in as_list(panel_entry.get("members"))}
    node_bbox = node_entry.get("bbox")
    panel_bbox = panel_entry.get("bbox")
    if node_bbox is None or panel_bbox is None:
        return False
    center_x, center_y = _bbox_center(node_bbox)
    return (
        panel_bbox[0] <= center_x <= panel_bbox[0] + panel_bbox[2]
        and panel_bbox[1] <= center_y <= panel_bbox[1] + panel_bbox[3]
    )


def _reading_order_inversions(expected_order: list[str], actual_order: list[str]) -> list[dict[str, str]]:
    positions = {ref_id: index for index, ref_id in enumerate(actual_order)}
    inversions = []
    for left_index, left_ref in enumerate(expected_order):
        for right_ref in expected_order[left_index + 1 :]:
            if left_ref in positions and right_ref in positions and positions[left_ref] > positions[right_ref]:
                inversions.append({"before": left_ref, "after": right_ref})
    return inversions


def _add_threshold_issue(
    issues: list[dict[str, Any]],
    code: str,
    actual: float | None,
    threshold: float,
    direction: str,
    **extra: Any,
) -> None:
    failed = actual is None or (actual < threshold if direction == "lt" else actual > threshold)
    if failed:
        add_issue(
            issues,
            code,
            "critical",
            f"Reference metric {code} failed the publication threshold.",
            actual=actual,
            threshold=threshold,
            **extra,
        )


def _lcs_length(left: list[str], right: list[str]) -> int:
    table = [[0] * (len(right) + 1) for _ in range(len(left) + 1)]
    for i, left_value in enumerate(left, 1):
        for j, right_value in enumerate(right, 1):
            if left_value == right_value:
                table[i][j] = table[i - 1][j - 1] + 1
            else:
                table[i][j] = max(table[i - 1][j], table[i][j - 1])
    return table[-1][-1]
