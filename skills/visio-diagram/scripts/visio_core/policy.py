"""Mode inference, publication floors and blocking issue types."""

from __future__ import annotations

import json
from typing import Any

from .common import SpecError, add_issue, number

PUBLICATION_FLOORS = {
    "min_font_size_pt": 8.0,
    "min_line_width_pt": 0.5,
    "min_effective_dpi": 300.0,
    "max_aspect_distortion_pct": 1.0,
    "export_dpi": 600,
    "margin_mm": 5.0,
}


ROUTING_PUBLICATION_FLOORS = {
    "protected_page_edge_in": 2.5 / 25.4,
    "lane_separation_in": 2.0 / 25.4,
    "obstacle_clearance_in": 2.0 / 25.4,
    "max_bends": 4,
    "max_detour_ratio": 1.8,
    "endpoint_tolerance_in": 1.5 / 25.4,
    "static_render_tolerance_in": 2.0 / 25.4,
    "overlap_tolerance_in": 0.02,
}


def publication_enabled(spec: dict[str, Any]) -> bool:
    quality = spec.get("quality") or {}
    publication = spec.get("publication") or {}
    return (
        quality.get("profile") == "publication"
        or publication.get("profile") == "publication"
        or bool(publication.get("publication"))
        or effective_mode(spec) in {"hybrid", "reference-rebuild"}
    )


def effective_mode(spec: dict[str, Any]) -> str:
    mode = str(spec.get("mode") or "").strip().lower()
    if mode:
        if mode not in {"native", "hybrid", "reference-rebuild"}:
            raise SpecError("mode must be native, hybrid, or reference-rebuild.")
        return mode
    if spec.get("reference_image"):
        return "reference-rebuild"
    if spec.get("assets") or spec.get("asset_instances"):
        return "hybrid"
    return "native"


def apply_publication_floors(spec: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
    compiled = json.loads(json.dumps(spec, ensure_ascii=False))
    publication = compiled.setdefault("publication", {})
    quality = compiled.setdefault("quality", {})
    policy = {
        "profile": "publication" if publication_enabled(compiled) else "draft",
        "floors": PUBLICATION_FLOORS,
        "applied": [],
    }
    if policy["profile"] != "publication":
        return policy

    quality["enabled"] = True
    quality["profile"] = "publication"
    for field in ("min_font_size_pt", "min_line_width_pt", "margin_mm"):
        floor = PUBLICATION_FLOORS[field]
        # Static and rendered checks used opposite precedence. Both use the
        # strictest requested value, including when the mode was inferred.
        old_values = [obj[field] for obj in (publication, quality) if field in obj]
        effective = max([floor] + [number(value) for value in old_values])
        if not old_values or any(number(value) < effective for value in old_values):
            policy["applied"].append(
                {"field": field, "from": min(old_values, key=number, default=None), "to": effective}
            )
        publication[field] = quality[field] = effective
    if number(publication.get("export_dpi"), 0) < PUBLICATION_FLOORS["export_dpi"]:
        old_value = publication.get("export_dpi")
        publication["export_dpi"] = PUBLICATION_FLOORS["export_dpi"]
        policy["applied"].append(
            {"field": "export_dpi", "from": old_value, "to": PUBLICATION_FLOORS["export_dpi"]}
        )
    publication.setdefault("raster_extent", "page")
    quality.update(check_overlap=True, check_fonts=True, check_text_overflow=True)
    if policy["applied"]:
        add_issue(
            issues,
            "publication-floor-applied",
            "info",
            "Publication floors were applied; lower configured thresholds cannot produce publication_pass.",
            applied=policy["applied"],
        )
    spec.clear()
    spec.update(compiled)
    return policy


def _is_publication_hard_issue(issue: dict[str, Any]) -> bool:
    return issue.get("code") in {
        "minimum-font-size",
        "effective-font-size",
        "minimum-line-width",
        "shape-overlap",
        "text-overflow",
        "font-resolution",
        "font-substitution",
        "asset-dpi",
        "asset-missing",
        "asset-absolute-path",
        "asset-aspect-distortion",
        "asset-lock-aspect",
        "asset-fit",
        "asset-import-failed",
        "asset-manifest-missing",
        "asset-size-mismatch",
        "asset-region-out-of-bounds",
        "asset-region-too-small",
        "asset-region-blank",
        "asset-region-oversized",
        "asset-region-audit-error",
        "provenance-generated-measured",
        "reference-image-missing",
        "reference-structure-missing",
        "reference-image-read-error",
        "reference-image-dimensions",
        "reference-image-unsupported-format",
        "reference-evidence-schema",
        "reference-evidence-image",
        "reference-evidence-image-read-error",
        "reference-evidence-image-dimensions",
        "reference-evidence-image-hash",
        "reference-evidence-provenance",
        "reference-evidence-coordinate-system",
        "reference-bbox-invalid",
        "reference-threshold-invalid",
        "reference-required-node-ratio",
        "reference-required-element",
        "reference-optional-reason",
        "reference-panel-coverage",
        "reference-node-coverage",
        "reference-connector-coverage",
        "reference-reading-order",
        "reference-position-deviation",
        "reference-panel-geometry",
        "reference-node-geometry",
        "reference-node-panel-membership",
        "reference-panel-count-mismatch",
        "reference-duplicate-mapping",
        "reference-connector-duplicate-mapping",
        "reference-connector-endpoint-mismatch",
        "reference-connector-identity-mismatch",
        "reference-connector-direction",
        "reference-extra-connector",
        "reference-unknown-id",
        "reference-id-duplicate",
        "reference-node-id-missing",
        "reference-panel-id-missing",
        "reference-connector-id-missing",
        "reference-connector-endpoint",
        "group-invalid",
        "group-id-missing",
        "group-duplicate",
        "group-cycle",
        "group-missing-parent",
        "group-illegal-nesting",
        "group-missing-member",
        "group-duplicate-ownership",
        "output-missing",
        "output-empty",
        "connector-through-node",
        "connector-crossing",
        "connector-render-count",
        "connector-missing-rendered-shape",
        "connector-render-fragment",
        "connector-invisible-line",
        "connector-missing-arrow",
    }
