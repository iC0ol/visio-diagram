"""Build asset manifests and audit placement, provenance and resolution."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import (
    RASTER_EXTENSIONS,
    VECTOR_EXTENSIONS,
    _round,
    add_issue,
    as_list,
    image_info,
    number,
    path_is_portable,
    resolve_path,
)
from .policy import PUBLICATION_FLOORS


def audit_assets(
    spec: dict[str, Any],
    spec_path: Path,
    manifest_path: Path | None = None,
    publication_policy: dict[str, Any] | None = None,
    theme: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    base_dir = spec_path.parent.resolve()
    assets = spec.get("assets") or {}
    asset_instances = _asset_instances_from_spec(spec)
    issues: list[dict[str, Any]] = []
    asset_records: dict[str, dict[str, Any]] = {}
    manifest_instances: list[dict[str, Any]] = []
    editability = {"native": len(spec.get("shapes") or []), "vector_asset": 0, "replaceable_raster": 0}
    provenance: dict[str, int] = {}

    for asset_id, definition in assets.items():
        record = _audit_single_asset(asset_id, definition, base_dir, issues, publication_policy)
        asset_records[asset_id] = record
        role = record.get("role") or "schematic"
        provenance[role] = provenance.get(role, 0) + 1
        if record.get("asset_type") == "vector":
            editability["vector_asset"] += 1
        elif record.get("asset_type") == "raster":
            editability["replaceable_raster"] += 1

    for instance in asset_instances:
        asset_id = instance.get("asset") or instance.get("asset_id")
        if asset_id not in asset_records:
            add_issue(
                issues,
                "asset-unknown",
                "critical",
                f"Asset instance references unknown asset '{asset_id}'.",
                instance_id=instance.get("id"),
            )
            continue
        manifest_instances.append(
            _compile_asset_instance(instance, asset_records[asset_id], issues, publication_policy, theme or {})
        )

    manifest = {
        "version": 2,
        "source_spec": str(spec_path.resolve()),
        "delete_ids": list(
            dict.fromkeys(
                as_list(spec.get("delete_ids"))
                + [i.get("replace_shape_id") for i in asset_instances if i.get("replace_shape_id")]
            )
        ),
        "hide_ids": as_list(spec.get("hide_ids")),
        "images": manifest_instances,
    }
    audit = {
        "status": "fail" if any(i["severity"] == "critical" for i in issues) else "pass",
        "issue_count": len(issues),
        "issues": issues,
        "assets": asset_records,
        "instances": manifest_instances,
        "editability_summary": editability,
        "provenance_summary": provenance,
        "manifest": str(manifest_path) if manifest_path else None,
    }
    return audit, manifest


def _asset_instances_from_spec(spec: dict[str, Any]) -> list[dict[str, Any]]:
    instances = [dict(item) for item in as_list(spec.get("asset_instances"))]
    for asset_id, definition in (spec.get("assets") or {}).items():
        if all(field in definition for field in ("x", "y", "width", "height")):
            item = {key: definition[key] for key in ("x", "y", "width", "height")}
            item.update(
                {
                    k: v
                    for k, v in definition.items()
                    if k
                    in {"fit", "lock_aspect", "rotation", "opacity", "z_index", "replace_shape_id", "layer"}
                }
            )
            item["asset"] = asset_id
            item["id"] = definition.get("id", asset_id)
            instances.append(item)
    for shape in as_list(spec.get("shapes")):
        if isinstance(shape, dict) and shape.get("kind") == "asset":
            item = dict(shape)
            item["asset"] = item.get("asset") or item.get("asset_id")
            instances.append(item)
    return instances


def _audit_single_asset(
    asset_id: str,
    definition: dict[str, Any],
    base_dir: Path,
    issues: list[dict[str, Any]],
    publication_policy: dict[str, Any] | None,
) -> dict[str, Any]:
    raw_path = str(definition.get("path", "")).strip()
    asset_type = str(definition.get("type", "")).lower()
    role = str(definition.get("role", "schematic"))
    provenance = definition.get("provenance") or {}
    source = str(provenance.get("source", "")).lower()
    record = {
        "id": asset_id,
        "path": raw_path,
        "portable_path": path_is_portable(raw_path),
        "role": role,
        "provenance": provenance,
        "asset_type": asset_type,
    }
    for inherited_field in ("fit", "lock_aspect", "min_effective_dpi"):
        if inherited_field in definition:
            record[inherited_field] = definition[inherited_field]
    if not raw_path:
        add_issue(
            issues, "asset-missing-path", "critical", f"Asset '{asset_id}' has no path.", asset_id=asset_id
        )
        return record
    if not path_is_portable(raw_path):
        add_issue(
            issues,
            "asset-absolute-path",
            "critical",
            f"Asset '{asset_id}' path is not portable.",
            asset_id=asset_id,
            path=raw_path,
        )
    resolved = resolve_path(base_dir, raw_path)
    record["resolved_path"] = str(resolved)
    if not resolved.exists():
        add_issue(
            issues,
            "asset-missing",
            "critical",
            f"Asset '{asset_id}' does not exist.",
            asset_id=asset_id,
            path=str(resolved),
        )
        return record
    suffix = resolved.suffix.lower()
    if not asset_type:
        asset_type = "vector" if suffix in VECTOR_EXTENSIONS else "raster"
        record["asset_type"] = asset_type
    if asset_type == "raster" and suffix not in RASTER_EXTENSIONS:
        add_issue(
            issues,
            "asset-extension",
            "critical",
            f"Raster asset '{asset_id}' uses unsupported extension '{suffix}'.",
            asset_id=asset_id,
        )
    if asset_type == "vector" and suffix not in VECTOR_EXTENSIONS:
        add_issue(
            issues,
            "asset-extension",
            "critical",
            f"Vector asset '{asset_id}' uses unsupported extension '{suffix}'.",
            asset_id=asset_id,
        )
    record.update(image_info(resolved, asset_type))
    record["path"] = raw_path
    record["resolved_path"] = str(resolved)
    if publication_policy and publication_policy.get("profile") == "publication":
        if role == "measured_result" and source == "generated":
            add_issue(
                issues,
                "provenance-generated-measured",
                "critical",
                "Generated assets cannot be marked as measured_result.",
                asset_id=asset_id,
            )
    return record


def _compile_asset_instance(
    instance: dict[str, Any],
    asset: dict[str, Any],
    issues: list[dict[str, Any]],
    publication_policy: dict[str, Any] | None,
    theme: dict[str, Any] | None = None,
) -> dict[str, Any]:
    frame_w = number(instance.get("width"))
    frame_h = number(instance.get("height"))
    image_treatment = (theme or {}).get("image_frame_treatment") or {}
    fit = str(instance.get("fit") or asset.get("fit") or image_treatment.get("fit") or "contain").lower()
    if fit not in {"contain", "cover", "crop"}:
        add_issue(
            issues,
            "asset-fit",
            "critical",
            f"Asset instance '{instance.get('id')}' has unsupported fit mode.",
            instance_id=instance.get("id"),
            fit=fit,
        )
        fit = "contain"
    lock_aspect = bool(instance.get("lock_aspect", asset.get("lock_aspect", True)))
    native_aspect = asset.get("native_aspect")
    placed_w, placed_h = frame_w, frame_h
    if lock_aspect and native_aspect and native_aspect > 0:
        if fit == "cover":
            if frame_w / frame_h > native_aspect:
                placed_w = frame_w
                placed_h = frame_w / native_aspect
            else:
                placed_h = frame_h
                placed_w = frame_h * native_aspect
        else:
            if frame_w / frame_h > native_aspect:
                placed_h = frame_h
                placed_w = frame_h * native_aspect
            else:
                placed_w = frame_w
                placed_h = frame_w / native_aspect
    aspect_delta = 0.0
    if native_aspect and native_aspect > 0:
        aspect_delta = abs((placed_w / placed_h) - native_aspect) / native_aspect * 100.0
    min_dpi = number(
        instance.get(
            "min_effective_dpi", asset.get("min_effective_dpi", PUBLICATION_FLOORS["min_effective_dpi"])
        ),
        PUBLICATION_FLOORS["min_effective_dpi"],
    )
    effective_dpi_x = None
    effective_dpi_y = None
    if asset.get("asset_type") == "raster" and asset.get("width_px") and placed_w > 0 and placed_h > 0:
        effective_dpi_x = asset["width_px"] / placed_w
        effective_dpi_y = asset["height_px"] / placed_h
        if min(effective_dpi_x, effective_dpi_y) < min_dpi:
            add_issue(
                issues,
                "asset-dpi",
                "critical",
                f"Asset instance '{instance.get('id')}' is below {min_dpi:g} effective DPI.",
                instance_id=instance.get("id"),
                effective_dpi=[_round(effective_dpi_x), _round(effective_dpi_y)],
            )
    if not lock_aspect:
        add_issue(
            issues,
            "asset-lock-aspect",
            "critical",
            f"Asset instance '{instance.get('id')}' disables lock_aspect.",
            instance_id=instance.get("id"),
        )
    if aspect_delta > PUBLICATION_FLOORS["max_aspect_distortion_pct"]:
        add_issue(
            issues,
            "asset-aspect-distortion",
            "critical",
            f"Asset instance '{instance.get('id')}' exceeds aspect distortion floor.",
            instance_id=instance.get("id"),
            distortion_pct=_round(aspect_delta),
        )
    frame_line = instance.get("frame_line", asset.get("frame_line", image_treatment.get("border")))
    frame_line_width = instance.get(
        "frame_line_width", asset.get("frame_line_width", image_treatment.get("border_pt"))
    )
    return {
        "id": instance.get("id") or instance.get("asset"),
        "asset": instance.get("asset") or instance.get("asset_id"),
        "path": asset.get("resolved_path"),
        "portable_path": asset.get("portable_path"),
        "type": asset.get("asset_type"),
        "role": asset.get("role"),
        "fit": fit,
        "lock_aspect": lock_aspect,
        "x": number(instance.get("x")),
        "y": number(instance.get("y")),
        "width": frame_w,
        "height": frame_h,
        "placed_width": _round(placed_w, 4),
        "placed_height": _round(placed_h, 4),
        "rotation": number(instance.get("rotation"), 0.0),
        "opacity": number(instance.get("opacity"), 1.0),
        "z_index": int(instance.get("z_index", 0)),
        "layer": str(instance.get("layer", asset.get("layer", "content"))),
        "frame_line": frame_line,
        "frame_line_width": _round(number(frame_line_width), 3) if frame_line_width is not None else None,
        "replace_shape_id": instance.get("replace_shape_id"),
        "effective_dpi_x": _round(effective_dpi_x),
        "effective_dpi_y": _round(effective_dpi_y),
        "aspect_distortion_pct": _round(aspect_delta),
        "sha256": asset.get("sha256"),
    }
