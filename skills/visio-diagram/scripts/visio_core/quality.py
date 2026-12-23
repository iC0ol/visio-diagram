"""Combine render evidence and verified visual review into a delivery decision."""

from __future__ import annotations

import math
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

from . import common
from .common import (
    _round,
    add_issue,
    as_list,
    image_pixel_dimensions,
    in_to_mm,
    load_json,
    number,
    relative_path,
    sha256_file,
    write_json,
)
from .formula import FORMULA_MARKER_RE
from .policy import _is_publication_hard_issue
from .route_audit import connector_geometry_issues, rendered_connector_routing_audit
from .svg import _xml_local_name

ARTIFACT_REVIEW_SCHEMA_VERSION = 1


REFERENCE_RENDER_COMPARISON_MAX_PIXELS = 16_000_000


VISUAL_REVIEW_SCORE_FIELDS = (
    "information_hierarchy",
    "semantic_completeness_reference",
    "layout_alignment_whitespace",
    "typography_publication_readability",
    "connector_clarity",
    "asset_rendering_style",
    "visio_editability",
)


REQUIRED_REVIEW_ROLES = ("vsdx", "svg", "pdf", "png")


def _review_exports(
    quality: dict[str, Any],
    compiled: dict[str, Any],
    exports: list[str],
    issues: list[dict[str, Any]],
) -> list[str]:
    """Keep the native PDF in export QA, but review the actual delivery PDF."""
    if "publication_pdf" not in quality:
        return exports
    report = quality["publication_pdf"] or {}
    output = Path(compiled["output"]).resolve()
    candidate = output.with_name(output.stem + "-publication.pdf")
    expected = {"source_vsdx": output, "publication_pdf": candidate}
    for role, suffix in (("source_svg", ".svg"), ("native_pdf", ".pdf")):
        matches = [Path(path).resolve() for path in exports if Path(path).suffix.lower() == suffix]
        if len(matches) != 1 or matches[0] == candidate:
            add_issue(issues, "publication-pdf-input", "critical", f"Expected one distinct {role}.")
        else:
            expected[role] = matches[0]
    if report.get("status") != "technical_pass":
        add_issue(issues, "publication-pdf-status", "critical", "Publication conversion did not pass.")
    for role, path in expected.items():
        record = report.get(role) or {}
        if (
            not path.is_file()
            or Path(record.get("path") or "").resolve() != path
            or record.get("sha256") != sha256_file(path)
        ):
            add_issue(
                issues,
                "publication-pdf-binding",
                "critical",
                f"Missing or changed {role} since conversion.",
                path=str(path),
            )
    return [str(candidate)] + [path for path in exports if Path(path).suffix.lower() != ".pdf"]


def finalize_quality(
    quality: dict[str, Any],
    compiled_spec: dict[str, Any],
    asset_audit: dict[str, Any] | None,
    export_paths: list[str],
) -> dict[str, Any]:
    issues = list(quality.get("issues") or [])
    issues.extend(connector_geometry_issues(compiled_spec))
    if compiled_spec.get("connectors") and (export_paths or compiled_spec.get("_connector_routing_audit")):
        connector_visibility = quality.get("connector_visibility") or {}
        connector_routing = rendered_connector_routing_audit(
            compiled_spec,
            export_paths,
            connector_visibility,
        )
        quality["connector_routing"] = connector_routing
        issues.extend(connector_routing.get("issues") or [])
        routing_audit_path = compiled_spec.get("_connector_routing_audit")
        if routing_audit_path:
            write_json(Path(str(routing_audit_path)), connector_routing)
    if asset_audit:
        issues.extend(asset_audit.get("issues") or [])
        quality["asset_audit"] = asset_audit
        quality["editability_summary"] = asset_audit.get("editability_summary", {})
        quality["provenance_summary"] = asset_audit.get("provenance_summary", {})
        issues.extend(asset_region_issues(compiled_spec, asset_audit, export_paths))

    reference_audit_path = compiled_spec.get("_reference_audit")
    if reference_audit_path and Path(reference_audit_path).exists():
        reference_audit = load_json(Path(reference_audit_path))
        quality["reference_audit"] = reference_audit
        issues.extend(reference_audit.get("issues") or [])

    reference_render = reference_render_audit(compiled_spec, export_paths)
    if reference_render is not None:
        quality["reference_render"] = reference_render
        if reference_render.get("status") == "fail":
            add_issue(
                issues,
                "reference-render-audit-failed",
                "critical",
                "Reference/export image comparison could not produce trustworthy evidence.",
                details=reference_render.get("reason"),
            )

    for path_value in export_paths:
        path = Path(path_value)
        if not path.exists():
            add_issue(issues, "output-missing", "critical", "Expected export does not exist.", path=path_value)
        elif path.stat().st_size <= 0:
            add_issue(issues, "output-empty", "critical", "Expected export is empty.", path=path_value)

    publication = compiled_spec.get("publication") or {}
    page = compiled_spec.get("page") or {}
    quality["target_width_mm"] = (
        publication.get("target_width_mm")
        or publication.get("width_mm")
        or (in_to_mm(number(page.get("width"), 0)) if page.get("width") else None)
    )
    quality["actual_page_size"] = {
        "width_in": page.get("width"),
        "height_in": page.get("height"),
        "width_mm": _round(in_to_mm(number(page.get("width"), 0)), 3) if page.get("width") else None,
        "height_mm": _round(in_to_mm(number(page.get("height"), 0)), 3) if page.get("height") else None,
    }
    quality["publication_policy"] = compiled_spec.get("_quality_policy", {})
    quality["mode"] = compiled_spec.get("_mode", "native")
    quality["checks"] = list(
        dict.fromkeys(
            as_list(quality.get("checks"))
            + [
                "asset-embedding",
                "asset-dpi",
                "asset-provenance",
                "output-existence",
                "editability-summary",
                "connector-routing",
                "reference-render",
                "manual-visual-review",
            ]
        )
    )
    issues.extend(required_glue_issues(compiled_spec, quality))
    issues.extend(formula_render_issues(compiled_spec, quality, export_paths))
    review_exports = _review_exports(quality, compiled_spec, export_paths, issues)
    quality["issues"] = issues
    quality["issue_count"] = len(issues)
    quality["critical_issue_count"] = sum(
        1 for issue in issues if issue.get("severity") == "critical" or _is_publication_hard_issue(issue)
    )
    blocking_issues = [issue for issue in issues if issue.get("severity") != "info"]
    quality["visual_review"] = evaluate_visual_review(compiled_spec, review_exports, quality["target_width_mm"])
    quality["quality_dimensions"] = build_quality_dimensions(quality, compiled_spec, asset_audit, export_paths)
    if quality["critical_issue_count"]:
        quality["status"] = "fail"
    elif (compiled_spec.get("_quality_policy") or {}).get("profile") == "publication":
        if blocking_issues:
            quality["status"] = "publication_warning"
        elif quality["visual_review"]["confirmed"] and quality["visual_review"].get("valid"):
            # A reviewer may confirm the artifact only after the render-to-
            # reference evidence is available. A high pixel delta is not a
            # technical error by itself, but it must not be mislabeled as an
            # application-level publication pass.
            effective_reference_render = quality.get("reference_render")
            if (
                isinstance(effective_reference_render, dict)
                and effective_reference_render.get("status") != "pass"
            ):
                quality["status"] = "reference_render_review_required"
            else:
                quality["status"] = "publication_pass"
        else:
            quality["status"] = "visual_review_required"
    elif issues:
        quality["status"] = (
            "publication_warning" if compiled_spec.get("_mode") in {"hybrid", "reference-rebuild"} else "draft"
        )
    else:
        quality["status"] = "technical_pass"
    return quality


def reference_render_audit(compiled_spec: dict[str, Any], export_paths: list[str]) -> dict[str, Any] | None:
    """Compare exported pixels to the reference and write inspectable evidence.

    This is deliberately called *reference_render*, not a semantic topology
    check.  It normalizes only canvas size; MAE is a coarse signal and cannot
    prove labels or formulas.  A human review and the separate structure audit
    are still required before publication_pass.
    """
    raw_reference = compiled_spec.get("_reference_image_path")
    if not raw_reference:
        return None
    reference_path = Path(str(raw_reference))
    png_path = next(
        (
            Path(str(path))
            for path in export_paths
            if Path(str(path)).suffix.lower() == ".png" and Path(str(path)).exists()
        ),
        None,
    )
    if png_path is None:
        return {
            "status": "fail",
            "reason": "PNG export is required for reference-render comparison but was not found.",
            "reference_path": str(reference_path),
            "export_png": None,
        }
    if not reference_path.exists():
        return {
            "status": "fail",
            "reason": "The configured reference image no longer exists.",
            "reference_path": str(reference_path),
            "export_png": str(png_path),
        }
    try:
        from PIL import Image, ImageChops, ImageStat

        old_max_pixels = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = common.REFERENCE_IMAGE_MAX_PIXELS
        try:
            with Image.open(reference_path) as reference_original, Image.open(png_path) as exported_original:
                reference_source_size = reference_original.size
                export_source_size = exported_original.size
                source_pixels = reference_source_size[0] * reference_source_size[1]
                scale = min(1.0, math.sqrt(REFERENCE_RENDER_COMPARISON_MAX_PIXELS / source_pixels))
                comparison_size = (
                    max(1, round(reference_source_size[0] * scale)),
                    max(1, round(reference_source_size[1] * scale)),
                )
                # The source itself remains protected by the explicit trusted
                # ceiling.  Downsample before RGB conversion so a very large
                # verified reference cannot create unbounded comparison images.
                reference = reference_original.resize(comparison_size, Image.Resampling.LANCZOS).convert("RGB")
                exported = exported_original.resize(comparison_size, Image.Resampling.LANCZOS).convert("RGB")
                difference = ImageChops.difference(reference, exported)
                mean_channels = ImageStat.Stat(difference).mean
                normalized_mae = sum(mean_channels) / (len(mean_channels) * 255.0)
                overlay = Image.blend(reference, exported, 0.5)
                # Boost differences so a reviewer can see local deviations without
                # treating this diagnostic image as a generated diagram asset.
                difference_preview = difference.point(lambda value: min(255, value * 3))
                output = Path(str(compiled_spec.get("output") or png_path)).resolve()
                evidence_dir = output.parent
                stem = output.stem
                overlay_path = evidence_dir / f"{stem}-reference-overlay.png"
                difference_path = evidence_dir / f"{stem}-reference-difference.png"

                def save_evidence_if_changed(candidate: Any, path: Path) -> None:
                    if path.exists():
                        try:
                            with Image.open(path) as current_original:
                                current = current_original.convert(candidate.mode)
                                if (
                                    current.size == candidate.size
                                    and ImageChops.difference(current, candidate).getbbox() is None
                                ):
                                    return
                        except OSError:
                            # A changed/unreadable evidence image must still be
                            # replaced or fail; never reuse it without comparison.
                            pass
                    candidate.save(path)

                save_evidence_if_changed(overlay, overlay_path)
                save_evidence_if_changed(difference_preview, difference_path)
            quality = compiled_spec.get("quality") or {}
            raw_threshold = quality.get("reference_similarity_max_mae", 0.20)
            try:
                requested_threshold = float(raw_threshold)
            except (TypeError, ValueError):
                requested_threshold = math.nan
            # Pixel MAE is only a coarse rendered-image signal, but the previous
            # 0.35 default accepted visibly different page composition.  Keep a
            # strict publication ceiling and allow a fixture to demand a lower one.
            threshold = (
                min(requested_threshold, 0.20)
                if math.isfinite(requested_threshold) and requested_threshold > 0
                else 0.20
            )
            return {
                "status": "pass" if normalized_mae <= threshold else "required_review",
                "reference_path": str(reference_path),
                "export_png": str(png_path),
                "reference_size_px": list(reference_source_size),
                "export_size_px": list(export_source_size),
                "comparison_size_px": list(comparison_size),
                "normalized_mean_absolute_error": _round(normalized_mae, 6),
                "threshold": threshold,
                "overlay_path": str(overlay_path),
                "difference_path": str(difference_path),
                "ocr": {
                    "status": "not_run",
                    "reason": "No trusted OCR backend is bundled; text/formula legibility requires human review.",
                },
                "limitations": [
                    "Images are resized to a bounded reference-derived comparison canvas.",
                    "The source image is opened only within the configured trusted-pixel ceiling.",
                    "Pixel MAE cannot validate semantic topology, text transcription, or mathematical baseline placement.",
                    "A passing metric is diagnostic evidence, not human visual confirmation.",
                ],
            }
        finally:
            Image.MAX_IMAGE_PIXELS = old_max_pixels
    except Exception as exc:
        return {
            "status": "fail",
            "reason": f"Reference/export image comparison failed: {exc}",
            "reference_path": str(reference_path),
            "export_png": str(png_path),
        }


def required_glue_issues(compiled_spec: dict[str, Any], quality: dict[str, Any]) -> list[dict[str, Any]]:
    constraints = compiled_spec.get("hard_constraints") or {}
    if not constraints.get("require_glued_connectors") or not compiled_spec.get("connectors"):
        return []
    visibility = quality.get("connector_visibility")
    if not isinstance(visibility, dict):
        return [
            {
                "code": "hard-constraint-glued-connectors",
                "severity": "critical",
                "message": "require_glued_connectors needs rendered connector visibility evidence; no audit was supplied.",
            }
        ]
    problems: list[dict[str, Any]] = []
    for record in as_list(visibility.get("connectors")):
        if not isinstance(record, dict) or not record.get("begin_glued") or not record.get("end_glued"):
            problems.append(
                {
                    "code": "hard-constraint-glued-connectors",
                    "severity": "critical",
                    "connector_id": record.get("id") if isinstance(record, dict) else None,
                    "message": "Every required connector must have independently audited glued begin and end endpoints.",
                }
            )
    if visibility.get("status") != "pass" or len(as_list(visibility.get("connectors"))) != len(
        as_list(compiled_spec.get("connectors"))
    ):
        problems.append(
            {
                "code": "hard-constraint-glued-connectors",
                "severity": "critical",
                "message": "Connector visibility audit did not certify the complete required connector set.",
            }
        )
    return problems


def formula_render_issues(
    compiled_spec: dict[str, Any], quality: dict[str, Any], export_paths: list[str]
) -> list[dict[str, Any]]:
    """Fail closed when a formula's actual rendered evidence disagrees with its IR.

    SVG text is useful evidence only for native rich text.  MathType OLE usually
    exports vector geometry, so its provenance is checked from the Visio-object
    audit instead.  PDF is deliberately not treated as a text oracle for OLE
    equations because vector export commonly has no extractable text layer.
    """
    formula_audit = _audit_from_compiled(compiled_spec, "_formula_audit") or {}
    formulas = [item for item in as_list(formula_audit.get("formulas")) if isinstance(item, dict)]
    if not formulas:
        return []
    issues: list[dict[str, Any]] = []
    formula_render = quality.get("formula_render")
    if not isinstance(formula_render, dict):
        add_issue(
            issues,
            "formula-render-evidence-missing",
            "critical",
            "Formula declarations require a rendered formula audit.",
        )
        return issues
    records = {
        str(record.get("shape_id")): record
        for record in as_list(formula_render.get("formulas"))
        if isinstance(record, dict)
    }
    # Visio can emit each rich-text run in a separate <tspan>; raw XML string
    # membership would therefore turn a correct subscript into a false failure.
    # Element.text alone drops the tail after a <tspan>, while root.itertext()
    # also includes metadata descendants and can duplicate visual text. Extract
    # each SVG <text> element's complete visual stream, including tspan tails.
    svg_text = ""
    for raw_path in export_paths:
        path = Path(str(raw_path))
        if path.suffix.lower() == ".svg" and path.exists():
            try:
                root = ET.parse(path).getroot()
                svg_text += "".join(
                    "".join(element.itertext())
                    for element in root.iter()
                    if _xml_local_name(element.tag) == "text"
                )
            except (ET.ParseError, OSError):
                # A parse error is treated as absent formula evidence below.
                continue
    for formula in formulas:
        shape_id = str(formula.get("shape_id") or "")
        mode = str(formula.get("mode") or "")
        record = records.get(shape_id)
        if not record or record.get("status") != "pass":
            add_issue(
                issues,
                "formula-render-failed",
                "critical",
                "Formula renderer did not produce verified evidence for a declared formula.",
                shape_id=shape_id,
                mode=mode,
            )
            continue
        display_text = str(formula.get("display_text") or "")
        if FORMULA_MARKER_RE.search(display_text):
            add_issue(
                issues,
                "formula-display-syntax-marker",
                "critical",
                "Formula display text contains a visible TeX syntax marker.",
                shape_id=shape_id,
                display_text=display_text,
            )
        if mode == "native_rich_text":
            # The source must be represented by its display glyphs, never by a
            # literal TeX marker. We only require compact textual evidence for
            # the display string; Visio may split it across SVG tspans.
            normalized_display = unicodedata.normalize("NFC", "".join(display_text.split()))
            normalized_svg = unicodedata.normalize("NFC", "".join(svg_text.split()))
            if normalized_display and normalized_display not in normalized_svg:
                add_issue(
                    issues,
                    "formula-svg-display-missing",
                    "critical",
                    "Native rich-text formula display string was not found in the SVG export.",
                    shape_id=shape_id,
                    expected=display_text,
                )
            source = str(formula.get("source") or "")
            normalized_source = unicodedata.normalize("NFC", "".join(source.split()))
            if normalized_source and FORMULA_MARKER_RE.search(source) and normalized_source in normalized_svg:
                add_issue(
                    issues,
                    "formula-svg-syntax-marker",
                    "critical",
                    "Native rich-text SVG still contains the literal formula source syntax marker.",
                    shape_id=shape_id,
                    source=source,
                )
        elif mode == "mathtype":
            if (
                record.get("object_type") != "ole"
                or str(record.get("prog_id") or "").casefold() != "equation.dsmt4"
            ):
                add_issue(
                    issues,
                    "formula-mathtype-object-mismatch",
                    "critical",
                    "MathType formula is not backed by a verified Equation.DSMT4 OLE object.",
                    shape_id=shape_id,
                    object_type=record.get("object_type"),
                    prog_id=record.get("prog_id"),
                )
            if not record.get("mathml_verified"):
                add_issue(
                    issues,
                    "formula-mathtype-content-unverified",
                    "critical",
                    "MathType OLE object did not read back the expected MathML content.",
                    shape_id=shape_id,
                )
    return issues


def _audit_from_compiled(compiled_spec: dict[str, Any], key: str) -> dict[str, Any] | None:
    path = compiled_spec.get(key)
    if not path or not Path(str(path)).exists():
        return None
    try:
        value = load_json(Path(str(path)))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def build_quality_dimensions(
    quality: dict[str, Any],
    compiled_spec: dict[str, Any],
    asset_audit: dict[str, Any] | None,
    export_paths: list[str],
) -> dict[str, Any]:
    output_path = Path(str(compiled_spec.get("output") or "")) if compiled_spec.get("output") else None
    file_paths = [Path(str(path)) for path in export_paths]
    if output_path is not None and output_path.suffix.lower() == ".vsdx":
        file_paths.insert(0, output_path)
    if file_paths:
        missing = [str(path) for path in file_paths if not path.exists() or path.stat().st_size <= 0]
        file_status = "fail" if missing else "pass"
    else:
        missing = []
        file_status = "not_evaluated"

    layout_codes = {
        "page-margin",
        "shape-overlap",
        "minimum-font-size",
        "effective-font-size",
        "minimum-line-width",
        "text-contrast",
        "content-coverage",
        "text-overflow",
    }
    layout_issues = [issue for issue in as_list(quality.get("issues")) if issue.get("code") in layout_codes]
    layout_status = "fail" if any(issue.get("severity") != "info" for issue in layout_issues) else "pass"

    connectors = as_list(compiled_spec.get("connectors"))
    visibility = quality.get("connector_visibility")
    routing = quality.get("connector_routing")
    if not connectors:
        topology_status = "not_applicable"
    elif isinstance(visibility, dict):
        topology_status = "pass"
        if visibility.get("status") != "pass":
            topology_status = "fail"
        if isinstance(routing, dict) and routing.get("status") != "pass":
            topology_status = "fail"
        if any(
            issue.get("code") == "hard-constraint-glued-connectors" for issue in as_list(quality.get("issues"))
        ):
            topology_status = "fail"
    elif (compiled_spec.get("hard_constraints") or {}).get("require_glued_connectors"):
        topology_status = "fail"
    else:
        topology_status = "not_evaluated"

    formula_audit = _audit_from_compiled(compiled_spec, "_formula_audit")
    if formula_audit is None:
        formula_status = (
            "not_evaluated"
            if any(isinstance(shape.get("formula"), dict) for shape in as_list(compiled_spec.get("shapes")))
            else "not_applicable"
        )
        formula_evidence = None
    else:
        formula_status = (
            "fail"
            if formula_audit.get("status") == "fail"
            else ("pass" if formula_audit.get("formula_count", 0) else "not_applicable")
        )
        formula_evidence = {
            "path": compiled_spec.get("_formula_audit"),
            "formula_count": formula_audit.get("formula_count", 0),
        }
    formula_render = quality.get("formula_render")
    if isinstance(formula_render, dict) and formula_render.get("status") != "pass":
        formula_status = "fail"
    if isinstance(formula_render, dict):
        formula_evidence = dict(formula_evidence or {})
        formula_evidence["rendered"] = True
        formula_evidence["render_status"] = formula_render.get("status")

    formula_semantic_issues = [
        issue for issue in as_list(quality.get("issues")) if str(issue.get("code") or "").startswith("formula-")
    ]
    formula_semantic_status = (
        "fail" if any(issue.get("severity") != "info" for issue in formula_semantic_issues) else formula_status
    )

    reference_audit = _audit_from_compiled(compiled_spec, "_reference_audit")
    reference_status = (
        "not_applicable"
        if reference_audit is None
        else ("pass" if reference_audit.get("status") == "pass" else "fail")
    )
    reference_render = quality.get("reference_render")
    if not isinstance(reference_render, dict):
        reference_similarity_status = "not_applicable" if reference_audit is None else "not_evaluated"
        reference_similarity_evidence = None
    else:
        raw_render_status = str(reference_render.get("status") or "not_evaluated")
        # Pixel comparison is intentionally a separate, diagnostic gate: a
        # value above threshold needs review and never masquerades as a pass.
        reference_similarity_status = raw_render_status
        reference_similarity_evidence = {
            "reference_path": reference_render.get("reference_path"),
            "export_png": reference_render.get("export_png"),
            "normalized_mean_absolute_error": reference_render.get("normalized_mean_absolute_error"),
            "threshold": reference_render.get("threshold"),
            "overlay_path": reference_render.get("overlay_path"),
            "difference_path": reference_render.get("difference_path"),
            "ocr_status": (reference_render.get("ocr") or {}).get("status"),
        }

    review = quality.get("visual_review") or {}
    if review.get("confirmed") and review.get("valid"):
        human_status = "confirmed"
    elif (
        review.get("template_written")
        or review.get("template_refreshed")
        or review.get("problems") == ["not confirmed"]
    ):
        human_status = "required"
    elif review.get("path"):
        human_status = "invalid"
    else:
        human_status = "required"

    return {
        "file_export": {"status": file_status, "missing": missing, "expected_count": len(file_paths)},
        "layout": {"status": layout_status, "issue_count": len(layout_issues)},
        "connection_topology": {
            "status": topology_status,
            "expected_edge_count": len(connectors),
            "rendered_edge_count": len(as_list((visibility or {}).get("connectors")))
            if isinstance(visibility, dict)
            else None,
            "evidence": {
                "visibility": bool(isinstance(visibility, dict)),
                "routing": bool(isinstance(routing, dict)),
            },
        },
        "formula": {"status": formula_semantic_status, "evidence": formula_evidence},
        "formula_technical": {"status": formula_status, "evidence": formula_evidence},
        "formula_semantic": {"status": formula_semantic_status, "issue_count": len(formula_semantic_issues)},
        "reference_structure": {
            "status": reference_status,
            "evidence": {"path": compiled_spec.get("_reference_audit")} if reference_audit else None,
        },
        "reference_similarity": {
            "status": reference_similarity_status,
            "evidence": reference_similarity_evidence,
            "scope": "rendered pixel comparison only; does not replace reference_structure or human review",
        },
        "human_visual_review": {
            "status": human_status,
            "confirmed": bool(review.get("confirmed")),
            "valid": bool(review.get("valid")),
            "path": review.get("path"),
        },
    }


def evaluate_visual_review(
    compiled_spec: dict[str, Any], export_paths: list[str], target_width_mm: Any
) -> dict[str, Any]:
    review_path = (
        Path(str(compiled_spec.get("_visual_review_path") or "")).resolve()
        if compiled_spec.get("_visual_review_path")
        else None
    )
    fallback_output = Path(str(compiled_spec.get("output"))).resolve() if compiled_spec.get("output") else None
    base_dir = (
        review_path.parent if review_path else (fallback_output.parent if fallback_output else Path.cwd())
    )
    artifact_paths = _expected_artifact_paths(compiled_spec, export_paths, base_dir)
    expected = [_artifact_record(path, base_dir) for path in artifact_paths]
    message = "Independent review must inspect final PNG/PDF/VSDX and bind approval to artifact hashes."
    if review_path is None:
        return {
            "required": True,
            "confirmed": False,
            "valid": False,
            "path": None,
            "message": message,
            "artifacts": expected,
        }
    if not review_path.exists():
        template = {
            "schema_version": ARTIFACT_REVIEW_SCHEMA_VERSION,
            "reviewer": None,
            "reviewed_at": None,
            "review_method": None,
            "target_width_mm": target_width_mm,
            "confirmed": False,
            "score_scale": "0-5, numeric integers or half-points only",
            "scores": {field: None for field in VISUAL_REVIEW_SCORE_FIELDS},
            "evidence": "",
            "artifacts": expected,
        }
        write_json(review_path, template)
        return {
            "required": True,
            "confirmed": False,
            "valid": False,
            "path": str(review_path),
            "message": message,
            "artifacts": expected,
            "template_written": True,
        }
    try:
        review = load_json(review_path)
        if not isinstance(review, dict):
            raise ValueError("Expected a JSON object.")
        if not isinstance(review.get("confirmed", False), bool):
            raise ValueError("confirmed must be a JSON boolean.")
        if not isinstance(review.get("scores", {}), dict):
            raise ValueError("scores must be a JSON object.")
    except Exception as exc:
        return {
            "required": True,
            "confirmed": False,
            "valid": False,
            "path": str(review_path),
            "message": f"Cannot parse visual review file: {exc}",
            "artifacts": expected,
        }
    if review.get("confirmed") is not True:
        refreshed = {
            "schema_version": ARTIFACT_REVIEW_SCHEMA_VERSION,
            "reviewer": review.get("reviewer"),
            "reviewed_at": review.get("reviewed_at"),
            "review_method": review.get("review_method"),
            "target_width_mm": target_width_mm,
            "confirmed": False,
            "score_scale": "0-5, numeric integers or half-points only",
            "scores": review.get("scores") or {field: None for field in VISUAL_REVIEW_SCORE_FIELDS},
            "evidence": review.get("evidence", ""),
            "artifacts": expected,
        }
        write_json(review_path, refreshed)
        return {
            "required": True,
            "confirmed": False,
            "valid": False,
            "path": str(review_path),
            "message": message,
            "artifacts": expected,
            "template_refreshed": True,
            "problems": ["not confirmed"],
        }
    problems: list[str] = []
    # A matching filename left by an earlier run does not prove this export.
    submitted = {Path(path).resolve() for path in export_paths}
    for path in artifact_paths:
        if path.suffix.lower() != ".vsdx" and path not in submitted:
            problems.append(f"missing current export for {path.name}")
    if review.get("schema_version") != ARTIFACT_REVIEW_SCHEMA_VERSION:
        problems.append("schema_version mismatch")
    for field in ("reviewer", "reviewed_at", "review_method", "evidence"):
        if not isinstance(review.get(field), str) or not review.get(field).strip():
            problems.append(f"missing {field}")
    reviewed_at = review.get("reviewed_at")
    if isinstance(reviewed_at, str) and reviewed_at.strip():
        try:
            datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
        except ValueError:
            problems.append("invalid reviewed_at timestamp")
    scores = review.get("scores") or {}
    score_values: list[float] = []
    if set(scores.keys()) != set(VISUAL_REVIEW_SCORE_FIELDS):
        missing = [field for field in VISUAL_REVIEW_SCORE_FIELDS if field not in scores]
        extra = [field for field in scores.keys() if field not in VISUAL_REVIEW_SCORE_FIELDS]
        if missing:
            problems.append(f"missing score fields: {', '.join(missing)}")
        if extra:
            problems.append(f"unknown score fields: {', '.join(extra)}")
    for field in VISUAL_REVIEW_SCORE_FIELDS:
        value = scores.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            problems.append(f"invalid score {field}")
            continue
        value = float(value)
        if value < 0 or value > 5 or abs(value * 2 - round(value * 2)) > 1e-9:
            problems.append(f"score out of range {field}")
            continue
        score_values.append(value)
    if score_values and (sum(score_values) < 29 or min(score_values) < 4):
        problems.append("scores below publication threshold")
    reviewed_items = [item for item in as_list(review.get("artifacts")) if isinstance(item, dict)]
    role_counts: dict[str, int] = {}
    path_counts: dict[str, int] = {}
    for item in reviewed_items:
        role = str(item.get("role", "")).lower()
        path_key = str(item.get("path", "")).replace("\\", "/")
        role_counts[role] = role_counts.get(role, 0) + 1
        path_counts[path_key] = path_counts.get(path_key, 0) + 1
    duplicate_roles = sorted(role for role, count in role_counts.items() if role and count > 1)
    duplicate_paths = sorted(path for path, count in path_counts.items() if path and count > 1)
    if duplicate_roles:
        problems.append(f"duplicate artifact roles: {', '.join(duplicate_roles)}")
    if duplicate_paths:
        problems.append(f"duplicate artifact paths: {', '.join(duplicate_paths)}")
    reviewed = {
        (str(item.get("role", "")).lower(), str(item.get("path", "")).replace("\\", "/")): item
        for item in reviewed_items
    }
    for artifact in expected:
        key = artifact["path"].replace("\\", "/")
        role = artifact["role"]
        item = reviewed.get((role, key))
        if not item:
            problems.append(f"missing artifact review for {role}:{key}")
            continue
        if artifact.get("sha256") is None or artifact.get("bytes") in (None, 0):
            problems.append(f"missing artifact on disk for {role}:{key}")
        if item.get("sha256") != artifact.get("sha256"):
            problems.append(f"hash mismatch for {key}")
        if role == "png" and (artifact.get("pixel_width") is None or artifact.get("pixel_height") is None):
            problems.append(f"missing expected PNG dimensions for {key}")
        if role == "png" and item.get("pixel_width") != artifact.get("pixel_width"):
            problems.append(f"pixel width mismatch for {key}")
        if role == "png" and item.get("pixel_height") != artifact.get("pixel_height"):
            problems.append(f"pixel height mismatch for {key}")
    valid = not problems
    return {
        "required": True,
        "confirmed": bool(review.get("confirmed")) and valid,
        "valid": valid,
        "path": str(review_path),
        "reviewer": review.get("reviewer"),
        "reviewed_at": review.get("reviewed_at"),
        "method": review.get("review_method"),
        "message": message,
        "artifacts": expected,
        "problems": problems,
    }


def _expected_artifact_paths(
    compiled_spec: dict[str, Any], export_paths: list[str], base_dir: Path
) -> list[Path]:
    output = Path(str(compiled_spec.get("output") or (base_dir / "figure.vsdx"))).resolve()
    stem = output.stem
    by_role: dict[str, Path] = {}
    if output.suffix.lower() == ".vsdx":
        by_role["vsdx"] = output
    for raw_path in export_paths:
        path = Path(raw_path).resolve()
        role = path.suffix.lower().lstrip(".")
        if role in REQUIRED_REVIEW_ROLES and role not in by_role:
            by_role[role] = path
    for role in REQUIRED_REVIEW_ROLES:
        if role not in by_role:
            by_role[role] = (base_dir / f"{stem}.{role}").resolve()
    return [by_role[role] for role in REQUIRED_REVIEW_ROLES]


def _artifact_record(path: Path, base_dir: Path) -> dict[str, Any]:
    record = {
        "role": path.suffix.lower().lstrip("."),
        "path": relative_path(path, base_dir),
        "sha256": sha256_file(path) if path.exists() else None,
        "bytes": path.stat().st_size if path.exists() else None,
    }
    record.update(image_pixel_dimensions(path))
    return record


def asset_region_issues(
    compiled_spec: dict[str, Any], asset_audit: dict[str, Any], export_paths: list[str]
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    instances = as_list(asset_audit.get("instances"))
    if not instances:
        return issues
    png_paths = [
        Path(path) for path in export_paths if Path(path).suffix.lower() == ".png" and Path(path).exists()
    ]
    if not png_paths:
        return issues
    try:
        from PIL import Image, ImageStat

        with Image.open(png_paths[0]) as image:
            width_px, height_px = image.width, image.height
            page = compiled_spec.get("page") or {}
            page_w = number(page.get("width"), 0)
            page_h = number(page.get("height"), 0)
            if page_w <= 0 or page_h <= 0:
                return issues
            sx = width_px / page_w
            sy = height_px / page_h
            for instance in instances:
                if instance.get("layer") == "background":
                    continue
                placed_w = number(instance.get("placed_width", instance.get("width")), 0)
                placed_h = number(instance.get("placed_height", instance.get("height")), 0)
                x = number(instance.get("x"), 0)
                y = number(instance.get("y"), 0)
                left = int(round((x - placed_w / 2) * sx))
                right = int(round((x + placed_w / 2) * sx))
                top = int(round(height_px - (y + placed_h / 2) * sy))
                bottom = int(round(height_px - (y - placed_h / 2) * sy))
                if (
                    left < 0
                    or top < 0
                    or right > width_px
                    or bottom > height_px
                    or right <= left
                    or bottom <= top
                ):
                    add_issue(
                        issues,
                        "asset-region-out-of-bounds",
                        "critical",
                        "Asset render region is outside the final PNG.",
                        instance_id=instance.get("id"),
                    )
                    continue
                region = image.crop(
                    (max(0, left), max(0, top), min(width_px, right), min(height_px, bottom))
                ).convert("RGB")
                if region.width * region.height < 16:
                    add_issue(
                        issues,
                        "asset-region-too-small",
                        "critical",
                        "Asset render region is too small to audit.",
                        instance_id=instance.get("id"),
                    )
                    continue
                stat = ImageStat.Stat(region)
                if max(stat.stddev) < 1.0:
                    add_issue(
                        issues,
                        "asset-region-blank",
                        "critical",
                        "Asset render region appears blank or uniform in the final PNG.",
                        instance_id=instance.get("id"),
                    )
                if (region.width / width_px) > 0.75 or (region.height / height_px) > 0.75:
                    add_issue(
                        issues,
                        "asset-region-oversized",
                        "critical",
                        "Asset render region is abnormally large in the final PNG.",
                        instance_id=instance.get("id"),
                    )
    except Exception as exc:
        add_issue(
            issues, "asset-region-audit-error", "critical", f"Could not audit asset regions in final PNG: {exc}"
        )
    return issues
