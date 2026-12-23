from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import visio_publication as publication  # noqa: E402
from visio_publication import asset_region_issues, compile_spec, finalize_quality, load_json, reference_image_decode_issues  # noqa: E402


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def write_review(path: Path, artifacts: list[Path], confirmed: bool = True) -> None:
    payload = {
        "schema_version": 1,
        "reviewer": "independent-test",
        "reviewed_at": "2026-07-17T00:00:00Z",
        "review_method": "unit fixture",
        "target_width_mm": 180,
        "confirmed": confirmed,
        "scores": {
            "information_hierarchy": 5,
            "semantic_completeness_reference": 5,
            "layout_alignment_whitespace": 5,
            "typography_publication_readability": 5,
            "connector_clarity": 5,
            "asset_rendering_style": 5,
            "visio_editability": 5,
        },
        "evidence": "Fixture review is bound to exported artifact hashes.",
        "artifacts": [
            {
                "role": artifact.suffix.lower().lstrip("."),
                "path": artifact.name,
                "sha256": sha256_file(artifact),
                "bytes": artifact.stat().st_size,
                "pixel_width": 20 if artifact.suffix.lower() == ".png" else None,
                "pixel_height": 12 if artifact.suffix.lower() == ".png" else None,
            }
            for artifact in artifacts
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def require_visio_or_skip(testcase: unittest.TestCase) -> None:
    health = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "scripts" / "visio.ps1"),
            "-HealthCheck",
        ],
        cwd=ROOT.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if health.returncode != 0:
        message = f"Visio COM health check unavailable: {health.stdout or health.stderr}"
        if os.environ.get("VISIO_E2E_REQUIRED") == "1":
            testcase.fail(message)
        testcase.skipTest(message)


def reference_structure() -> dict:
    return {
        "schema_version": 2,
        "source": "unit fixture",
        "thresholds": {
            "panel_coverage": 1.0,
            "node_coverage": 0.9,
            "major_connector_coverage": 0.9,
            "reading_order_agreement": 0.9,
            "mean_normalized_position_deviation": 0.12,
        },
        "panels": [{"id": "ref_panel", "label": "Panel", "required": True, "bbox": [0.08, 0.18, 0.84, 0.64]}],
        "nodes": [
            {"id": "ref_input", "label": "Input", "aliases": ["Source"], "required": True, "bbox": [0.16, 0.4, 0.18, 0.16], "panel_id": "ref_panel"},
            {"id": "ref_model", "label": "Model", "required": True, "bbox": [0.42, 0.4, 0.18, 0.16], "panel_id": "ref_panel"},
            {"id": "ref_output", "label": "Output", "required": True, "bbox": [0.68, 0.4, 0.18, 0.16], "panel_id": "ref_panel"},
        ],
        "major_connectors": [
            {"id": "ref_input_model", "from": "ref_input", "to": "ref_model", "required": True},
            {"id": "ref_model_output", "from": "ref_model", "to": "ref_output", "required": True},
        ],
        "reading_order": ["ref_input", "ref_model", "ref_output"],
        "rows": 1,
        "columns": 3,
    }


def reference_structure_v3(reference: Path, *, overrides: dict | None = None) -> dict:
    with Image.open(reference) as image:
        width_px, height_px = image.size
    structure = {
        "schema_version": 3,
        "reference_image": {
            "path": reference.name,
            "sha256": sha256_file(reference),
            "width_px": width_px,
            "height_px": height_px,
        },
        "analysis_provenance": {
            "method": "manual visual inspection fixture",
            "created_by": "unit-test",
            "created_at": "2026-07-22T00:00:00Z",
            "tool_version": "publication-v5-test",
            "independent_from_target_spec": True,
        },
        "coordinate_system": {
            "origin": "top-left",
            "units": "normalized_bbox",
            "bbox": "[x, y, width, height]",
        },
        "thresholds": {
            "panel_coverage": 1.0,
            "node_coverage": 0.95,
            "major_connector_coverage": 0.95,
            "reading_order_agreement": 0.95,
            "mean_normalized_position_deviation": 0.08,
        },
        "panels": [{"id": "ref_panel", "label": "Panel", "required": True, "bbox": [0.08, 0.18, 0.84, 0.64]}],
        "nodes": [
            {"id": "ref_input", "label": "Input", "aliases": ["Source"], "required": True, "bbox": [0.16, 0.4, 0.18, 0.16], "panel_id": "ref_panel"},
            {"id": "ref_model", "label": "Model", "required": True, "bbox": [0.42, 0.4, 0.18, 0.16], "panel_id": "ref_panel"},
            {"id": "ref_output", "label": "Output", "required": True, "bbox": [0.68, 0.4, 0.18, 0.16], "panel_id": "ref_panel"},
        ],
        "major_connectors": [
            {"id": "ref_input_model", "from": "ref_input", "to": "ref_model", "required": True, "directed": True},
            {"id": "ref_model_output", "from": "ref_model", "to": "ref_output", "required": True, "directed": True},
        ],
        "reading_order": ["ref_input", "ref_model", "ref_output"],
        "rows": 1,
        "columns": 3,
        "notes": "Fixture evidence is authored independently from the target Visio spec.",
    }
    if overrides:
        structure.update(overrides)
    return structure


def reference_rebuild_spec(reference_path: str = "reference.png", structure_path: str = "reference-structure.json") -> dict:
    return {
        "version": 2,
        "mode": "reference-rebuild",
        "theme": "research-hybrid-systems",
        "output": "out/reference.vsdx",
        "overwrite": True,
        "publication": {"width_mm": 180, "height_mm": 80, "target_width_mm": 180},
        "quality": {"enabled": True, "profile": "publication"},
        "reference_image": reference_path,
        "reference_structure": structure_path,
        "components": [{"id": "panel", "type": "panel", "reference_id": "ref_panel", "x": 3.54, "y": 1.58, "width": 6.0, "height": 2.0}],
        "shapes": [
            {"id": "input", "kind": "rectangle", "reference_id": "ref_input", "text": "Source", "x": 1.75, "y": 1.58, "width": 1.0, "height": 0.45},
            {"id": "model", "kind": "rectangle", "reference_id": "ref_model", "text": "Model", "x": 3.55, "y": 1.58, "width": 1.0, "height": 0.45},
            {"id": "output", "kind": "rectangle", "reference_id": "ref_output", "text": "Output", "x": 5.35, "y": 1.58, "width": 1.0, "height": 0.45},
        ],
        "connectors": [
            {"id": "input_model", "reference_id": "ref_input_model", "from": "input", "to": "model", "from_side": "right", "to_side": "left"},
            {"id": "model_output", "reference_id": "ref_model_output", "from": "model", "to": "output", "from_side": "right", "to_side": "left"},
        ],
        "exports": ["out/reference.svg", "out/reference.pdf", "out/reference.png"],
    }


def write_varied_svg(path: Path) -> None:
    path.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120" viewBox="0 0 240 120">
  <rect width="120" height="120" fill="#2458A6"/>
  <rect x="120" width="120" height="120" fill="#C94A2A"/>
  <circle cx="120" cy="60" r="38" fill="#F8FAFC" stroke="#5A43B5" stroke-width="12"/>
</svg>
""",
        encoding="utf-8",
    )


class PublicationV2Tests(unittest.TestCase):

    def test_write_json_does_not_rewrite_identical_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.json"
            payload = {"status": "pass", "items": [1, 2, 3]}
            publication.write_json(path, payload)
            os.utime(path, ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
            unchanged_mtime = path.stat().st_mtime_ns

            publication.write_json(path, payload)
            self.assertEqual(path.stat().st_mtime_ns, unchanged_mtime)

            publication.write_json(path, {"status": "updated"})
            self.assertEqual(load_json(path), {"status": "updated"})

    def test_formula_schema_compiles_to_one_editable_rich_text_shape_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/formula.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 120, "height_mm": 60, "font_size_pt": 10},
                "quality": {"enabled": True, "profile": "publication"},
                "hard_constraints": {
                    "formula_mode": "native_rich_text",
                    "allow_font_shrink": False,
                    "require_native_shapes": True,
                },
                "shapes": [
                    {
                        "id": "formula",
                        "kind": "rectangle",
                        "text": "xt",
                        "formula": {
                            "mode": "native_rich_text",
                            "source": "x_t",
                            "display_text": "xt",
                            "runs": [
                                {"text": "x", "script": "normal", "font_family": "Cambria Math", "font_size_pt": 10},
                                {"text": "t", "script": "sub", "baseline_offset_pt": -2, "font_family": "Cambria Math", "font_size_pt": 7},
                            ],
                        },
                        "x": 2,
                        "y": 1,
                        "width": 1.4,
                        "height": 0.6,
                        "font_family": "Cambria Math",
                        "font_size": 10,
                    }
                ],
            }
            spec_path = root / "formula.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            formula_audit = load_json(Path(result["formula_audit"]))

        self.assertEqual(formula_audit["status"], "pass")
        self.assertEqual(formula_audit["formula_count"], 1)
        self.assertEqual(compiled["shapes"][0]["text"], "xt")
        self.assertEqual(compiled["shapes"][0]["formula"]["runs"][1]["script"], "sub")
        self.assertTrue(formula_audit["formulas"][0]["editable"])
        self.assertEqual(formula_audit["formulas"][0]["render_strategy"], "single_shape_rich_text")

    def test_formula_schema_rejects_split_or_mismatched_runs_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/bad-formula.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 50},
                "hard_constraints": {"formula_mode": "native_rich_text"},
                "shapes": [
                    {
                        "id": "formula",
                        "kind": "rectangle",
                        "text": "xt",
                        "formula": {
                            "mode": "native_rich_text",
                            "text": "x_t",
                            "runs": [{"text": "x", "script": "normal"}, {"text": "t", "script": "sub"}],
                        },
                        "x": 2,
                        "y": 1,
                        "width": 1,
                        "height": 0.5,
                    }
                ],
            }
            spec_path = root / "bad-formula.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["formula_audit"]))
            asset_audit = load_json(Path(result["asset_audit"]))

        self.assertEqual(audit["status"], "fail")
        self.assertIn("formula-run-text-mismatch", {issue["code"] for issue in audit["issues"]})
        self.assertEqual(asset_audit["status"], "fail")

    def test_hard_constraints_reject_cjk_font_shrink_and_non_native_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/hard.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 50},
                "hard_constraints": {
                    "cjk_font_family": "SimSun",
                    "cjk_font_size_pt": 9,
                    "allow_font_shrink": False,
                    "require_native_shapes": True,
                },
                "shapes": [
                    {
                        "id": "cjk",
                        "kind": "rectangle",
                        "text": "模块",
                        "x": 1,
                        "y": 1,
                        "width": 1,
                        "height": 0.5,
                        "font_family": "Arial",
                        "asian_font_family": "Arial",
                        "font_size": 7,
                    },
                    {
                        "id": "asset-shaped",
                        "kind": "asset",
                        "text": "semantic raster",
                        "x": 3,
                        "y": 1,
                        "width": 1,
                        "height": 0.5,
                    },
                ],
            }
            spec_path = root / "hard.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))

        self.assertEqual(audit["status"], "fail")
        issue_codes = {issue["code"] for issue in audit["issues"]}
        self.assertIn("hard-constraint-cjk-font", issue_codes)
        self.assertIn("hard-constraint-cjk-font-size", issue_codes)
        self.assertIn("hard-constraint-native-shape", issue_codes)

    def test_rotation_metadata_keeps_geometry_and_text_transform_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/rotated.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 50},
                "shapes": [
                    {
                        "id": "rotated",
                        "kind": "rectangle",
                        "text": "水平文字",
                        "x": 2,
                        "y": 1,
                        "width": 1,
                        "height": 0.5,
                        "angle": 90,
                        "flip_x": True,
                        "flip_y": False,
                        "keep_text_upright": True,
                    }
                ],
            }
            spec_path = root / "rotated.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))

        transform = compiled["shapes"][0]["transform"]
        self.assertEqual(transform["angle"], 90)
        self.assertTrue(transform["flip_x"])
        self.assertFalse(transform["flip_y"])
        self.assertTrue(transform["text_upright"])
        self.assertEqual(transform["text_angle"], 0)
        self.assertEqual(transform["text_relative_angle"], 90)

    def test_rotated_shape_bounds_and_connector_ports_use_transformed_geometry(self):
        shape = {
            "id": "rotated",
            "x": 2.0,
            "y": 1.0,
            "width": 1.0,
            "height": 0.5,
            "angle": 90,
        }
        box = publication._shape_box(shape)
        self.assertAlmostEqual(box[0], 1.75, places=6)
        self.assertAlmostEqual(box[1], 0.50, places=6)
        self.assertAlmostEqual(box[2], 2.25, places=6)
        self.assertAlmostEqual(box[3], 1.50, places=6)
        # Side names are local shape ports, matching Visio GlueToPos. After a
        # positive quarter turn, the local left/right ports become page
        # bottom/top respectively.
        self.assertAlmostEqual(publication._connector_endpoint(shape, None, "left")[0], 2.0, places=6)
        self.assertAlmostEqual(publication._connector_endpoint(shape, None, "left")[1], 0.5, places=6)
        self.assertAlmostEqual(publication._connector_endpoint(shape, None, "right")[0], 2.0, places=6)
        self.assertAlmostEqual(publication._connector_endpoint(shape, None, "right")[1], 1.5, places=6)

        flipped = dict(shape, flip_x=True)
        self.assertAlmostEqual(publication._connector_endpoint(flipped, None, "left")[1], 1.5, places=6)

    def test_formula_display_text_rejects_visible_tex_syntax_markers(self):
        """A lowered suffix is not a subscript if the literal `_` is still visible."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/formula.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 50},
                "hard_constraints": {"formula_mode": "native_rich_text"},
                "shapes": [{
                    "id": "bad_formula",
                    "kind": "rectangle",
                    "text": "x_t",
                    "x": 1,
                    "y": 1,
                    "width": 1,
                    "height": 0.5,
                    "formula": {
                        "mode": "native_rich_text",
                        "source": "x_t",
                        "display_text": "x_t",
                        "runs": [
                            {"text": "x", "script": "normal"},
                            {"text": "_", "script": "normal"},
                            {"text": "t", "script": "sub"},
                        ],
                    },
                }],
            }
            spec_path = root / "formula.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["formula_audit"]))

        self.assertEqual(audit["status"], "fail")
        self.assertIn("formula-display-syntax-marker", {issue["code"] for issue in audit["issues"]})

    def test_formula_render_audit_reads_visual_text_across_svg_tspans(self):
        """A Visio subscript normally exports one run per tspan, not one text node."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compiled = {
                "output": str(root / "formula.vsdx"),
                "shapes": [{"id": "formula", "formula": {"mode": "native_rich_text"}}],
                "_formula_audit": str(root / "formula-audit.json"),
            }
            (root / "formula-audit.json").write_text(json.dumps({
                "formula_count": 1,
                "formulas": [{"shape_id": "formula", "mode": "native_rich_text", "source": "x_t", "display_text": "xt"}],
            }), encoding="utf-8")
            svg = root / "formula.svg"
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg"><text><tspan>x</tspan><tspan baseline-shift="sub">t</tspan></text></svg>',
                encoding="utf-8",
            )
            quality = {"formula_render": {"status": "pass", "formulas": [{"shape_id": "formula", "status": "pass", "applied": True}]}}

            issues = publication.formula_render_issues(compiled, quality, [str(svg)])

        self.assertFalse(issues, issues)

    def test_formula_render_audit_reads_tspan_tail_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "formula-audit.json").write_text(json.dumps({
                "formula_count": 1,
                "formulas": [{"shape_id": "formula", "mode": "native_rich_text", "source": "x_t", "display_text": "xt+1"}],
            }), encoding="utf-8")
            svg = root / "formula.svg"
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg"><text>x<tspan baseline-shift="sub">t</tspan>+1</text></svg>',
                encoding="utf-8",
            )
            compiled = {"_formula_audit": str(root / "formula-audit.json")}
            quality = {"formula_render": {"status": "pass", "formulas": [{"shape_id": "formula", "status": "pass", "applied": True}]}}

            issues = publication.formula_render_issues(compiled, quality, [str(svg)])

        self.assertFalse(issues, issues)

    def test_reference_render_audit_writes_overlay_difference_and_requires_review_above_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            exported = root / "export.png"
            Image.new("RGB", (24, 12), "white").save(reference)
            Image.new("RGB", (24, 12), "black").save(exported)
            compiled = {
                "output": str(root / "diagram.vsdx"),
                "_reference_image_path": str(reference),
            }

            audit = publication.reference_render_audit(compiled, [str(exported)])

            self.assertIsNotNone(audit)
            self.assertEqual(audit["status"], "required_review")
            self.assertGreater(audit["normalized_mean_absolute_error"], audit["threshold"])
            self.assertTrue(Path(audit["overlay_path"]).exists())
            self.assertTrue(Path(audit["difference_path"]).exists())

    def test_reference_render_audit_uses_strict_publication_ceiling_and_allows_stricter_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            exported = root / "export.png"
            Image.new("RGB", (20, 20), "white").save(reference)
            Image.new("RGB", (20, 20), "white").save(exported)
            compiled = {
                "output": str(root / "figure.vsdx"),
                "_reference_image_path": str(reference),
                "quality": {"reference_similarity_max_mae": 0.12},
            }

            audit = publication.reference_render_audit(compiled, [str(exported)])

            self.assertEqual(audit["status"], "pass")
            self.assertEqual(audit["threshold"], 0.12)

            compiled["quality"]["reference_similarity_max_mae"] = 0.90
            capped = publication.reference_render_audit(compiled, [str(exported)])
            self.assertEqual(capped["threshold"], 0.20)
            self.assertEqual(audit["ocr"]["status"], "not_run")

    def test_publication_cannot_pass_when_reference_pixels_still_require_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts = [root / "diagram.vsdx", root / "diagram.svg", root / "diagram.pdf", root / "diagram.png"]
            artifacts[0].write_bytes(b"vsdx fixture")
            artifacts[1].write_text("<svg/>", encoding="utf-8")
            artifacts[2].write_bytes(b"%PDF fixture")
            Image.new("RGB", (20, 12), "white").save(artifacts[3])
            review_path = root / "diagram-visual-review.json"
            write_review(review_path, artifacts)
            compiled = {
                "_mode": "reference-rebuild",
                "_quality_policy": {"profile": "publication"},
                "output": str(root / "diagram.vsdx"),
                "_visual_review_path": str(review_path),
                "publication": {"width_mm": 100, "height_mm": 50},
                "page": {"width": 3.937, "height": 1.968},
                "shapes": [],
                "connectors": [],
            }
            quality = {"issues": [], "checks": [], "reference_render": {"status": "required_review"}}
            final = finalize_quality(quality, compiled, None, [str(path) for path in artifacts[1:]])

        self.assertEqual(final["status"], "reference_render_review_required")

    def test_simsun_hard_constraint_preserves_exact_12pt_without_shrink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/simsun.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 120, "height_mm": 60, "font_size_pt": 12},
                "quality": {"enabled": True, "profile": "publication"},
                "hard_constraints": {
                    "cjk_font_family": "SimSun",
                    "cjk_font_size_pt": 12,
                    "allow_font_shrink": False,
                    "require_native_shapes": True,
                },
                "shapes": [{
                    "id": "cjk_label", "kind": "rectangle", "text": "生成器参数",
                    "x": 2.0, "y": 1.0, "width": 2.1, "height": 0.75,
                    "font_family": "SimSun", "asian_font_family": "SimSun", "font_size": 12,
                }],
            }
            spec_path = root / "simsun.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            compiled = load_json(Path(result["compiled_spec"]))

        self.assertEqual(audit["status"], "pass")
        self.assertEqual(compiled["hard_constraints"]["cjk_font_family"], "SimSun")
        self.assertEqual(compiled["hard_constraints"]["cjk_font_size_pt"], 12.0)
        self.assertFalse(compiled["hard_constraints"]["allow_font_shrink"])

    def test_mathtype_hard_constraint_is_accepted_by_the_compiler_not_silently_downgraded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/mathtype.vsdx",
                "overwrite": True,
                "hard_constraints": {"formula_mode": "mathtype"},
                "shapes": [{
                    "id": "formula", "kind": "rectangle", "text": "xt", "x": 1.5, "y": 1.0, "width": 1.0, "height": 0.5,
                    "formula": {"mode": "mathtype", "source": "x_t", "display_text": "xt", "mathml": "<math><msub><mi>x</mi><mi>t</mi></msub></math>"},
                }],
            }
            spec_path = root / "mathtype.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))

        self.assertEqual(compiled["hard_constraints"]["formula_mode"], "mathtype")
        self.assertEqual(compiled["shapes"][0]["formula"]["mode"], "mathtype")

    def test_simsun_and_songti_are_the_same_rendered_font_family(self):
        script = ROOT / "scripts" / "visio.ps1"
        command = (
            f". '{script}'; "
            "$songti=[string]([char]0x5B8B)+[char]0x4F53; "
            "[pscustomobject]@{same=((Get-FontCanonicalName 'SimSun') -eq (Get-FontCanonicalName $songti)); "
            "canonical=(Get-FontCanonicalName $songti)} | ConvertTo-Json -Compress"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
            cwd=ROOT.parent,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout.strip())
        self.assertTrue(payload["same"])
        self.assertEqual(payload["canonical"], "simsun")

    def test_quality_report_exposes_closed_quality_dimensions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/dimensions.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 50},
                "quality": {"enabled": True, "profile": "publication"},
                "shapes": [{"id": "node", "kind": "rectangle", "text": "Node", "x": 2, "y": 1, "width": 1, "height": 0.5}],
            }
            spec_path = root / "dimensions.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            audit = load_json(Path(result["asset_audit"]))
            final = finalize_quality({"issues": [], "checks": []}, compiled, audit, [])

        dimensions = final["quality_dimensions"]
        self.assertEqual(
            set(dimensions),
            {"file_export", "layout", "connection_topology", "formula", "formula_technical", "formula_semantic", "reference_structure", "reference_similarity", "human_visual_review"},
        )
        self.assertEqual(dimensions["connection_topology"]["status"], "not_applicable")
        self.assertEqual(dimensions["reference_structure"]["status"], "not_applicable")
        self.assertEqual(dimensions["reference_similarity"]["status"], "not_applicable")
        self.assertIn(dimensions["human_visual_review"]["status"], {"required", "invalid"})

    def test_require_glued_connectors_fails_without_rendered_glue_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/glue.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 120, "height_mm": 50},
                "hard_constraints": {"require_glued_connectors": True},
                "shapes": [
                    {"id": "a", "kind": "rectangle", "text": "A", "x": 1, "y": 1, "width": 0.8, "height": 0.5},
                    {"id": "b", "kind": "rectangle", "text": "B", "x": 3, "y": 1, "width": 0.8, "height": 0.5},
                ],
                "connectors": [{"id": "a_b", "from": "a", "to": "b", "from_side": "right", "to_side": "left"}],
            }
            spec_path = root / "glue.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            audit = load_json(Path(result["asset_audit"]))
            final = finalize_quality({"issues": [], "checks": []}, compiled, audit, [])

        self.assertEqual(final["status"], "fail")
        self.assertEqual(final["quality_dimensions"]["connection_topology"]["status"], "fail")
        self.assertIn("hard-constraint-glued-connectors", {issue["code"] for issue in final["issues"]})

    def test_compile_hybrid_assets_with_portable_paths_and_floors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            Image.new("RGB", (1200, 600), "#3465A4").save(assets / "result.png", dpi=(300, 300))
            (assets / "icon.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#335"/></svg>',
                encoding="utf-8",
            )
            spec = {
                "version": 2,
                "mode": "hybrid",
                "theme": "academic-architecture-light",
                "output": "out/figure.vsdx",
                "overwrite": True,
                "publication": {
                    "width_mm": 180,
                    "height_mm": 90,
                    "target_width_mm": 180,
                    "font_size_pt": 9,
                    "min_font_size_pt": 3.4,
                    "min_line_width_pt": 0.1,
                    "export_dpi": 240,
                },
                "quality": {"enabled": True, "profile": "publication", "visual_review": {"confirmed": True}},
                "assets": {
                    "result": {
                        "type": "raster",
                        "path": "assets/result.png",
                        "role": "measured_result",
                        "provenance": {"source": "experiment", "license": "project-owned"},
                    },
                    "icon": {
                        "type": "vector",
                        "path": "assets/icon.svg",
                        "role": "schematic",
                        "provenance": {"source": "drawn", "license": "project-owned"},
                    },
                },
                "asset_instances": [
                    {"id": "result_i", "asset": "result", "x": 2.0, "y": 1.5, "width": 2.0, "height": 1.0},
                    {"id": "icon_i", "asset": "icon", "x": 4.0, "y": 1.5, "width": 0.4, "height": 0.4},
                ],
                "shapes": [
                    {"id": "a", "kind": "rectangle", "text": "A", "x": 1, "y": 1, "width": 1, "height": 0.5, "font_size": 9},
                    {"id": "b", "kind": "rectangle", "text": "B", "x": 4, "y": 1, "width": 1, "height": 0.5, "font_size": 9},
                ],
                "connectors": [{"id": "a_b", "from": "a", "to": "b", "from_side": "right", "to_side": "left"}],
                "exports": ["out/figure.svg", "out/figure.pdf", "out/figure.png"],
            }
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            audit = load_json(Path(result["asset_audit"]))

        self.assertEqual(result["mode"], "hybrid")
        self.assertEqual(compiled["version"], 1)
        self.assertEqual(compiled["publication"]["min_font_size_pt"], 8.0)
        self.assertEqual(compiled["publication"]["min_line_width_pt"], 0.5)
        self.assertEqual(compiled["publication"]["export_dpi"], 600)
        self.assertEqual(audit["status"], "pass")
        self.assertEqual(audit["assets"]["result"]["path"], "assets/result.png")
        self.assertEqual(audit["editability_summary"]["replaceable_raster"], 1)
        self.assertEqual(audit["editability_summary"]["vector_asset"], 1)

    def test_bad_asset_and_small_text_fail_publication_quality(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            Image.new("RGB", (80, 60), "#222222").save(assets / "low.png", dpi=(72, 72))
            spec = {
                "version": 2,
                "mode": "hybrid",
                "output": "out/bad.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 180, "height_mm": 90, "font_size_pt": 3.4, "min_font_size_pt": 3.4},
                "quality": {"enabled": True, "profile": "publication"},
                "assets": {
                    "low": {
                        "type": "raster",
                        "path": "assets/low.png",
                        "role": "measured_result",
                        "lock_aspect": False,
                        "provenance": {"source": "generated", "license": "none"},
                    }
                },
                "asset_instances": [{"id": "low_i", "asset": "low", "x": 1, "y": 1, "width": 2, "height": 1}],
                "shapes": [{"id": "tiny", "kind": "rectangle", "text": "tiny", "x": 1, "y": 1, "width": 1, "height": 0.5, "font_size": 3.4}],
                "exports": ["out/bad.png"],
            }
            spec_path = root / "bad.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            audit = load_json(Path(result["asset_audit"]))
            quality = {
                "status": "warning",
                "issues": [{"code": "minimum-font-size", "severity": "warning", "shape_id": "tiny"}],
                "checks": [],
            }
            final = finalize_quality(quality, compiled, audit, [])

        self.assertEqual(audit["status"], "fail")
        self.assertEqual(final["status"], "fail")
        self.assertGreaterEqual(final["critical_issue_count"], 3)
        issue_codes = {issue["code"] for issue in final["issues"]}
        self.assertIn("asset-lock-aspect", issue_codes)
        self.assertIn("asset-aspect-distortion", issue_codes)

    def test_visual_review_required_until_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            png = root / "figure.png"
            svg = root / "figure.svg"
            pdf = root / "figure.pdf"
            vsdx = root / "figure.vsdx"
            Image.new("RGB", (20, 12), "#ffffff").save(png)
            svg.write_text("<svg/>", encoding="utf-8")
            pdf.write_bytes(b"%PDF-fixture")
            vsdx.write_bytes(b"VSDX-fixture")
            compiled = {
                "_mode": "hybrid",
                "_quality_policy": {"profile": "publication"},
                "_visual_review_path": str(root / "figure-visual-review.json"),
                "quality": {"enabled": True, "profile": "publication", "visual_review": {"confirmed": True}},
                "publication": {"width_mm": 180, "height_mm": 90},
                "page": {"width": 7.0866, "height": 3.5433},
                "output": str(vsdx),
            }
            final = finalize_quality({"issues": [], "checks": []}, compiled, None, [str(svg), str(pdf), str(png)])
            self.assertEqual(final["status"], "visual_review_required")
            self.assertFalse(final["visual_review"]["confirmed"])
            self.assertTrue(Path(final["visual_review"]["path"]).exists())
            final = finalize_quality({"issues": [], "checks": []}, compiled, None, [str(svg), str(pdf), str(png)])
            self.assertEqual(final["quality_dimensions"]["human_visual_review"]["status"], "required")

            write_review(Path(compiled["_visual_review_path"]), [vsdx, svg, pdf, png], confirmed=True)
            final = finalize_quality({"issues": [], "checks": []}, compiled, None, [str(svg), str(pdf), str(png)])
            self.assertEqual(final["status"], "publication_pass")

            png.write_bytes(png.read_bytes() + b"x")
            final = finalize_quality({"issues": [], "checks": []}, compiled, None, [str(svg), str(pdf), str(png)])
            self.assertEqual(final["status"], "visual_review_required")
            self.assertFalse(final["visual_review"]["valid"])

    def test_visual_review_rejects_out_of_range_scores_and_stale_or_incomplete_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifacts = {
                "vsdx": root / "figure.vsdx",
                "svg": root / "figure.svg",
                "pdf": root / "figure.pdf",
                "png": root / "figure.png",
            }
            artifacts["vsdx"].write_bytes(b"VSDX-fixture")
            artifacts["svg"].write_text("<svg/>", encoding="utf-8")
            artifacts["pdf"].write_bytes(b"%PDF-fixture")
            Image.new("RGB", (20, 12), "#ffffff").save(artifacts["png"])
            compiled = {
                "_mode": "hybrid",
                "_quality_policy": {"profile": "publication"},
                "_visual_review_path": str(root / "figure-visual-review.json"),
                "publication": {"width_mm": 180, "height_mm": 90},
                "page": {"width": 7.0866, "height": 3.5433},
                "output": str(artifacts["vsdx"]),
            }
            export_paths = [str(artifacts["svg"]), str(artifacts["pdf"]), str(artifacts["png"])]

            def assert_invalid(mutator):
                review_path = Path(compiled["_visual_review_path"])
                write_review(review_path, list(artifacts.values()), confirmed=True)
                payload = json.loads(review_path.read_text(encoding="utf-8"))
                mutator(payload)
                review_path.write_text(json.dumps(payload), encoding="utf-8")
                final = finalize_quality({"issues": [], "checks": []}, compiled, None, export_paths)
                self.assertEqual(final["status"], "visual_review_required")
                self.assertFalse(final["visual_review"]["valid"])

            assert_invalid(lambda payload: payload["scores"].__setitem__("connector_clarity", 6))
            assert_invalid(lambda payload: payload["scores"].__setitem__("connector_clarity", 100))
            assert_invalid(lambda payload: payload["scores"].__setitem__("connector_clarity", -1))
            assert_invalid(lambda payload: payload["scores"].__setitem__("connector_clarity", "5"))
            assert_invalid(lambda payload: payload["scores"].pop("connector_clarity"))
            assert_invalid(lambda payload: payload["artifacts"].pop(0))
            assert_invalid(lambda payload: payload["artifacts"][-1].__setitem__("pixel_width", None))
            assert_invalid(lambda payload: payload["artifacts"].append(dict(payload["artifacts"][-1])))
            assert_invalid(lambda payload: payload["artifacts"][0].__setitem__("sha256", "0" * 64))
            assert_invalid(lambda payload: payload["artifacts"][1].__setitem__("path", "renamed.svg"))
            assert_invalid(lambda payload: payload.__setitem__("reviewed_at", "not-a-timestamp"))

    def test_spec_visual_review_confirmation_is_ignored_at_compile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "theme": "research-hybrid-systems",
                "output": "out/self-approved.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 180, "height_mm": 80, "target_width_mm": 180},
                "quality": {"enabled": True, "profile": "publication", "visual_review": {"confirmed": True}},
                "shapes": [{"id": "node", "kind": "rectangle", "text": "Native node", "x": 1, "y": 1, "width": 1.2, "height": 0.5}],
                "exports": ["out/self-approved.pdf", "out/self-approved.png"],
            }
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            audit = load_json(Path(result["asset_audit"]))
            vsdx = Path(compiled["output"])
            pdf = root / "out" / "self-approved.pdf"
            png = root / "out" / "self-approved.png"
            vsdx.parent.mkdir(parents=True, exist_ok=True)
            vsdx.write_bytes(b"VSDX")
            pdf.write_bytes(b"%PDF")
            Image.new("RGB", (20, 12), "#ffffff").save(png)
            final = finalize_quality({"issues": [], "checks": []}, compiled, audit, [str(pdf), str(png)])

        self.assertNotIn("visual_review", compiled["quality"])
        self.assertTrue(compiled["_ignored_spec_visual_review"])
        self.assertIn("visual-review-in-spec-ignored", {issue["code"] for issue in audit["issues"]})
        self.assertEqual(final["status"], "visual_review_required")

    def test_reference_rebuild_without_structure_evidence_fails_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (120, 90), "#eeeeee").save(root / "reference.png")
            spec = {
                "version": 2,
                "mode": "reference-rebuild",
                "theme": "research-hybrid-systems",
                "output": "out/reference.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 180, "height_mm": 80},
                "quality": {"enabled": True, "profile": "publication"},
                "reference_image": "reference.png",
                "shapes": [{"id": "node", "kind": "rectangle", "text": "Node", "x": 1, "y": 1, "width": 1, "height": 0.5}],
                "exports": ["out/reference.png"],
            }
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            audit = load_json(Path(result["asset_audit"]))
            final = finalize_quality({"issues": [], "checks": []}, compiled, audit, [])

        self.assertEqual(audit["status"], "fail")
        self.assertIn("reference-structure-missing", {issue["code"] for issue in audit["issues"]})
        self.assertEqual(final["status"], "fail")

    def test_strict_reference_rebuild_requires_decodable_images_and_identity_mappings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (120, 90), "#eeeeee").save(root / "reference.png")
            (root / "reference-structure.json").write_text(json.dumps(reference_structure()), encoding="utf-8")
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(reference_rebuild_spec()), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            reference_audit = load_json(root / "out" / "reference-reference-audit.json")

            self.assertEqual(audit["status"], "pass")
            self.assertEqual(reference_audit["status"], "pass")
            self.assertEqual(reference_audit["metrics"]["panel_coverage"]["actual"], 1.0)
            self.assertEqual(reference_audit["metrics"]["node_coverage"]["actual"], 1.0)
            self.assertEqual(reference_audit["metrics"]["major_connector_coverage"]["actual"], 1.0)

            corrupt = root / "corrupt.png"
            corrupt.write_bytes(b"not an image")
            bad_spec = reference_rebuild_spec("corrupt.png")
            spec_path.write_text(json.dumps(bad_spec), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            self.assertEqual(audit["status"], "fail")
            self.assertIn("reference-image-read-error", {issue["code"] for issue in audit["issues"]})

            with patch("visio_core.common.REFERENCE_IMAGE_MAX_PIXELS", 100):
                Image.new("RGB", (20, 20), "#eeeeee").save(root / "too-large.png")
                spec_path.write_text(json.dumps(reference_rebuild_spec("too-large.png")), encoding="utf-8")
                result = compile_spec(spec_path)
                audit = load_json(Path(result["asset_audit"]))
                self.assertEqual(audit["status"], "fail")
                self.assertIn("reference-image-read-error", {issue["code"] for issue in audit["issues"]})

    def test_reference_v3_evidence_requires_independent_provenance_hashes_dimensions_and_bboxes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            structure_path = root / "reference-structure.json"

            good_structure = reference_structure_v3(reference)
            structure_path.write_text(json.dumps(good_structure), encoding="utf-8")
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(reference_rebuild_spec()), encoding="utf-8")
            result = compile_spec(spec_path)
            reference_audit = load_json(root / "out" / "reference-reference-audit.json")
            self.assertEqual(load_json(Path(result["asset_audit"]))["status"], "pass")
            self.assertEqual(reference_audit["status"], "pass")
            self.assertEqual(reference_audit["evidence"]["schema_version"], 3)
            self.assertTrue(reference_audit["evidence"]["analysis_provenance"]["independent_from_target_spec"])
            self.assertEqual(reference_audit["reference_image"]["sha256"], sha256_file(reference))

            variants = {}
            missing_provenance = json.loads(json.dumps(good_structure))
            missing_provenance["analysis_provenance"]["independent_from_target_spec"] = False
            variants["reference-evidence-provenance"] = missing_provenance

            hash_mismatch = json.loads(json.dumps(good_structure))
            hash_mismatch["reference_image"]["sha256"] = "0" * 64
            variants["reference-evidence-image-hash"] = hash_mismatch

            dimension_mismatch = json.loads(json.dumps(good_structure))
            dimension_mismatch["reference_image"]["width_px"] = 999
            variants["reference-evidence-image-dimensions"] = dimension_mismatch

            invalid_bbox = json.loads(json.dumps(good_structure))
            invalid_bbox["nodes"][0]["bbox"] = [-0.1, 0.4, 0.18, 0.16]
            variants["reference-bbox-invalid"] = invalid_bbox

            duplicate_id = json.loads(json.dumps(good_structure))
            duplicate_id["nodes"][1]["id"] = "ref_input"
            variants["reference-id-duplicate"] = duplicate_id

            for expected_code, structure in variants.items():
                with self.subTest(expected_code=expected_code):
                    structure_path.write_text(json.dumps(structure), encoding="utf-8")
                    result = compile_spec(spec_path)
                    audit = load_json(Path(result["asset_audit"]))
                    codes = {issue["code"] for issue in audit["issues"]}
                    self.assertEqual(audit["status"], "fail")
                    self.assertIn(expected_code, codes)

    def test_reference_v3_semantic_types_and_exact_counts_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            structure = reference_structure_v3(reference)
            semantic_types = {
                "ref_input": "cross_attention",
                "ref_model": "cross_attention",
                "ref_output": "legend_item",
            }
            for node in structure["nodes"]:
                node["semantic_type"] = semantic_types[node["id"]]
            structure["required_semantic_counts"] = {
                "cross_attention": 2,
                "legend_item": 1,
            }
            (root / "reference-structure.json").write_text(json.dumps(structure), encoding="utf-8")

            spec = reference_rebuild_spec()
            for shape in spec["shapes"]:
                shape["semantic_type"] = semantic_types[shape["reference_id"]]
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            reference_audit = load_json(root / "out" / "reference-reference-audit.json")
            self.assertEqual(audit["status"], "pass")
            self.assertEqual(reference_audit["status"], "pass")
            self.assertTrue(all(record["matched"] for record in reference_audit["metrics"]["semantic_types"]))
            self.assertEqual(
                reference_audit["metrics"]["semantic_counts"]["cross_attention"],
                {"expected": 2, "actual": 2, "matched": True},
            )

            mismatched = json.loads(json.dumps(spec))
            mismatched["shapes"][1]["semantic_type"] = "generic_block"
            spec_path.write_text(json.dumps(mismatched), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            codes = {issue["code"] for issue in audit["issues"]}
            self.assertEqual(audit["status"], "fail")
            self.assertIn("reference-semantic-type-mismatch", codes)
            self.assertIn("reference-semantic-count-mismatch", codes)

            extra = json.loads(json.dumps(spec))
            extra["shapes"].append(
                {
                    "id": "extra_attention",
                    "kind": "rectangle",
                    "text": "extra",
                    "semantic_type": "cross_attention",
                    "x": 0.5,
                    "y": 0.5,
                    "width": 0.2,
                    "height": 0.2,
                }
            )
            spec_path.write_text(json.dumps(extra), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            self.assertEqual(audit["status"], "fail")
            self.assertIn("reference-semantic-count-mismatch", {issue["code"] for issue in audit["issues"]})

    def test_reference_viewport_maps_margin_safe_page_geometry_back_to_evidence_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            (root / "reference-structure.json").write_text(json.dumps(reference_structure_v3(reference)), encoding="utf-8")
            spec = reference_rebuild_spec()
            spec["reference_viewport"] = {"x": 0.5, "y": 0.4, "width": 5.5, "height": 2.0}
            spec["components"][0].update({"x": 3.25, "y": 1.4, "width": 4.62, "height": 1.28})
            spec["shapes"][0].update({"x": 1.875, "y": 1.44, "width": 0.99, "height": 0.32})
            spec["shapes"][1].update({"x": 3.305, "y": 1.44, "width": 0.99, "height": 0.32})
            spec["shapes"][2].update({"x": 4.735, "y": 1.44, "width": 0.99, "height": 0.32})
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")

            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            reference_audit = load_json(root / "out" / "reference-reference-audit.json")

        self.assertEqual(audit["status"], "pass")
        self.assertEqual(reference_audit["status"], "pass")
        self.assertEqual(reference_audit["metrics"]["reference_viewport"]["x"], 0.5)
        self.assertEqual(reference_audit["metrics"]["panel_bbox_similarity"]["actual"], 1.0)
        self.assertEqual(reference_audit["metrics"]["mean_normalized_position_deviation"]["actual"], 0.0)

    def test_reference_thresholds_cannot_be_weakened_below_publication_floors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            structure = reference_structure_v3(
                reference,
                overrides={
                    "thresholds": {
                        "panel_coverage": 0,
                        "node_coverage": 0,
                        "major_connector_coverage": 0,
                        "reading_order_agreement": 0,
                        "mean_normalized_position_deviation": 1,
                    }
                },
            )
            (root / "reference-structure.json").write_text(json.dumps(structure), encoding="utf-8")
            spec = reference_rebuild_spec()
            spec["shapes"] = spec["shapes"][:-1]
            spec["connectors"][-1] = {"id": "fake", "reference_id": "ref_model_output", "from": "model", "to": "model"}
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            reference_audit = load_json(root / "out" / "reference-reference-audit.json")
            codes = {issue["code"] for issue in audit["issues"]}

        self.assertEqual(audit["status"], "fail")
        self.assertEqual(reference_audit["metrics"]["thresholds"]["node_coverage"], 0.95)
        self.assertEqual(reference_audit["metrics"]["thresholds"]["mean_normalized_position_deviation"], 0.08)
        self.assertIn("publication-floor-applied", codes)
        self.assertIn("reference-node-coverage", codes)

    def test_reference_threshold_types_are_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            structure = reference_structure_v3(reference, overrides={"thresholds": {"node_coverage": "loose"}})
            (root / "reference-structure.json").write_text(json.dumps(structure), encoding="utf-8")
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(reference_rebuild_spec()), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))

        self.assertEqual(audit["status"], "fail")
        self.assertIn("reference-threshold-invalid", {issue["code"] for issue in audit["issues"]})

    def test_reference_connector_identity_endpoint_direction_and_duplicates_are_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            structure_path = root / "reference-structure.json"
            structure_path.write_text(json.dumps(reference_structure_v3(reference)), encoding="utf-8")
            variants = {}

            duplicate = reference_rebuild_spec()
            duplicate["connectors"].append(dict(duplicate["connectors"][0], id="input_model_duplicate"))
            variants["reference-connector-duplicate-mapping"] = duplicate

            id_wrong_endpoints = reference_rebuild_spec()
            id_wrong_endpoints["connectors"][0]["from"] = "model"
            id_wrong_endpoints["connectors"][0]["to"] = "output"
            variants["reference-connector-endpoint-mismatch"] = id_wrong_endpoints

            endpoints_wrong_id = reference_rebuild_spec()
            endpoints_wrong_id["connectors"][0]["reference_id"] = "ref_model_output"
            variants["reference-connector-identity-mismatch"] = endpoints_wrong_id

            reversed_directed = reference_rebuild_spec()
            reversed_directed["connectors"][0]["from"] = "model"
            reversed_directed["connectors"][0]["to"] = "input"
            variants["reference-connector-direction"] = reversed_directed

            for expected_code, spec in variants.items():
                with self.subTest(expected_code=expected_code):
                    spec_path = root / f"{expected_code}.json"
                    spec_path.write_text(json.dumps(spec), encoding="utf-8")
                    result = compile_spec(spec_path)
                    audit = load_json(Path(result["asset_audit"]))
                    codes = {issue["code"] for issue in audit["issues"]}
                    self.assertEqual(audit["status"], "fail")
                    self.assertIn(expected_code, codes)

            bidirectional = reference_structure_v3(reference)
            bidirectional["major_connectors"][0]["directed"] = False
            structure_path.write_text(json.dumps(bidirectional), encoding="utf-8")
            reversed_allowed = reference_rebuild_spec()
            reversed_allowed["connectors"][0]["from"] = "model"
            reversed_allowed["connectors"][0]["to"] = "input"
            spec_path = root / "bidirectional.json"
            spec_path.write_text(json.dumps(reversed_allowed), encoding="utf-8")
            result = compile_spec(spec_path)
            self.assertEqual(load_json(Path(result["asset_audit"]))["status"], "pass")

    def test_reference_panel_mapping_membership_and_geometry_are_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (120, 90), "#eeeeee").save(reference)
            (root / "reference-structure.json").write_text(json.dumps(reference_structure_v3(reference)), encoding="utf-8")
            variants = {}

            duplicate_group_mapping = reference_rebuild_spec()
            duplicate_group_mapping.pop("components")
            duplicate_group_mapping["groups"] = [
                {"id": "panel_a", "members": ["input", "model"], "reference_id": "ref_panel"},
                {"id": "panel_b", "members": ["output"], "reference_id": "ref_panel"},
            ]
            variants["reference-duplicate-mapping"] = duplicate_group_mapping

            missing_panel_member = reference_rebuild_spec()
            missing_panel_member.pop("components")
            missing_panel_member["groups"] = [{"id": "panel_a", "members": ["input", "model"], "reference_id": "ref_panel"}]
            variants["reference-node-panel-membership"] = missing_panel_member

            bad_panel_geometry = reference_rebuild_spec()
            bad_panel_geometry["components"][0].update({"x": 1.1, "y": 0.6, "width": 1.2, "height": 0.5})
            variants["reference-panel-geometry"] = bad_panel_geometry

            bad_node_geometry = reference_rebuild_spec()
            bad_node_geometry["shapes"][2]["x"] = 1.0
            variants["reference-node-geometry"] = bad_node_geometry

            for expected_code, spec in variants.items():
                with self.subTest(expected_code=expected_code):
                    spec_path = root / f"{expected_code}.json"
                    spec_path.write_text(json.dumps(spec), encoding="utf-8")
                    result = compile_spec(spec_path)
                    audit = load_json(Path(result["asset_audit"]))
                    codes = {issue["code"] for issue in audit["issues"]}
                    self.assertEqual(audit["status"], "fail")
                    self.assertIn(expected_code, codes)


    def test_reference_image_record_read_errors_and_missing_dimensions_are_critical(self):
        records = [
            {"path": "ref.png", "kind": "raster", "read_error": "cannot decode"},
            {"path": "ref.png", "kind": "raster", "width_px": None, "height_px": 10},
            {"path": "ref.png", "kind": "raster", "width_px": 10, "height_px": None},
            {"path": "ref.svg", "kind": "vector", "extension": ".svg"},
        ]
        for record in records:
            with self.subTest(record=record):
                issues = reference_image_decode_issues(record)
                self.assertTrue(any(issue["severity"] == "critical" for issue in issues))

    def test_reference_identity_mapping_blocks_label_count_and_connector_cheats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (120, 90), "#eeeeee").save(root / "reference.png")
            (root / "reference-structure.json").write_text(json.dumps(reference_structure()), encoding="utf-8")
            spec = reference_rebuild_spec()
            spec["shapes"] = [
                {"id": "cheat", "kind": "rectangle", "text": "Input Model Output Input Model Output", "x": 3.5, "y": 1.5, "width": 2.0, "height": 0.5}
            ]
            spec["connectors"] = [
                {"id": "unrelated1", "from": "cheat", "to": "cheat"},
                {"id": "unrelated2", "from": "cheat", "to": "cheat"},
            ]
            spec_path = root / "reference.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))
            codes = {issue["code"] for issue in audit["issues"]}
            self.assertEqual(audit["status"], "fail")
            self.assertIn("reference-node-coverage", codes)
            self.assertIn("reference-connector-coverage", codes)

    def test_reference_duplicate_unknown_reversed_and_panel_mismatch_block_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (120, 90), "#eeeeee").save(root / "reference.png")
            (root / "reference-structure.json").write_text(json.dumps(reference_structure()), encoding="utf-8")
            variants = {}
            duplicate = reference_rebuild_spec()
            duplicate["shapes"][1]["reference_id"] = "ref_input"
            variants["reference-duplicate-mapping"] = duplicate

            unknown = reference_rebuild_spec()
            unknown["shapes"][1]["reference_id"] = "ref_unknown"
            variants["reference-unknown-id"] = unknown

            reversed_order = reference_rebuild_spec()
            reversed_order["shapes"][0]["x"], reversed_order["shapes"][2]["x"] = reversed_order["shapes"][2]["x"], reversed_order["shapes"][0]["x"]
            variants["reference-reading-order"] = reversed_order

            panel_mismatch = reference_rebuild_spec()
            panel_mismatch["components"][0]["reference_id"] = "ref_missing_panel"
            variants["reference-panel-coverage"] = panel_mismatch

            for expected_code, spec in variants.items():
                with self.subTest(expected_code=expected_code):
                    spec_path = root / f"{expected_code}.json"
                    spec_path.write_text(json.dumps(spec), encoding="utf-8")
                    result = compile_spec(spec_path)
                    audit = load_json(Path(result["asset_audit"]))
                    codes = {issue["code"] for issue in audit["issues"]}
                    self.assertEqual(audit["status"], "fail")
                    self.assertIn(expected_code, codes)

    def test_connector_through_node_fails_unless_intentional(self):
        compiled = {
            "_mode": "native",
            "_quality_policy": {"profile": "publication"},
            "quality": {"enabled": True, "profile": "publication", "visual_review": {"confirmed": True}},
            "publication": {"width_mm": 180, "height_mm": 90},
            "page": {"width": 7.0866, "height": 3.5433},
            "shapes": [
                {"id": "a", "kind": "rectangle", "x": 0, "y": 0, "width": 0.5, "height": 0.5},
                {"id": "b", "kind": "rectangle", "x": 4, "y": 0, "width": 0.5, "height": 0.5},
                {"id": "middle", "kind": "rectangle", "x": 2, "y": 0, "width": 0.8, "height": 0.8},
            ],
            "connectors": [{"id": "bad", "from": "a", "to": "b", "from_side": "right", "to_side": "left"}],
        }
        final = finalize_quality({"issues": [], "checks": []}, compiled, None, [])
        self.assertEqual(final["status"], "fail")
        compiled["shapes"][2]["connector_obstacle"] = False
        final = finalize_quality({"issues": [], "checks": []}, compiled, None, [])
        self.assertEqual(final["status"], "visual_review_required")
        compiled["shapes"][2].pop("connector_obstacle")
        compiled["connectors"][0]["routing_exceptions"] = [
            {
                "type": "node_pass_through",
                "target_id": "middle",
                "reason": "The node represents a transparent routing gateway.",
                "region": {"x": 0.5, "y": -0.5, "width": 0.2, "height": 1.0},
            }
        ]
        final = finalize_quality({"issues": [], "checks": []}, compiled, None, [])
        self.assertEqual(final["status"], "fail")
        compiled["connectors"][0]["routing_exceptions"] = [
            {
                "type": "node_pass_through",
                "target_id": "middle",
                "reason": "The node represents a transparent routing gateway.",
                "region": {"x": 1.5, "y": -0.5, "width": 1.0, "height": 1.0},
            }
        ]
        final = finalize_quality({"issues": [], "checks": []}, compiled, None, [])
        self.assertEqual(final["status"], "visual_review_required")

    def test_legacy_blanket_overlap_cannot_hide_connector_through_node(self):
        compiled = {
            "_mode": "native",
            "_quality_policy": {"profile": "publication"},
            "quality": {"enabled": True, "profile": "publication"},
            "publication": {"width_mm": 180, "height_mm": 90},
            "page": {"width": 7.0866, "height": 3.5433},
            "shapes": [
                {"id": "source", "kind": "rectangle", "x": 0.5, "y": 1.5, "width": 0.5, "height": 0.5},
                {"id": "obstacle", "kind": "rectangle", "x": 3.5, "y": 1.5, "width": 0.8, "height": 0.8},
                {"id": "target", "kind": "rectangle", "x": 6.5, "y": 1.5, "width": 0.5, "height": 0.5},
            ],
            "connectors": [
                {
                    "id": "long_route",
                    "from": "source",
                    "to": "target",
                    "from_side": "right",
                    "to_side": "left",
                    "intentional_overlap": True,
                }
            ],
        }

        final = finalize_quality({"issues": [], "checks": []}, compiled, None, [])

        self.assertEqual(final["status"], "fail")
        self.assertIn("connector-through-node", {issue["code"] for issue in final["issues"]})

    def test_publication_compile_rejects_routing_exception_without_exact_target_and_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "invalid-exception.vsdx",
                "publication": {"width_mm": 120, "height_mm": 70},
                "quality": {"enabled": True, "profile": "publication"},
                "shapes": [
                    {"id": "source", "kind": "rectangle", "x": 1, "y": 1, "width": 0.6, "height": 0.4},
                    {"id": "target", "kind": "rectangle", "x": 3, "y": 1, "width": 0.6, "height": 0.4},
                ],
                "connectors": [
                    {
                        "id": "route",
                        "from": "source",
                        "to": "target",
                        "routing_exceptions": [{"type": "crossing"}],
                    }
                ],
            }
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")

            result = compile_spec(spec_path)
            audit = load_json(Path(result["asset_audit"]))

        self.assertEqual(audit["status"], "fail")
        self.assertIn("connector-exception-invalid", {issue["code"] for issue in audit["issues"]})

    def test_compile_records_resolved_orthogonal_polyline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "resolved.vsdx",
                "publication": {"width_mm": 127, "height_mm": 76.2},
                "quality": {"enabled": True, "profile": "publication"},
                "shapes": [
                    {"id": "source", "kind": "rectangle", "x": 1, "y": 1, "width": 0.6, "height": 0.4},
                    {"id": "target", "kind": "rectangle", "x": 3, "y": 2, "width": 0.6, "height": 0.4},
                ],
                "connectors": [
                    {
                        "id": "route",
                        "from": "source",
                        "to": "target",
                        "from_side": "right",
                        "to_side": "left",
                        "route": "orthogonal",
                        "waypoints": [{"x": 1.6, "y": 1}, {"x": 1.6, "y": 2}],
                    }
                ],
            }
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")

            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            resolved = load_json(Path(compiled["_resolved_routes"]))

        self.assertEqual(resolved["status"], "pass")
        self.assertEqual(resolved["routes"][0]["id"], "route")
        points = resolved["routes"][0]["points"]
        self.assertEqual(points[0], {"x": 1.3, "y": 1.0})
        self.assertEqual(points[-1], {"x": 2.7, "y": 2.0})
        for first, second in zip(points, points[1:]):
            self.assertTrue(first["x"] == second["x"] or first["y"] == second["y"])

    def test_publication_router_resolves_compact_obstacle_avoiding_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "routed.vsdx",
                "publication": {"width_mm": 127, "height_mm": 76.2},
                "quality": {"enabled": True, "profile": "publication"},
                "shapes": [
                    {"id": "source", "kind": "rectangle", "x": 0.8, "y": 1.5, "width": 0.6, "height": 0.4},
                    {"id": "obstacle", "kind": "rectangle", "x": 2.5, "y": 1.5, "width": 0.8, "height": 1.0},
                    {"id": "target", "kind": "rectangle", "x": 4.2, "y": 1.5, "width": 0.6, "height": 0.4},
                ],
                "connectors": [
                    {
                        "id": "route",
                        "from": "source",
                        "to": "target",
                        "from_side": "right",
                        "to_side": "left",
                        "route": "orthogonal",
                    }
                ],
            }
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")

            result = compile_spec(spec_path)
            resolved = load_json(Path(result["resolved_routes"]))

        route = resolved["routes"][0]
        self.assertEqual(resolved["status"], "pass")
        self.assertTrue(route["resolved"])
        self.assertEqual(route["source"], "obstacle_aware_router")
        self.assertGreaterEqual(len(route["points"]), 4)
        obstacle = (2.1, 1.0, 2.9, 2.0)
        for first, second in zip(route["points"], route["points"][1:]):
            self.assertTrue(first["x"] == second["x"] or first["y"] == second["y"])
            if first["x"] == second["x"]:
                self.assertFalse(
                    obstacle[0] < first["x"] < obstacle[2]
                    and max(min(first["y"], second["y"]), obstacle[1])
                    < min(max(first["y"], second["y"]), obstacle[3])
                )
            else:
                self.assertFalse(
                    obstacle[1] < first["y"] < obstacle[3]
                    and max(min(first["x"], second["x"]), obstacle[0])
                    < min(max(first["x"], second["x"]), obstacle[2])
                )

    def test_resolved_route_normalizes_duplicates_but_rejects_immediate_backtracking(self):
        compiled = {
            "page": {"width": 5.0, "height": 3.0},
            "shapes": [
                {"id": "source", "x": 0.5, "y": 1.0, "width": 0.4, "height": 0.4},
                {"id": "target", "x": 4.5, "y": 1.0, "width": 0.4, "height": 0.4},
            ],
            "connectors": [
                {
                    "id": "backtrack",
                    "from": "source",
                    "to": "target",
                    "from_side": "right",
                    "to_side": "left",
                    "route": "orthogonal",
                    "waypoints": [
                        {"x": 1.5, "y": 1.0},
                        {"x": 1.5, "y": 1.0},
                        {"x": 2.5, "y": 1.0},
                        {"x": 2.0, "y": 1.0},
                        {"x": 2.0, "y": 1.5},
                        {"x": 4.3, "y": 1.5},
                    ],
                }
            ],
        }

        audit = publication.resolve_connector_routes(compiled, publication=True)

        self.assertEqual(audit["status"], "fail")
        self.assertIn("connector-route-backtracking", {issue["code"] for issue in audit["issues"]})
        points = audit["routes"][0]["points"]
        self.assertTrue(all(first != second for first, second in zip(points, points[1:])))

    def test_resolved_route_rejects_self_intersection(self):
        compiled = {
            "page": {"width": 5.0, "height": 3.0},
            "shapes": [
                {"id": "source", "x": 0.5, "y": 1.0, "width": 0.4, "height": 0.4},
                {"id": "target", "x": 4.5, "y": 0.5, "width": 0.4, "height": 0.4},
            ],
            "connectors": [
                {
                    "id": "self_crossing",
                    "from": "source",
                    "to": "target",
                    "from_side": "right",
                    "to_side": "left",
                    "route": "orthogonal",
                    "waypoints": [
                        {"x": 2.0, "y": 1.0},
                        {"x": 2.0, "y": 2.0},
                        {"x": 1.0, "y": 2.0},
                        {"x": 1.0, "y": 0.5},
                    ],
                }
            ],
        }

        audit = publication.resolve_connector_routes(compiled, publication=True)

        self.assertEqual(audit["status"], "fail")
        self.assertIn("connector-route-self-intersection", {issue["code"] for issue in audit["issues"]})

    def test_pair_specific_crossing_exception_does_not_hide_third_connector(self):
        compiled = {
            "_quality_policy": {"profile": "publication"},
            "shapes": [
                {"id": "left", "x": 0.5, "y": 1.5, "width": 0.4, "height": 0.4},
                {"id": "right", "x": 4.5, "y": 1.5, "width": 0.4, "height": 0.4},
                {"id": "top", "x": 2.5, "y": 2.5, "width": 0.4, "height": 0.4},
                {"id": "bottom", "x": 2.5, "y": 0.5, "width": 0.4, "height": 0.4},
                {"id": "top2", "x": 3.5, "y": 2.5, "width": 0.4, "height": 0.4},
                {"id": "bottom2", "x": 3.5, "y": 0.5, "width": 0.4, "height": 0.4},
            ],
            "connectors": [
                {
                    "id": "horizontal",
                    "from": "left",
                    "to": "right",
                    "from_side": "right",
                    "to_side": "left",
                    "route": "straight",
                    "routing_exceptions": [
                        {
                            "type": "crossing",
                            "target_id": "vertical_allowed",
                            "reason": "Declared test crossing.",
                            "region": {"x": 0.8, "y": 1.4, "width": 0.2, "height": 0.2},
                        }
                    ],
                },
                {"id": "vertical_allowed", "from": "top", "to": "bottom", "from_side": "bottom", "to_side": "top", "route": "straight"},
                {"id": "vertical_third", "from": "top2", "to": "bottom2", "from_side": "bottom", "to_side": "top", "route": "straight"},
            ],
        }

        issues = publication.connector_geometry_issues(compiled)

        crossing_pairs = {
            tuple(issue["connector_ids"])
            for issue in issues
            if issue["code"] == "connector-crossing"
        }
        self.assertIn(("horizontal", "vertical_allowed"), crossing_pairs)
        self.assertIn(("horizontal", "vertical_third"), crossing_pairs)
        compiled["connectors"][0]["routing_exceptions"][0]["region"] = {
            "x": 2.45,
            "y": 1.45,
            "width": 0.1,
            "height": 0.1,
        }
        narrowed = publication.connector_geometry_issues(compiled)
        narrowed_pairs = {
            tuple(issue["connector_ids"])
            for issue in narrowed
            if issue["code"] == "connector-crossing"
        }
        self.assertNotIn(("horizontal", "vertical_allowed"), narrowed_pairs)
        self.assertIn(("horizontal", "vertical_third"), narrowed_pairs)

    def test_unresolved_dynamic_orthogonal_route_is_not_certified_as_a_diagonal(self):
        compiled = {
            "_quality_policy": {"profile": "publication"},
            "shapes": [
                {"id": "source", "x": 0.5, "y": 0.5, "width": 0.4, "height": 0.4},
                {"id": "target", "x": 4.5, "y": 2.5, "width": 0.4, "height": 0.4},
            ],
            "connectors": [
                {
                    "id": "dynamic",
                    "from": "source",
                    "to": "target",
                    "from_side": "right",
                    "to_side": "left",
                    "route": "orthogonal",
                }
            ],
        }

        issues = publication.connector_geometry_issues(compiled)

        self.assertIn("connector-route-unresolved", {issue["code"] for issue in issues})
        self.assertEqual(publication._connector_segments(compiled["connectors"][0], {shape["id"]: shape for shape in compiled["shapes"]}), [])

    def test_collinear_overlap_requires_exact_bounded_shared_trunk(self):
        compiled = {
            "_quality_policy": {"profile": "publication"},
            "shapes": [
                {"id": "a", "x": 0.5, "y": 1.0, "width": 0.4, "height": 0.4},
                {"id": "b", "x": 4.5, "y": 1.0, "width": 0.4, "height": 0.4},
                {"id": "c", "x": 1.5, "y": 1.0, "width": 0.4, "height": 0.4, "connector_obstacle": False},
                {"id": "d", "x": 3.5, "y": 1.0, "width": 0.4, "height": 0.4, "connector_obstacle": False},
            ],
            "connectors": [
                {"id": "long", "from": "a", "to": "b", "from_side": "right", "to_side": "left", "route": "straight"},
                {"id": "trunk", "from": "c", "to": "d", "from_side": "right", "to_side": "left", "route": "straight"},
            ],
        }
        failing = publication.connector_geometry_issues(compiled)
        self.assertIn("connector-overlap", {issue["code"] for issue in failing})

        compiled["connectors"][0]["routing_exceptions"] = [
            {
                "type": "shared_trunk",
                "target_id": "trunk",
                "reason": "Explicit semantic distribution trunk.",
                "max_overlap_length": 2.0,
                "region": {"x": 0.75, "y": 0.9, "width": 0.2, "height": 0.2},
            }
        ]
        still_failing = publication.connector_geometry_issues(compiled)
        self.assertIn("connector-overlap", {issue["code"] for issue in still_failing})
        compiled["connectors"][0]["routing_exceptions"] = [
            {
                "type": "shared_trunk",
                "target_id": "trunk",
                "reason": "Explicit semantic distribution trunk.",
                "max_overlap_length": 2.0,
                "region": {"x": 1.7, "y": 0.9, "width": 1.6, "height": 0.2},
            }
        ]
        passing = publication.connector_geometry_issues(compiled)
        self.assertNotIn("connector-overlap", {issue["code"] for issue in passing})

    def test_rendered_svg_routing_audit_records_good_metrics_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            svg = root / "route.svg"
            compiled = {
                "_quality_policy": {"profile": "publication"},
                "page": {"width": 5.0, "height": 3.0},
                "shapes": [
                    {"id": "source", "x": 0.5, "y": 1.5, "width": 0.4, "height": 0.4},
                    {"id": "target", "x": 4.5, "y": 1.5, "width": 0.4, "height": 0.4},
                ],
                "connectors": [
                    {
                        "id": "route",
                        "from": "source",
                        "to": "target",
                        "from_side": "right",
                        "to_side": "left",
                        "route": "orthogonal",
                        "resolved_points": [{"x": 0.7, "y": 1.5}, {"x": 4.3, "y": 1.5}],
                    }
                ],
            }
            visibility = {
                "connectors": [
                    {
                        "id": "route",
                        "begin_arrow": 0,
                        "end_arrow": 4,
                        "begin_x": 0.7,
                        "begin_y": 1.5,
                        "end_x": 4.3,
                        "end_y": 1.5,
                    }
                ]
            }
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 216">'
                '<g transform="translate(0,0)"><g transform="translate(0,0)">'
                '<title>connector_route</title><path d="M50.4 108 L309.6 108"/></g></g></svg>',
                encoding="utf-8",
            )

            good = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            self.assertEqual(good["status"], "pass")
            self.assertAlmostEqual(good["connectors"][0]["route_length_in"], 3.6, places=4)
            self.assertEqual(good["connectors"][0]["bend_count"], 0)

            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 216">'
                '<g><title>connector_route</title>'
                '<path d="M50.4 108 L50.4 3.6 L309.6 3.6 L309.6 108"/></g></svg>',
                encoding="utf-8",
            )
            perimeter = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            codes = {issue["code"] for issue in perimeter["issues"]}
            self.assertIn("connector-page-edge", codes)
            self.assertIn("connector-detour-ratio", codes)

            visibility["connectors"][0].update({"begin_arrow": 4, "end_arrow": 0, "end_x": 4.0})
            wrong_end = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            wrong_codes = {issue["code"] for issue in wrong_end["issues"]}
            self.assertIn("connector-arrow-direction", wrong_codes)
            self.assertIn("connector-target-port-miss", wrong_codes)

            compiled["connectors"][0]["directed"] = False
            undirected = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            undirected_codes = {issue["code"] for issue in undirected["issues"]}
            self.assertNotIn("connector-arrow-direction", undirected_codes)
            compiled["connectors"][0].pop("directed")

            svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 216"/>', encoding="utf-8")
            missing = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            self.assertIn("connector-rendered-geometry-missing", {issue["code"] for issue in missing["issues"]})


    def test_rendered_svg_audit_detects_crossing_node_and_excessive_bends(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "routes.svg"
            compiled = {
                "_quality_policy": {"profile": "publication"},
                "page": {"width": 5.0, "height": 3.0},
                "shapes": [
                    {"id": "left", "x": 0.5, "y": 1.5, "width": 0.4, "height": 0.4},
                    {"id": "right", "x": 4.5, "y": 1.5, "width": 0.4, "height": 0.4},
                    {"id": "top", "x": 2.5, "y": 2.5, "width": 0.4, "height": 0.4},
                    {"id": "bottom", "x": 2.5, "y": 0.5, "width": 0.4, "height": 0.4},
                    {"id": "obstacle", "x": 3.5, "y": 1.5, "width": 0.5, "height": 0.5},
                ],
                "connectors": [
                    {
                        "id": "horizontal",
                        "from": "left",
                        "to": "right",
                        "from_side": "right",
                        "to_side": "left",
                        "route": "orthogonal",
                        "resolved_points": [{"x": 0.7, "y": 1.5}, {"x": 4.3, "y": 1.5}],
                    },
                    {
                        "id": "vertical",
                        "from": "top",
                        "to": "bottom",
                        "from_side": "bottom",
                        "to_side": "top",
                        "route": "orthogonal",
                        "resolved_points": [{"x": 2.5, "y": 2.3}, {"x": 2.5, "y": 0.7}],
                    },
                ],
            }
            visibility = {
                "connectors": [
                    {"id": "horizontal", "begin_arrow": 0, "end_arrow": 4, "begin_x": 0.7, "begin_y": 1.5, "end_x": 4.3, "end_y": 1.5},
                    {"id": "vertical", "begin_arrow": 0, "end_arrow": 4, "begin_x": 2.5, "begin_y": 2.3, "end_x": 2.5, "end_y": 0.7},
                ]
            }
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 216">'
                '<g><title>connector_horizontal</title><path d="M50.4 108 L309.6 108"/></g>'
                '<g><title>connector_vertical</title><path d="M180 50.4 L180 165.6"/></g>'
                '</svg>',
                encoding="utf-8",
            )
            audit = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            codes = {issue["code"] for issue in audit["issues"]}
            self.assertIn("connector-crossing", codes)
            self.assertIn("connector-through-node", codes)

            compiled["shapes"] = [compiled["shapes"][0], compiled["shapes"][1]]
            compiled["connectors"] = [
                {
                    "id": "horizontal",
                    "from": "left",
                    "to": "right",
                    "from_side": "right",
                    "to_side": "left",
                    "route": "orthogonal",
                    "resolved_points": [
                        {"x": 0.7, "y": 1.5}, {"x": 1.0, "y": 1.5}, {"x": 1.0, "y": 1.9},
                        {"x": 2.0, "y": 1.9}, {"x": 2.0, "y": 1.5}, {"x": 3.0, "y": 1.5},
                        {"x": 3.0, "y": 1.9}, {"x": 4.3, "y": 1.9}, {"x": 4.3, "y": 1.5},
                    ],
                }
            ]
            visibility["connectors"] = [visibility["connectors"][0]]
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 216">'
                '<g><title>connector_horizontal</title>'
                '<path d="M50.4 108 L72 108 L72 79.2 L144 79.2 L144 108 L216 108 L216 79.2 L309.6 79.2 L309.6 108"/>'
                '</g></svg>',
                encoding="utf-8",
            )
            bends = publication.rendered_connector_routing_audit(compiled, [str(svg)], visibility)
            self.assertIn("connector-bend-count", {issue["code"] for issue in bends["issues"]})

    def test_executable_scientific_grammars_compile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            Image.new("RGB", (600, 300), "#2f5597").save(assets / "thumb.png", dpi=(600, 600))
            base = {
                "version": 2,
                "theme": "research-hybrid-systems",
                "overwrite": True,
                "publication": {"width_mm": 180, "height_mm": 100, "target_width_mm": 180},
                "quality": {"enabled": True, "profile": "publication"},
                "exports": ["out.svg", "out.pdf", "out.png"],
            }
            specs = [
                {
                    **base,
                    "output": "attention.vsdx",
                    "grammar": {
                        "name": "hierarchical_attention_stack",
                        "slots": {
                            "prompt": "language + image goal",
                            "prompt_tokens": ["text", "image", "goal"],
                            "history_tokens": ["obs1", "act1", "obs2"],
                            "object_encoders": ["object encoder A", "object encoder B"],
                            "attention_groups": ["Self attention", "Cross attention"],
                            "actions": ["pose", "grip", "stop"],
                        },
                    },
                },
                {
                    **base,
                    "output": "matrix.vsdx",
                    "grammar": {
                        "name": "training_data_algorithm_milestone_matrix",
                        "slots": {
                            "stages": [
                                {"stage": "Human data", "data": ["video", "language"], "algorithms": ["imitation"], "milestone": "bootstrapped policy"},
                                {"stage": "Task training", "data": ["teleop"], "algorithms": ["RL", "alignment"], "milestone": "robust skills"},
                            ]
                        },
                    },
                },
                {
                    **base,
                    "output": "remote.vsdx",
                    "assets": {"seg_thumb": {"type": "raster", "path": "assets/thumb.png", "role": "measured_result", "provenance": {"source": "experiment", "license": "project-owned"}}},
                    "grammar": {
                        "name": "remote_sensing_multisource_to_multitask",
                        "slots": {
                            "sources": ["optical", "SAR"],
                            "preprocessing": ["calibration", "patch QC"],
                            "backbone": "foundation encoder",
                            "outputs": [{"task": "Segmentation", "asset": "seg_thumb"}],
                        },
                    },
                },
            ]
            expected = [
                ("attention", "attention_self_1", "attention_cross_1"),
                ("matrix", "matrix_header_data", "matrix_stage_1"),
                ("remote", "remote_backbone", "remote_output_1"),
            ]
            for spec, checks in zip(specs, expected):
                path = root / f"{checks[0]}.json"
                path.write_text(json.dumps(spec), encoding="utf-8")
                result = compile_spec(path)
                compiled = load_json(Path(result["compiled_spec"]))
                shape_ids = {shape["id"] for shape in compiled["shapes"]}
                connector_ids = {connector.get("id") for connector in compiled["connectors"]}
                self.assertIn(checks[1], shape_ids)
                self.assertIn(checks[2], shape_ids)
                self.assertGreaterEqual(len(connector_ids), 2)
                self.assertEqual(compiled["_grammar"]["name"], spec["grammar"]["name"])

    def test_advanced_theme_tokens_affect_shapes_connectors_and_asset_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            Image.new("RGB", (1000, 500), "#2458A6").save(assets / "thumb.png", dpi=(600, 600))
            spec = {
                "version": 2,
                "mode": "hybrid",
                "theme": "research-hybrid-systems",
                "accessibility_mode": "grayscale",
                "theme_tokens": {
                    "typography": {"body_pt": 9.25, "caption_pt": 8.0},
                    "spacing_scale_mm": {"panel_padding": 10, "row_gap": 5},
                    "stroke_scale_pt": {"normal": 1.05, "trunk": 2.1},
                    "corner_radius": {"node": 0.09},
                    "grayscale_fallback": {"model": "dash_dot"},
                    "connector_treatment": {"route": "straight", "arrow_size": "large"},
                    "image_frame_treatment": {"fit": "cover", "border": "#123456", "border_pt": 0.8},
                },
                "output": "theme.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 180, "height_mm": 100},
                "quality": {"enabled": True, "profile": "publication"},
                "grammar": {
                    "name": "hierarchical_attention_stack",
                    "parameters": {"attention_groups": 2, "page_width_in": 7.0866, "page_height_in": 3.937},
                    "slots": {"prompt": "Prompt", "object_encoders": ["encoder"], "actions": ["a", "b"]},
                },
                "assets": {"thumb": {"type": "raster", "path": "assets/thumb.png", "role": "schematic", "provenance": {"source": "fixture", "license": "project-owned"}}},
                "asset_instances": [{"id": "thumb_i", "asset": "thumb", "x": 2, "y": 1, "width": 1, "height": 1}],
                "shapes": [{"id": "theme_node", "kind": "rounded_rectangle", "role": "model", "text": "Model", "x": 1, "y": 1, "width": 1, "height": 0.5}],
                "connectors": [{"id": "theme_flow", "from": "theme_node", "to": "attention_self_1", "role": "flow"}],
                "exports": ["theme.png"],
            }
            spec_path = root / "theme.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            manifest = load_json(Path(result["asset_manifest"]))
            node = next(shape for shape in compiled["shapes"] if shape["id"] == "theme_node")
            prompt = next(shape for shape in compiled["shapes"] if shape["id"] == "attention_prompt_panel")
            connector = next(item for item in compiled["connectors"] if item["id"] == "theme_flow")
            image = manifest["images"][0]

        self.assertAlmostEqual(prompt["x"], 1.1437, places=3)
        self.assertEqual(node["font_size"], 9.25)
        self.assertEqual(node["line_width"], 1.05)
        self.assertEqual(node["rounding"], 0.09)
        self.assertEqual(node["line_pattern"], "dash_dot")
        self.assertEqual(connector["line_width"], 2.1)
        self.assertEqual(connector["route"], "straight")
        self.assertEqual(connector["arrow_size"], "large")
        self.assertEqual(image["fit"], "cover")
        self.assertAlmostEqual(image["placed_width"], 2.0, places=3)
        self.assertEqual(image["frame_line"], "#123456")
        self.assertEqual(image["frame_line_width"], 0.8)

    def test_grayscale_fallback_is_explicit_and_preserves_shape_override(self):
        """Color figures keep semantic solid lines unless grayscale is requested."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = {
                "version": 2,
                "theme": "research-hybrid-systems",
                "theme_tokens": {"grayscale_fallback": {"model": "dash_dot"}},
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 60},
                "quality": {"enabled": True, "profile": "publication"},
                "exports": ["figure.png"],
            }
            cases = {
                "color": {**base, "output": "color.vsdx"},
                "gray": {**base, "output": "gray.vsdx", "accessibility_mode": "grayscale"},
                "override": {
                    **base,
                    "output": "override.vsdx",
                    "accessibility_mode": "grayscale",
                    "shapes": [
                        {
                            "id": "model",
                            "kind": "rounded_rectangle",
                            "role": "model",
                            "text": "Model",
                            "x": 2,
                            "y": 1,
                            "width": 1.2,
                            "height": 0.5,
                            "line_pattern": "dotted",
                        }
                    ],
                },
            }
            compiled_by_case = {}
            for name, spec in cases.items():
                if "shapes" not in spec:
                    spec = {
                        **spec,
                        "shapes": [
                            {
                                "id": "model",
                                "kind": "rounded_rectangle",
                                "role": "model",
                                "text": "Model",
                                "x": 2,
                                "y": 1,
                                "width": 1.2,
                                "height": 0.5,
                            }
                        ],
                    }
                spec_path = root / f"{name}.json"
                spec_path.write_text(json.dumps(spec), encoding="utf-8")
                result = compile_spec(spec_path)
                compiled_by_case[name] = load_json(Path(result["compiled_spec"]))

        patterns = {
            name: compiled["shapes"][0]["line_pattern"]
            for name, compiled in compiled_by_case.items()
        }
        self.assertEqual(patterns["color"], "solid")
        self.assertEqual(patterns["gray"], "dash_dot")
        self.assertEqual(patterns["override"], "dotted")

    def test_token_stream_retains_real_token_metadata_and_v52_geometry_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "theme": "research-hybrid-systems",
                "output": "v52-components.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 150, "height_mm": 80},
                "quality": {"enabled": True, "profile": "publication"},
                "components": [
                    {
                        "id": "history_tokens",
                        "type": "token_stream",
                        "x": 2.1,
                        "y": 2.2,
                        "width": 2.0,
                        "height": 0.35,
                        "tokens": [
                            {"id": "history_object_1", "text": "o1", "reference_id": "ref_o1", "semantic_type": "object_token"},
                            {
                                "id": "history_action_1",
                                "text": "a1",
                                "reference_id": "ref_a1",
                                "semantic_type": "action_token",
                                "formula": {
                                    "mode": "native_rich_text",
                                    "source": "a_1",
                                    "display_text": "a1",
                                    "runs": [
                                        {"text": "a", "script": "normal", "font_size_pt": 9},
                                        {"text": "1", "script": "sub", "font_size_pt": 7, "baseline_offset_pt": -2},
                                    ],
                                },
                            },
                        ],
                    }
                ],
                "shapes": [
                    {"id": "cube", "kind": "cube", "x": 0.7, "y": 0.6, "width": 0.5, "height": 0.5},
                    {"id": "cylinder", "kind": "cylinder", "x": 1.4, "y": 0.6, "width": 0.5, "height": 0.5},
                    {"id": "brace", "kind": "brace", "brace_direction": "left", "x": 2.1, "y": 0.6, "width": 0.25, "height": 0.6, "fill": "none"},
                    {"id": "switch", "kind": "switch", "x": 2.8, "y": 0.6, "width": 0.5, "height": 0.28},
                    {"id": "concat", "kind": "concat", "x": 3.55, "y": 0.6, "width": 0.55, "height": 0.3, "fill": "none"},
                    {"id": "skip", "kind": "skip_connection", "x": 4.25, "y": 0.6, "width": 0.5, "height": 0.2, "fill": "none"},
                ],
                "exports": ["v52-components.png"],
            }
            spec_path = root / "v52-components.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            token_shapes = {shape["id"]: shape for shape in compiled["shapes"] if shape["id"].startswith("history_")}
            validation = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ROOT / "scripts" / "visio.ps1"),
                    "-SpecPath",
                    str(spec_path),
                    "-ValidateOnly",
                ],
                cwd=ROOT.parent,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )

        self.assertEqual(token_shapes["history_object_1"]["reference_id"], "ref_o1")
        self.assertEqual(token_shapes["history_object_1"]["semantic_type"], "object_token")
        self.assertEqual(token_shapes["history_action_1"]["formula"]["source"], "a_1")
        self.assertEqual(validation.returncode, 0, validation.stdout + validation.stderr)

    def test_compile_orders_opaque_containers_before_component_content_and_group_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "theme": "research-hybrid-systems",
                "output": "draw-order.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 60},
                "quality": {"enabled": True},
                "components": [
                    {
                        "id": "tokens",
                        "type": "token_stream",
                        "x": 1.9,
                        "y": 1.45,
                        "width": 1.8,
                        "height": 0.3,
                        "tokens": [
                            {"id": "token_a", "fill": "#EE9159", "line": "#EE9159"},
                            {"id": "token_b", "fill": "#E4CCFF", "line": "#E4CCFF"},
                        ],
                    }
                ],
                # Deliberately list content before its opaque containers. The
                # compiler must not treat array position or ID spelling as z.
                "shapes": [
                    {"id": "formula", "kind": "rectangle", "text": "epsilon theta", "x": 1.9, "y": 0.9, "width": 0.8, "height": 0.25},
                    {"id": "inner_panel", "kind": "rounded_rectangle", "text": "", "x": 1.9, "y": 1.2, "width": 2.4, "height": 1.2, "fill": "#D8F8D5", "allows_children": True},
                    {"id": "outer_panel", "kind": "rounded_rectangle", "text": "", "x": 1.9, "y": 1.2, "width": 3.4, "height": 1.9, "fill": "#FFFBDA", "allows_children": True},
                ],
                "groups": [{"id": "module", "members": ["formula", "token_b", "outer_panel", "token_a", "inner_panel"]}],
                "exports": ["draw-order.png"],
            }
            spec_path = root / "draw-order.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))

        ids = [shape["id"] for shape in compiled["shapes"]]
        self.assertLess(ids.index("outer_panel"), ids.index("inner_panel"))
        self.assertLess(ids.index("inner_panel"), ids.index("token_a"))
        self.assertLess(ids.index("inner_panel"), ids.index("token_b"))
        self.assertLess(ids.index("inner_panel"), ids.index("formula"))
        layers = {shape["id"]: shape["layer"] for shape in compiled["shapes"]}
        self.assertEqual(layers["outer_panel"], "background")
        self.assertEqual(layers["inner_panel"], "background")
        self.assertEqual(layers["token_a"], "content")
        group = compiled["_groups"][0]
        self.assertEqual(group["draw_members"][:2], ["outer_panel", "inner_panel"])
        self.assertEqual(set(group["draw_members"][2:]), {"token_a", "token_b", "formula"})

    def test_reference_requirements_stay_fixed_when_title_or_t5_connector_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (600, 350), "white").save(reference)
            page_w, page_h = 120 / 25.4, 70 / 25.4

            def bbox(x, y, width, height):
                return [
                    (x - width / 2) / page_w,
                    1 - (y + height / 2) / page_h,
                    width / page_w,
                    height / page_h,
                ]

            evidence = {
                "schema_version": 3,
                "reference_image": {
                    "path": reference.name,
                    "sha256": sha256_file(reference),
                    "width_px": 600,
                    "height_px": 350,
                },
                "analysis_provenance": {
                    "method": "manual transcription from immutable reference fixture",
                    "created_by": "unit-test-reference-reviewer",
                    "created_at": "2026-09-16T00:00:00Z",
                    "tool_version": "publication-v5.2.2-test",
                    "independent_from_target_spec": True,
                },
                "coordinate_system": {"origin": "top-left", "units": "normalized_bbox"},
                "panels": [{"id": "ref_panel", "label": "Prompt", "required": True, "bbox": bbox(2.36, 1.38, 4.0, 2.4)}],
                "nodes": [
                    {"id": "ref_t5", "label": "T5", "required": True, "bbox": bbox(2.36, 0.75, 0.8, 0.35), "panel_id": "ref_panel"},
                    {"id": "ref_prompt_tokens", "label": "Prompt Tokens", "required": True, "bbox": bbox(2.36, 1.35, 2.2, 0.55), "panel_id": "ref_panel"},
                    {"id": "ref_prompt_title", "label": "Prompt Tokens title", "required": True, "bbox": bbox(2.36, 1.56, 1.5, 0.16), "panel_id": "ref_panel"},
                ],
                "major_connectors": [{"id": "ref_t5_prompt", "from": "ref_t5", "to": "ref_prompt_tokens", "required": True, "directed": True}],
                "reading_order": ["ref_prompt_title", "ref_prompt_tokens", "ref_t5"],
                "rows": 3,
                "columns": 1,
            }
            (root / "reference-structure.json").write_text(json.dumps(evidence), encoding="utf-8")
            base_spec = {
                "version": 2,
                "mode": "reference-rebuild",
                "theme": "research-hybrid-systems",
                "output": "baseline.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 120, "height_mm": 70, "target_width_mm": 120},
                "quality": {"enabled": True, "profile": "publication"},
                "reference_image": reference.name,
                "reference_structure": "reference-structure.json",
                "components": [{"id": "panel", "type": "panel", "reference_id": "ref_panel", "x": 2.36, "y": 1.38, "width": 4.0, "height": 2.4}],
                "shapes": [
                    {"id": "t5", "kind": "trapezoid", "text": "T5", "reference_id": "ref_t5", "x": 2.36, "y": 0.75, "width": 0.8, "height": 0.35},
                    {"id": "prompt_tokens", "kind": "rounded_rectangle", "text": "", "reference_id": "ref_prompt_tokens", "x": 2.36, "y": 1.35, "width": 2.2, "height": 0.55, "allows_children": True},
                    {"id": "prompt_title", "kind": "rectangle", "text": "Prompt Tokens", "reference_id": "ref_prompt_title", "x": 2.36, "y": 1.56, "width": 1.5, "height": 0.16},
                ],
                "connectors": [{"id": "t5_to_prompt_tokens", "reference_id": "ref_t5_prompt", "from": "t5", "to": "prompt_tokens", "from_side": "top", "to_side": "bottom"}],
                "exports": ["baseline.png"],
            }

            def audit_for(name, spec):
                spec = json.loads(json.dumps(spec))
                spec["output"] = f"{name}.vsdx"
                path = root / f"{name}.json"
                path.write_text(json.dumps(spec), encoding="utf-8")
                result = compile_spec(path)
                compiled = load_json(Path(result["compiled_spec"]))
                return load_json(Path(compiled["_reference_audit"]))

            baseline = audit_for("baseline", base_spec)
            missing_connector_spec = json.loads(json.dumps(base_spec))
            missing_connector_spec["connectors"] = []
            missing_connector = audit_for("missing-connector", missing_connector_spec)
            missing_title_spec = json.loads(json.dumps(base_spec))
            missing_title_spec["shapes"] = [shape for shape in missing_title_spec["shapes"] if shape["id"] != "prompt_title"]
            missing_title = audit_for("missing-title", missing_title_spec)

        self.assertEqual(baseline["status"], "pass", baseline["issues"])
        self.assertIn("reference-connector-coverage", {issue["code"] for issue in missing_connector["issues"]})
        self.assertIn("ref_t5_prompt", next(issue["missing"] for issue in missing_connector["issues"] if issue["code"] == "reference-connector-coverage"))
        self.assertIn("reference-node-coverage", {issue["code"] for issue in missing_title["issues"]})
        self.assertIn("ref_prompt_title", next(issue["missing"] for issue in missing_title["issues"] if issue["code"] == "reference-node-coverage"))


    def test_asset_region_audit_detects_blank_out_of_bounds_and_oversized_regions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            png = root / "render.png"
            Image.new("RGB", (400, 300), "#ffffff").save(png)
            compiled = {"page": {"width": 4.0, "height": 3.0}}
            asset_audit = {
                "instances": [
                    {"id": "blank", "x": 1.0, "y": 1.0, "placed_width": 0.8, "placed_height": 0.6, "layer": "content"},
                    {"id": "oob", "x": -0.2, "y": 1.0, "placed_width": 0.8, "placed_height": 0.6, "layer": "content"},
                    {"id": "oversized", "x": 2.0, "y": 1.5, "placed_width": 3.4, "placed_height": 2.4, "layer": "content"},
                ]
            }
            issues = asset_region_issues(compiled, asset_audit, [str(png)])

        codes = {issue["code"] for issue in issues}
        self.assertIn("asset-region-blank", codes)
        self.assertIn("asset-region-out-of-bounds", codes)
        self.assertIn("asset-region-oversized", codes)

    def test_reference_render_audit_uses_bounded_trusted_image_limit_and_restores_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            export = root / "export.png"
            Image.new("RGB", (24, 18), "#336699").save(reference)
            Image.new("RGB", (48, 36), "#336699").save(export)
            compiled = {
                "_reference_image_path": str(reference),
                "output": str(root / "out.vsdx"),
                "quality": {"reference_similarity_max_mae": 0.20},
            }
            from PIL import Image as PilImage

            with patch.object(PilImage, "MAX_IMAGE_PIXELS", 1):
                audit = publication.reference_render_audit(compiled, [str(export)])
                self.assertEqual(audit["status"], "pass")
                self.assertEqual(PilImage.MAX_IMAGE_PIXELS, 1)

    def test_reference_image_and_theme_tokens_affect_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = root / "reference.png"
            Image.new("RGB", (100, 80), "#eeeeee").save(reference)
            reference_structure = root / "reference-structure.json"
            reference_structure.write_text(
                json.dumps({
                    "schema_version": 2,
                    "panels": [{"id": "ref_panel", "label": "panel", "required": True, "bbox": [0.1, 0.1, 0.8, 0.8]}],
                    "nodes": [
                        {"id": "ref_input", "label": "Input", "required": True, "bbox": [0.1, 0.4, 0.2, 0.2], "panel_id": "ref_panel"},
                        {"id": "ref_model", "label": "Model", "required": True, "bbox": [0.4, 0.4, 0.2, 0.2], "panel_id": "ref_panel"},
                    ],
                    "major_connectors": [{"id": "ref_input_model", "from": "ref_input", "to": "ref_model", "required": True}],
                    "reading_order": ["ref_input", "ref_model"],
                    "rows": 1,
                    "columns": 2,
                }),
                encoding="utf-8",
            )
            spec = {
                "version": 2,
                "mode": "reference-rebuild",
                "theme": "research-hybrid-systems",
                "output": "ref.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 180, "height_mm": 80},
                "quality": {"enabled": True, "profile": "publication"},
                "reference_image": "reference.png",
                "reference_structure": "reference-structure.json",
                "theme_tokens": {"stroke_scale_pt": {"trunk": 2.4}},
                "components": [{"id": "panel", "type": "panel", "reference_id": "ref_panel", "x": 2.2, "y": 1, "width": 3.4, "height": 1.4}],
                "shapes": [
                    {"id": "input", "kind": "rectangle", "reference_id": "ref_input", "text": "Input", "x": 1, "y": 1, "width": 1, "height": 0.5},
                    {"id": "model", "kind": "rectangle", "reference_id": "ref_model", "text": "Model", "x": 3, "y": 1, "width": 1, "height": 0.5},
                ],
                "connectors": [{"id": "main", "reference_id": "ref_input_model", "from": "input", "to": "model", "role": "flow"}],
                "exports": ["ref.png"],
            }
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(spec_path)
            compiled = load_json(Path(result["compiled_spec"]))
            reference_audit = load_json(Path(compiled["_reference_audit"]))
            self.assertEqual(reference_audit["reference_image"]["path"], "reference.png")
            self.assertEqual(reference_audit["reference_image"]["sha256"], sha256_file(reference))
            self.assertGreaterEqual(reference_audit["metrics"]["node_coverage"]["actual"], 1.0)
            connector = next(item for item in compiled["connectors"] if item["id"] == "main")
            self.assertEqual(connector["line_width"], 2.4)

    def test_visio_e2e_renders_svg_asset_and_checks_real_artifacts_when_available(self):
        require_visio_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            write_varied_svg(assets / "layered.svg")
            spec = {
                "version": 2,
                "mode": "hybrid",
                "theme": "research-hybrid-systems",
                "output": "out/e2e.vsdx",
                "overwrite": True,
                "publication": {
                    "width_mm": 120,
                    "height_mm": 70,
                    "target_width_mm": 120,
                    "font_size_pt": 8.6,
                    "export_dpi": 600,
                    "raster_extent": "page",
                },
                "quality": {"enabled": True, "profile": "publication", "report": "out/e2e-quality.json"},
                "assets": {
                    "layered": {
                        "type": "vector",
                        "path": "assets/layered.svg",
                        "role": "schematic",
                        "provenance": {"source": "drawn fixture", "license": "project-owned"},
                    }
                },
                "asset_instances": [{"id": "layered_i", "asset": "layered", "x": 2.2, "y": 1.3, "width": 1.2, "height": 0.6, "z_index": -1, "layer": "content"}],
                "shapes": [
                    {"id": "input", "kind": "rectangle", "role": "input", "text": "Input", "x": 0.8, "y": 1.3, "width": 0.7, "height": 0.42},
                    {"id": "native_overlay", "kind": "rectangle", "role": "output", "text": "", "x": 2.2, "y": 1.3, "width": 0.3, "height": 0.18, "fill": "#FFF3EF", "line": "#C94A2A"},
                    {"id": "output", "kind": "rectangle", "role": "output", "text": "Output", "x": 3.8, "y": 1.3, "width": 0.7, "height": 0.42},
                ],
                "connectors": [
                    {
                        "id": "flow",
                        "from": "input",
                        "to": "output",
                        "from_side": "right",
                        "to_side": "left",
                        "waypoints": [
                            {"x": 1.25, "y": 1.3},
                            {"x": 1.25, "y": 2.1},
                            {"x": 3.35, "y": 2.1},
                            {"x": 3.35, "y": 1.3},
                        ],
                    }
                ],
                "exports": ["out/e2e.svg", "out/e2e.pdf", "out/e2e.png"],
            }
            spec_path = root / "e2e.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            render = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ROOT / "scripts" / "visio.ps1"),
                    "-SpecPath",
                    str(spec_path),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(render.returncode, 0, render.stdout + render.stderr)
            out = root / "out"
            artifacts = [out / "e2e.vsdx", out / "e2e.svg", out / "e2e.pdf", out / "e2e.png"]
            for artifact in artifacts:
                self.assertTrue(artifact.exists(), artifact)
                self.assertGreater(artifact.stat().st_size, 0, artifact)
            quality = load_json(out / "e2e-quality.json")
            compiled = load_json(out / "e2e-compiled-v1.json")
            embedding = quality["asset_embedding"][0]
            self.assertEqual(quality["status"], "visual_review_required")
            self.assertFalse(quality["visual_review"]["confirmed"])
            self.assertEqual(quality["connector_visibility"]["status"], "pass")
            self.assertEqual(quality["connector_visibility"]["connector_count_1d"], 1)
            self.assertTrue(quality["connector_visibility"]["connectors"][0]["one_d"])
            self.assertTrue(quality["connector_visibility"]["connectors"][0]["begin_glued"])
            self.assertTrue(quality["connector_visibility"]["connectors"][0]["end_glued"])
            self.assertEqual(quality["connector_routing"]["status"], "pass")
            self.assertEqual(quality["quality_dimensions"]["connection_topology"]["status"], "pass")
            route_record = quality["connector_routing"]["connectors"][0]
            self.assertTrue(route_record["rendered_points"])
            self.assertLessEqual(route_record["bend_count"], 4)
            self.assertLessEqual(route_record["detour_ratio"], 1.8)
            self.assertAlmostEqual(embedding["actual_width"], 1.2, delta=0.03)
            self.assertAlmostEqual(embedding["actual_height"], 0.6, delta=0.03)
            self.assertIsNotNone(embedding["bounding_box"])
            self.assertEqual(embedding["z_index"], -1)
            with Image.open(out / "e2e.png") as image:
                expected_width = round(120 / 25.4 * 600)
                expected_height = round(70 / 25.4 * 600)
                self.assertLessEqual(abs(image.width - expected_width), 2)
                self.assertLessEqual(abs(image.height - expected_height), 2)
                page_w = float(compiled["page"]["width"])
                page_h = float(compiled["page"]["height"])
                px = int(round(2.2 / page_w * image.width))
                py = int(round(image.height - (1.3 / page_h * image.height)))
                sample = image.crop((px - 2, py - 2, px + 3, py + 3)).convert("RGB")
                pixels = list(sample.getdata())
                red = sum(pixel[0] for pixel in pixels) / len(pixels)
                green = sum(pixel[1] for pixel in pixels) / len(pixels)
                blue = sum(pixel[2] for pixel in pixels) / len(pixels)
                self.assertGreater(red, 240)
                self.assertGreater(green, 220)
                self.assertGreater(blue, 210)

    def test_visio_e2e_renders_native_formula_runs_and_upright_rotation(self):
        require_visio_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "theme": "research-hybrid-systems",
                "output": "out/formula-e2e.vsdx",
                "overwrite": True,
                "publication": {
                    "width_mm": 120,
                    "height_mm": 70,
                    "target_width_mm": 120,
                    "font_size_pt": 10,
                    "export_dpi": 600,
                    "raster_extent": "page",
                },
                "quality": {"enabled": True, "profile": "publication", "report": "out/formula-e2e-quality.json"},
                "hard_constraints": {
                    "cjk_font_family": "SimSun",
                    "cjk_font_size_pt": 12,
                    "allow_font_shrink": False,
                    "formula_mode": "native_rich_text",
                    "require_native_shapes": True,
                    "require_glued_connectors": True,
                },
                "shapes": [
                    {
                        "id": "formula",
                        "kind": "rectangle",
                        "text": "xt",
                        "font_family": "Cambria Math",
                        "font_size": 10,
                        "x": 1.3,
                        "y": 1.45,
                        "width": 1.25,
                        "height": 0.58,
                        "formula": {
                            "mode": "native_rich_text",
                            "source": "x_t",
                            "display_text": "xt",
                            "runs": [
                                {"text": "x", "script": "normal", "font_family": "Cambria Math", "font_size_pt": 10},
                                {"text": "t", "script": "sub", "baseline_offset_pt": -2, "font_family": "Cambria Math", "font_size_pt": 7},
                            ],
                        },
                    },
                    {
                        "id": "target",
                        "kind": "rectangle",
                        "text": "Target",
                        "font_family": "Arial",
                        "asian_font_family": "SimSun",
                        "font_size": 12,
                        "x": 2.85,
                        "y": 1.45,
                        "width": 0.75,
                        "height": 0.58,
                    },
                    {
                        "id": "rotated_cjk",
                        "kind": "rectangle",
                        "text": "\u65cb\u8f6c",
                        "font_family": "SimSun",
                        "asian_font_family": "SimSun",
                        "font_size": 12,
                        "x": 4.05,
                        "y": 1.4,
                        "width": 1.25,
                        "height": 0.58,
                        "angle": 90,
                        "flip_x": True,
                        "keep_text_upright": True,
                    },
                    {
                        "id": "native_brace",
                        "kind": "brace",
                        "brace_direction": "right",
                        "text": "",
                        "x": 0.35,
                        "y": 1.45,
                        "width": 0.18,
                        "height": 1.15,
                        "fill": "none",
                        "line": "#1F2937",
                        "line_width": 1.0,
                    },
                ],
                "connectors": [{"id": "formula_to_target", "from": "formula", "to": "target", "from_side": "right", "to_side": "left", "route": "straight"}],
                "exports": ["out/formula-e2e.svg", "out/formula-e2e.pdf", "out/formula-e2e.png", "out/formula-e2e.emf"],
            }
            spec_path = root / "formula-e2e.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            render = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ROOT / "scripts" / "visio.ps1"),
                    "-SpecPath",
                    str(spec_path),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(render.returncode, 0, render.stdout + render.stderr)
            out = root / "out"
            artifacts = [out / "formula-e2e.vsdx", out / "formula-e2e.svg", out / "formula-e2e.pdf", out / "formula-e2e.png", out / "formula-e2e.emf"]
            for artifact in artifacts:
                self.assertTrue(artifact.exists(), artifact)
                self.assertGreater(artifact.stat().st_size, 256, artifact)
            quality = load_json(out / "formula-e2e-quality.json")
            compiled = load_json(out / "formula-e2e-compiled-v1.json")
            self.assertEqual(quality["critical_issue_count"], 0)
            self.assertEqual(quality["formula_render"]["status"], "pass")
            self.assertEqual(quality["formula_render"]["formula_count"], 1)
            self.assertEqual(quality["quality_dimensions"]["formula"]["status"], "pass")
            self.assertEqual(quality["quality_dimensions"]["connection_topology"]["status"], "pass")
            special_shapes = {record["id"]: record for record in quality["special_shape_audit"]["shapes"]}
            self.assertEqual(special_shapes["native_brace"]["representation"], "native_bezier_geometry")
            self.assertTrue(special_shapes["native_brace"]["applied"])
            self.assertEqual(quality["transform_audit"]["status"], "pass")
            self.assertTrue(quality["transform_audit"]["shapes"][0]["text"]["upright"])
            self.assertEqual(quality["transform_audit"]["shapes"][0]["text"]["relative_angle"], 90)
            self.assertTrue(quality["connector_visibility"]["connectors"][0]["one_d"])
            self.assertTrue(quality["connector_visibility"]["connectors"][0]["begin_glued"])
            self.assertTrue(quality["connector_visibility"]["connectors"][0]["end_glued"])
            with ZipFile(out / "formula-e2e.vsdx") as archive:
                page_xml = archive.read("visio/pages/page1.xml").decode("utf-8", errors="replace")
            rotated_xml = page_xml[page_xml.index("NameU='node_rotated_cjk'") :]
            rotated_xml = rotated_xml[: rotated_xml.index("</Shape>")]
            self.assertIn("N='Angle' V='1.5707963267949' U='DEG'", rotated_xml)
            self.assertIn("N='TxtAngle' V='1.5707963267949' U='DEG'", rotated_xml)
            svg_text = (out / "formula-e2e.svg").read_text(encoding="utf-8", errors="replace")
            self.assertIn("xt", svg_text)
            self.assertNotIn("x_t", svg_text)
            self.assertIn("Cambria Math", svg_text)
            self.assertTrue((out / "formula-e2e.pdf").read_bytes().startswith(b"%PDF"))
            self.assertTrue((out / "formula-e2e.emf").read_bytes()[:4] in {b"\x01\x00\x00\x00", b" EMF"})
            with Image.open(out / "formula-e2e.png") as image:
                self.assertGreater(image.width, 1000)
                self.assertGreater(image.height, 500)
                self.assertGreater(len(set(image.convert("RGB").getdata())), 10)
            self.assertEqual(compiled["shapes"][0]["formula"]["mode"], "native_rich_text")


    def test_visio_e2e_keeps_tokens_and_nested_content_visible_above_opaque_panels(self):
        require_visio_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "theme": "research-hybrid-systems",
                "output": "out/z-order.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 100, "height_mm": 60, "target_width_mm": 100, "export_dpi": 600, "raster_extent": "page"},
                "quality": {"enabled": True, "report": "out/z-order-quality.json"},
                "components": [
                    {
                        "id": "token_stream",
                        "type": "token_stream",
                        "x": 1.968,
                        "y": 1.48,
                        "width": 2.20,
                        "height": 0.34,
                        "tokens": [
                            {"id": "token_red", "fill": "#EE9159", "line": "#EE9159"},
                            {"id": "token_purple", "fill": "#E4CCFF", "line": "#E4CCFF"},
                            {"id": "token_green", "fill": "#D9FFED", "line": "#D9FFED"},
                        ],
                    }
                ],
                # These opaque panels intentionally come after component
                # expansion in the source. Before v5.2.2 they covered the
                # tokens and the U-Net/formula content after grouping.
                "shapes": [
                    {"id": "unet", "kind": "trapezoid", "trapezoid_direction": "right", "text": "", "x": 1.45, "y": 0.86, "width": 0.78, "height": 0.48, "fill": "#BDE3FF", "line": "#3C8DBC"},
                    {"id": "formula", "kind": "rectangle", "text": "epsilon theta", "x": 2.35, "y": 0.86, "width": 0.85, "height": 0.25, "fill": "none", "line": "#D8F8D5"},
                    {"id": "inner_panel", "kind": "rounded_rectangle", "text": "", "x": 1.968, "y": 1.18, "width": 2.85, "height": 1.30, "fill": "#D8F8D5", "line": "#98B74D", "allows_children": True},
                    {"id": "outer_panel", "kind": "rounded_rectangle", "text": "", "x": 1.968, "y": 1.18, "width": 3.45, "height": 1.90, "fill": "#FFFBDA", "line": "#D9C66F", "allows_children": True},
                ],
                "groups": [{"id": "module", "members": ["unet", "formula", "token_red", "token_purple", "token_green", "inner_panel", "outer_panel"]}],
                "connectors": [{"id": "unet_formula", "from": "unet", "to": "formula", "from_side": "right", "to_side": "left", "route": "straight"}],
                "exports": ["out/z-order.svg", "out/z-order.pdf", "out/z-order.png"],
            }
            spec_path = root / "z-order.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            render = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "visio.ps1"), "-SpecPath", str(spec_path)],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=240,
            )
            self.assertEqual(render.returncode, 0, render.stdout + render.stderr)
            out = root / "out"
            compiled = load_json(out / "z-order-compiled-v1.json")
            quality = load_json(out / "z-order-quality.json")
            self.assertFalse(quality["group_audit"]["issues"], quality["group_audit"]["issues"])
            self.assertEqual(quality["group_audit"]["groups"][0]["draw_members"][:2], ["outer_panel", "inner_panel"])

            shapes = {shape["id"]: shape for shape in compiled["shapes"]}
            expected = {
                "token_red": (238, 145, 89),
                "token_purple": (228, 204, 255),
                "token_green": (217, 255, 237),
            }
            with Image.open(out / "z-order.png") as image:
                rgb = image.convert("RGB")
                page_w = float(compiled["page"]["width"])
                page_h = float(compiled["page"]["height"])
                for shape_id, color in expected.items():
                    shape = shapes[shape_id]
                    left = round((shape["x"] - shape["width"] * 0.25) / page_w * rgb.width)
                    right = round((shape["x"] + shape["width"] * 0.25) / page_w * rgb.width)
                    top = round((page_h - (shape["y"] + shape["height"] * 0.25)) / page_h * rgb.height)
                    bottom = round((page_h - (shape["y"] - shape["height"] * 0.25)) / page_h * rgb.height)
                    pixels = list(rgb.crop((left, top, right, bottom)).getdata())
                    matches = sum(all(abs(pixel[channel] - color[channel]) <= 10 for channel in range(3)) for pixel in pixels)
                    self.assertGreaterEqual(matches / len(pixels), 0.95, shape_id)

                unet = shapes["unet"]
                px = round(unet["x"] / page_w * rgb.width)
                py = round((page_h - unet["y"]) / page_h * rgb.height)
                sample = list(rgb.crop((px - 4, py - 4, px + 5, py + 5)).getdata())
                self.assertGreaterEqual(sum(all(abs(pixel[c] - (189, 227, 255)[c]) <= 12 for c in range(3)) for pixel in sample) / len(sample), 0.85)
            self.assertIn("epsilon theta", (out / "z-order.svg").read_text(encoding="utf-8"))

    def test_visio_e2e_creates_reopenable_real_group_with_glued_connector(self):
        require_visio_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "version": 2,
                "mode": "native",
                "theme": "research-hybrid-systems",
                "output": "out/grouped.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 120, "height_mm": 70, "target_width_mm": 120, "export_dpi": 600, "raster_extent": "page"},
                "quality": {"enabled": True, "profile": "publication", "report": "out/grouped-quality.json"},
                "groups": [{"id": "pipeline", "members": ["input", "model"], "reference_id": "ref_panel"}],
                "shapes": [
                    {"id": "input", "kind": "rectangle", "text": "Input", "x": 0.95, "y": 1.4, "width": 0.7, "height": 0.42, "group_id": "pipeline"},
                    {"id": "model", "kind": "rectangle", "text": "Model", "x": 2.05, "y": 1.4, "width": 0.7, "height": 0.42, "group_id": "pipeline"},
                    {"id": "output", "kind": "rectangle", "text": "Output", "x": 3.25, "y": 1.4, "width": 0.7, "height": 0.42},
                ],
                "connectors": [
                    {
                        "id": "inside_flow",
                        "from": "input",
                        "to": "model",
                        "from_side": "right",
                        "to_side": "left",
                        "route": "orthogonal",
                        "waypoints": [
                            {"x": 1.4, "y": 1.4},
                            {"x": 1.4, "y": 1.45},
                            {"x": 1.6, "y": 1.45},
                            {"x": 1.6, "y": 1.4},
                        ],
                    },
                    {"id": "outside_flow", "from": "model", "to": "output", "from_side": "right", "to_side": "left"},
                ],
                "exports": ["out/grouped.svg", "out/grouped.pdf", "out/grouped.png"],
            }
            spec_path = root / "grouped.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            render = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ROOT / "scripts" / "visio.ps1"),
                    "-SpecPath",
                    str(spec_path),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(render.returncode, 0, render.stdout + render.stderr)
            quality = load_json(root / "out" / "grouped-quality.json")
            self.assertEqual(quality["group_audit"]["native_group_count"], 1)
            self.assertEqual(quality["group_audit"]["groups"][0]["member_count"], 2)
            self.assertFalse(quality["group_audit"]["issues"])
            self.assertEqual(quality["connector_visibility"]["status"], "pass")
            self.assertEqual(quality["connector_visibility"]["connector_count_rendered"], 2)
            self.assertEqual(quality["connector_visibility"]["connector_count_1d"], 2)
            self.assertEqual(len(quality["connector_visibility"]["connectors"]), 2)
            self.assertTrue(all(record["one_d"] for record in quality["connector_visibility"]["connectors"]))
            self.assertTrue(all(record["begin_glued"] and record["end_glued"] for record in quality["connector_visibility"]["connectors"]))
            self.assertEqual(quality["connector_routing"]["status"], "pass")
            self.assertEqual(quality["connector_routing"]["connector_count_inspected"], 2)
            self.assertEqual(quality["quality_dimensions"]["connection_topology"]["status"], "pass")
            for connector_record in quality["connector_visibility"]["connectors"]:
                self.assertTrue(connector_record["name_u"].startswith("connector_"), connector_record)
                self.assertIsNotNone(connector_record["z_order"], connector_record)
                self.assertIsNotNone(connector_record["bounding_box"], connector_record)

            inspector = r"""
$path = $env:VISIO_GROUP_INSPECT_PATH
$app = New-Object -ComObject Visio.Application
$app.Visible = $false
$doc = $null
$page = $null
  $group = $null
  $waypointConnector = $null
try {
  $doc = $app.Documents.Open($path)
  $page = $app.ActivePage
  for ($i = 1; $i -le $page.Shapes.Count; $i++) {
    $shape = $page.Shapes.Item($i)
    if ($shape.NameU -eq 'group_pipeline') { $group = $shape }
    if ($shape.NameU -eq 'connector_inside_flow') { $waypointConnector = $shape }
  }
  $childText = $null
  $editable = $false
  if ($null -ne $group) {
    $child = $group.Shapes.ItemU('node_input')
    $child.Text = 'Input edited'
    $childText = $child.Text
    $editable = ($childText -eq 'Input edited')
  }
  $result = [ordered]@{
    group_exists = ($null -ne $group)
    group_type = if ($null -ne $group) { [int]$group.Type } else { $null }
    member_count = if ($null -ne $group) { [int]$group.Shapes.Count } else { 0 }
    page_connect_count = [int]$page.Connects.Count
    child_editable = $editable
    waypoint_connector_glued = ($null -ne $waypointConnector -and [int]$waypointConnector.Connects.Count -ge 2)
    error = $null
  }
}
catch {
  $result = [ordered]@{
    group_exists = $false
    group_type = $null
    member_count = 0
    page_connect_count = 0
    child_editable = $false
    waypoint_connector_glued = $false
    error = $_.Exception.Message
  }
}
finally {
  if ($null -ne $doc) { try { $doc.Saved = $true; $doc.Close() } catch {} }
  if ($null -ne $app) { try { $app.Quit() } catch {} }
  foreach ($comObject in @($waypointConnector, $group, $page, $doc, $app)) {
    if ($null -ne $comObject -and [Runtime.InteropServices.Marshal]::IsComObject($comObject)) {
      try { [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($comObject) } catch {}
    }
  }
  [GC]::Collect()
  [GC]::WaitForPendingFinalizers()
}
$result | ConvertTo-Json -Compress
"""
            inspect_env = dict(os.environ)
            inspect_env["VISIO_GROUP_INSPECT_PATH"] = str(root / "out" / "grouped.vsdx")
            inspect = subprocess.run(
                ["powershell", "-NoProfile", "-Command", inspector],
                cwd=root,
                env=inspect_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            self.assertEqual(inspect.returncode, 0, inspect.stdout + inspect.stderr)
            inspected = json.loads(inspect.stdout)
            self.assertTrue(inspected["group_exists"], inspected)
            self.assertEqual(inspected["member_count"], 2, inspected)
            self.assertGreaterEqual(inspected["page_connect_count"], 2, inspected)
            self.assertTrue(inspected["child_editable"], inspected)
            self.assertTrue(inspected["waypoint_connector_glued"], inspected)

    def test_visio_e2e_group_with_image_moves_text_border_and_connector_together(self):
        """A module that owns a photo must move as one unit and survive a reopen.

        Regression for the v5.2 review finding: images were imported after the
        groups were built, so every embedded picture stayed at page root and a
        module dragged in Visio left its photos behind.  The check works in page
        coordinates on purpose -- a child shape reports local coordinates inside
        its group, which would hide exactly this defect.
        """

        require_visio_or_skip(self)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "assets"
            assets.mkdir()
            Image.new("RGB", (600, 400), "#3E7CB1").save(assets / "photo.png", dpi=(300, 300))
            spec = {
                "version": 2,
                "mode": "hybrid",
                "theme": "research-hybrid-systems",
                "output": "out/module.vsdx",
                "overwrite": True,
                "publication": {"width_mm": 160, "height_mm": 80, "target_width_mm": 160, "export_dpi": 600, "raster_extent": "page"},
                "quality": {"enabled": True, "profile": "publication", "report": "out/module-quality.json"},
                "assets": {
                    "photo": {
                        "type": "raster",
                        "path": "assets/photo.png",
                        "role": "schematic",
                        "fit": "contain",
                        "lock_aspect": True,
                        "provenance": {"source": "unit fixture", "editability": "replaceable_raster"},
                    }
                },
                "asset_instances": [
                    {"id": "module_photo", "asset": "photo", "x": 1.30, "y": 1.55, "width": 0.60, "height": 0.40,
                     "fit": "contain", "lock_aspect": True, "frame_line": "none", "layer": "background", "z_index": 1}
                ],
                "groups": [{"id": "module", "members": ["module_border", "module_label", "module_photo"], "reference_id": "ref_module"}],
                "shapes": [
                    {"id": "module_border", "kind": "rounded_rectangle", "text": "", "x": 1.30, "y": 1.55,
                     "width": 0.80, "height": 0.60, "fill": "none", "line": "#1B7F5A", "line_width": 0.72,
                     "rounding": 0.04, "allows_children": True, "group_id": "module"},
                    {"id": "module_label", "kind": "rectangle", "text": "Module", "x": 1.30, "y": 1.76,
                     "width": 0.60, "height": 0.16, "fill": "none", "line": "#FFFFFF", "group_id": "module"},
                    {"id": "outside_sink", "kind": "rounded_rectangle", "text": "Sink", "x": 3.20, "y": 1.55,
                     "width": 0.70, "height": 0.42, "fill": "#E8F3FC", "line": "#7BA9D6"},
                ],
                "connectors": [
                    {"id": "module_to_sink", "from": "module_label", "to": "outside_sink",
                     "from_side": "right", "to_side": "left", "route": "straight"},
                ],
                "exports": ["out/module.svg", "out/module.pdf", "out/module.png"],
            }
            spec_path = root / "module.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            render = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                 str(ROOT / "scripts" / "visio.ps1"), "-SpecPath", str(spec_path)],
                cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240,
            )
            self.assertEqual(render.returncode, 0, render.stdout + render.stderr)
            quality = load_json(root / "out" / "module-quality.json")
            self.assertFalse(quality["group_audit"]["issues"], quality["group_audit"]["issues"])
            self.assertEqual(quality["group_audit"]["native_group_count"], 1)
            group_record = quality["group_audit"]["groups"][0]
            self.assertIn("asset_module_photo", group_record["actual_members"], group_record)

            inspector = r"""
$path = $env:VISIO_MODULE_PATH
$delta = [double]$env:VISIO_MODULE_DELTA
$app = New-Object -ComObject Visio.Application
$app.Visible = $false
$result = [ordered]@{ status = 'error' }
$doc = $null
# Visio reports BoundingBox for a grouped child in the group's LOCAL frame, so
# the group's own page-space box is added to lift the child reading back into
# page coordinates.  Comparing local coordinates would report zero movement for
# every child no matter how far the module is dragged.
function Page-Box([object]$group, [object]$child) {
  $gl = 0.0; $gb = 0.0; $gr = 0.0; $gt = 0.0
  [void]$group.BoundingBox(1, [ref]$gl, [ref]$gb, [ref]$gr, [ref]$gt)
  $cl = 0.0; $cb = 0.0; $cr = 0.0; $ct = 0.0
  [void]$child.BoundingBox(1, [ref]$cl, [ref]$cb, [ref]$cr, [ref]$ct)
  return [ordered]@{
    left = ($gl + $cl); bottom = ($gb + $cb); right = ($gl + $cr); top = ($gb + $ct)
    pin_x = ($gl + $cl + $gl + $cr) / 2.0
  }
}
try {
  $doc = $app.Documents.Open($path)
  $page = $app.ActivePage
  $group = $null
  $connector = $null
  for ($i = 1; $i -le $page.Shapes.Count; $i++) {
    $shape = $page.Shapes.Item($i)
    if ($shape.NameU -eq 'group_module') { $group = $shape }
    if ($shape.NameU -eq 'connector_module_to_sink') { $connector = $shape }
  }
  if ($null -eq $group -or $null -eq $connector) { throw 'group or connector missing on the page' }
  $image = $group.Shapes.ItemU('asset_module_photo')
  $label = $group.Shapes.ItemU('node_module_label')
  $border = $group.Shapes.ItemU('node_module_border')
  $memberCountBefore = [int]$group.Shapes.Count
  $before = [ordered]@{
    image = Page-Box $group $image
    label = Page-Box $group $label
    border = Page-Box $group $border
    begin_x = [double]$connector.CellsU('BeginX').ResultIU
    end_x = [double]$connector.CellsU('EndX').ResultIU
    begin_glued = ($connector.CellsU('BegTrigger').ResultIU -ne 0)
    end_glued = ($connector.CellsU('EndTrigger').ResultIU -ne 0)
  }
  $pinX = $group.CellsU('PinX')
  $invariant = [System.Globalization.CultureInfo]::InvariantCulture
  $pinX.FormulaU = ($pinX.ResultIU + $delta).ToString('0.000000', $invariant) + ' in'
  $after = [ordered]@{
    image = Page-Box $group $image
    label = Page-Box $group $label
    border = Page-Box $group $border
    begin_x = [double]$connector.CellsU('BeginX').ResultIU
    end_x = [double]$connector.CellsU('EndX').ResultIU
  }
  $doc.Save()
  $doc.Close()
  $doc = $app.Documents.Open($path)
  $page = $app.ActivePage
  $group2 = $null
  $connector2 = $null
  for ($i = 1; $i -le $page.Shapes.Count; $i++) {
    $shape = $page.Shapes.Item($i)
    if ($shape.NameU -eq 'group_module') { $group2 = $shape }
    if ($shape.NameU -eq 'connector_module_to_sink') { $connector2 = $shape }
  }
  $memberNames = @()
  if ($null -ne $group2) {
    for ($i = 1; $i -le $group2.Shapes.Count; $i++) { $memberNames += [string]$group2.Shapes.Item($i).NameU }
  }
  $result = [ordered]@{
    status = 'ok'
    member_count_before = $memberCountBefore
    member_count_after = if ($null -ne $group2) { [int]$group2.Shapes.Count } else { 0 }
    members_after = $memberNames
    image_moved = ($after.image.pin_x - $before.image.pin_x)
    label_moved = ($after.label.pin_x - $before.label.pin_x)
    border_moved = ($after.border.pin_x - $before.border.pin_x)
    connector_moved_end = ($after.begin_x - $before.begin_x)
    connector_fixed_end = ($after.end_x - $before.end_x)
    begin_glued = $before.begin_glued
    end_glued = $before.end_glued
    reopen_begin_x = if ($null -ne $connector2) { [double]$connector2.CellsU('BeginX').ResultIU } else { $null }
    reopen_end_x = if ($null -ne $connector2) { [double]$connector2.CellsU('EndX').ResultIU } else { $null }
    reopen_begin_glued = if ($null -ne $connector2) { ($connector2.CellsU('BegTrigger').ResultIU -ne 0) } else { $false }
    reopen_end_glued = if ($null -ne $connector2) { ($connector2.CellsU('EndTrigger').ResultIU -ne 0) } else { $false }
    expected_begin_x = $after.begin_x
    expected_end_x = $after.end_x
  }
}
catch { $result = [ordered]@{ status = 'error'; message = $_.Exception.Message } }
finally {
  if ($null -ne $doc) { try { $doc.Close() } catch {} }
  $app.Quit()
}
$result | ConvertTo-Json -Depth 6 -Compress
"""
            inspect_env = dict(os.environ)
            inspect_env["VISIO_MODULE_PATH"] = str(root / "out" / "module.vsdx")
            inspect_env["VISIO_MODULE_DELTA"] = "0.08"
            inspect = subprocess.run(
                ["powershell", "-NoProfile", "-Command", inspector],
                cwd=root, env=inspect_env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=240,
            )
            self.assertEqual(inspect.returncode, 0, inspect.stdout + inspect.stderr)
            payload = [line for line in inspect.stdout.splitlines() if line.strip().startswith("{")]
            self.assertTrue(payload, inspect.stdout + inspect.stderr)
            inspected = json.loads(payload[-1])
            self.assertEqual(inspected["status"], "ok", inspected)
            tolerance = 0.005
            for member in ("image_moved", "label_moved", "border_moved", "connector_moved_end"):
                self.assertAlmostEqual(inspected[member], 0.08, delta=tolerance,
                                       msg=f"{member} did not follow the module: {inspected}")
            self.assertAlmostEqual(inspected["connector_fixed_end"], 0.0, delta=tolerance, msg=inspected)
            self.assertTrue(inspected["begin_glued"], inspected)
            self.assertTrue(inspected["end_glued"], inspected)
            self.assertEqual(inspected["member_count_before"], 3, inspected)
            self.assertEqual(inspected["member_count_after"], 3, inspected)
            self.assertIn("asset_module_photo", inspected["members_after"], inspected)
            self.assertTrue(inspected["reopen_begin_glued"], inspected)
            self.assertTrue(inspected["reopen_end_glued"], inspected)
            self.assertAlmostEqual(inspected["reopen_begin_x"], inspected["expected_begin_x"],
                                   delta=tolerance, msg=inspected)
            self.assertAlmostEqual(inspected["reopen_end_x"], inspected["expected_end_x"],
                                   delta=tolerance, msg=inspected)


    def test_tensor_junction_named_ports_and_rotation_3d_compile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = {
                "version": 2,
                "mode": "native",
                "output": "out/fixture.vsdx",
                "overwrite": True,
                "page": {"width": 8.0, "height": 4.0},
                "components": [
                    {
                        "id": "tensor",
                        "type": "tensor",
                        "x": 1.5,
                        "y": 2.0,
                        "width": 1.0,
                        "height": 1.0,
                        "rows": 3,
                        "cols": 4,
                        "depth_layers": 3,
                        "depth_dx": 0.22,
                        "depth_dy": 0.16,
                        "highlights": [{"row": 0, "col": 1}],
                    },
                    {"id": "split", "type": "junction", "x": 3.2, "y": 2.0},
                    {
                        "id": "sheet",
                        "type": "sheet_3d",
                        "x": 5.0,
                        "y": 2.0,
                        "width": 0.7,
                        "height": 1.1,
                        "rotation_3d": {
                            "x_deg": 315,
                            "y_deg": 35,
                            "z_deg": 0,
                            "type": 1,
                            "keep_text_flat": True,
                        },
                    },
                ],
                "connectors": [
                    {
                        "id": "tensor_split",
                        "from": "tensor",
                        "to": "split",
                        "from_port": "right",
                        "to_port": "common",
                        "route": "straight",
                    },
                    {
                        "id": "split_sheet",
                        "from": "split",
                        "to": "sheet",
                        "from_port": "common",
                        "to_port": "left",
                        "route": "straight",
                        "con_fixed_code": 2,
                    },
                ],
            }
            path = root / "fixture.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            result = compile_spec(path)
            compiled = load_json(Path(result["compiled_spec"]))
            shapes = {shape["id"]: shape for shape in compiled["shapes"]}
            connectors = {connector["id"]: connector for connector in compiled["connectors"]}
            self.assertIn("tensor_front_r0_c1", shapes)
            self.assertEqual(shapes["tensor_front_r0_c1"]["fill"], "#F59E9E")
            self.assertEqual(shapes["tensor"]["ports"]["right"], {"x": 1.0, "y": 0.5})
            self.assertEqual(connectors["tensor_split"]["from_anchor"], {"x": 1.0, "y": 0.5})
            self.assertEqual(connectors["tensor_split"]["to_anchor"], {"x": 0.5, "y": 0.5})
            self.assertEqual(shapes["sheet"]["rotation_3d"]["x_deg"], 315.0)
            self.assertEqual(shapes["sheet"]["rotation_3d"]["y_deg"], 35.0)
            self.assertNotEqual(shapes["sheet"]["ports"]["left"], {"x": 0.0, "y": 0.5})
            for coordinate in ("x", "y"):
                self.assertAlmostEqual(
                    connectors["split_sheet"]["to_anchor"][coordinate],
                    shapes["sheet"]["ports"]["left"][coordinate],
                    places=5,
                )
            self.assertIn("projection_3d", shapes["sheet"])
            self.assertIn("tensor_top_c0", shapes)
            self.assertIn("tensor_side_r0", shapes)
            groups = {group["id"]: group for group in compiled["_groups"]}
            self.assertIn("tensor__group", groups)
            self.assertIn("tensor", groups["tensor__group"]["members"])

    def test_adjacent_tensor_channels_form_one_contiguous_volume(self):
        component = {
            "id": "channels",
            "type": "tensor",
            "x": 2.0,
            "y": 2.0,
            "width": 1.2,
            "height": 0.8,
            "rows": 1,
            "cols": 1,
            "depth_layers": 4,
            "channel_layout": "adjacent",
            "channel_fills": ["#8FC2FA", "#F17D84", "#F7D77F", "#8CCB7C"],
            "show_faces": True,
        }
        shapes = publication._tensor_component_shapes(component)
        ids = {shape["id"] for shape in shapes}
        self.assertTrue({f"channels_channel_{index}" for index in range(4)} <= ids)
        self.assertTrue({f"channels_channel_top_{index}" for index in range(4)} <= ids)
        self.assertIn("channels_channel_side", ids)
        self.assertFalse(any("layer_" in shape_id for shape_id in ids))

    def test_svg_adapter_projects_original_rectangle_and_its_stroke(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            svg = root / "fixture.svg"
            svg.write_text(
                """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 360">
  <g transform="translate(100,-10)"><title>node_sheet</title>
    <rect x="0" y="100" width="72" height="108" class="s" stroke-width="2"/>
    <text x="20" y="160">sheet</text>
  </g>
</svg>""",
                encoding="utf-8",
            )
            state = {
                "shapes": [
                    {
                        "id": "sheet",
                        "width": 1.0,
                        "height": 1.5,
                        "rotation_3d": {"x_deg": 315, "y_deg": 35, "z_deg": 0, "type": 1},
                    }
                ]
            }
            audit = publication.adapt_native_3d_svg(svg, state, root / "audit.json")
            self.assertEqual(audit["status"], "pass")
            rect = next(element for element in ET.parse(svg).iter() if element.tag.endswith("rect"))
            self.assertEqual(rect.attrib["stroke-width"], "2")
            self.assertEqual(rect.attrib["data-visio-native-3d-adapter"], "analytic-r5-stroke-projected")
            matrix = publication._svg_transform_matrix(rect.attrib["transform"])
            base_points = [(0, 100), (72, 100), (72, 208), (0, 208)]
            points = audit["shapes"][0]["svg_points"]
            for source, expected in zip(base_points, points):
                actual = publication._svg_apply_matrix(matrix, source)
                self.assertLess(max(abs(actual[axis] - expected[axis]) for axis in (0, 1)), 1e-5)
            # A native stroke normal to the horizontal edge follows the same
            # matrix.  Merely moving four vertices leaves this width at 2.
            transformed_normal = (matrix[2], matrix[3])
            self.assertLess(sum(value * value for value in transformed_normal), 1.0)
            self.assertGreater(len({round(point[1], 3) for point in points}), 2)
            self.assertNotAlmostEqual(points[0][1], points[1][1], places=3)
            second = publication.adapt_native_3d_svg(svg, state)
            self.assertEqual(second["status"], "pass")
            self.assertEqual(second["shape_count_native_vector_verified"], 1)

    def test_old_edited_bypass_transform_is_detected_as_nonorthogonal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            svg = root / "old-after-edit.svg"
            svg.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 360">
<g transform="translate(78.0754,-34.5503) rotate(1.68311)">
<title>connector_bypass_to_target</title>
<path d="M0 304.9 L3.39 345.82 L202.94 331.46 L200.74 304.9 L200.74 304.9"/>
</g></svg>""",
                encoding="utf-8",
            )
            compiled = {
                "page": {"width": 10.0, "height": 5.0},
                "connectors": [{"id": "bypass_to_target"}],
            }
            routes = publication.extract_svg_connector_geometry(svg, compiled)
            points = routes["bypass_to_target"]
            deviations = [min(abs(b[0] - a[0]), abs(b[1] - a[1])) for a, b in zip(points, points[1:])]
            self.assertTrue(any(value > 0.1 / 25.4 for value in deviations), deviations)

    def test_actual_svg_connector_terminal_duplicates_are_rewritten_idempotently(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            svg = root / "connectors.svg"
            svg.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
<g transform="translate(5,7) rotate(10)"><title>connector_horizontal</title>
<path marker-end="url(#m)" d="M 0 10 L 80 10 L 80 10"/></g>
<g><title>connector_vertical</title><path d="M 120 5 V 90 V 90"/></g>
<g><title>connector_normal</title><path d="M 10 60 H 70 V 80"/></g>
</svg>""",
                encoding="utf-8",
            )
            first = publication.normalize_svg_connector_paths(
                svg, ["horizontal", "vertical", "normal"], root / "audit.json"
            )
            self.assertEqual(first["status"], "pass")
            self.assertEqual(first["terminal_duplicate_count_removed"], 2)
            self.assertEqual(first["modified_count"], 2)
            self.assertTrue(all(any(abs(value) > 1e-8 for value in item["final_tangent"])
                                for item in first["records"]))
            after_first = svg.read_bytes()
            second = publication.normalize_svg_connector_paths(svg, ["horizontal", "vertical", "normal"])
            self.assertEqual(second["terminal_duplicate_count_removed"], 0)
            self.assertEqual(svg.read_bytes(), after_first)

    def test_svg_arrow_entry_rejects_real_nonzero_terminal_stub(self):
        with tempfile.TemporaryDirectory() as directory:
            svg = Path(directory) / "r8-stub.svg"
            svg.write_text(
                '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 500">
<g transform="translate(820.094,6.66241) rotate(77.5784)">
<title>connector_kernel_blue_to_concat</title>
<path marker-end="url(#arrow)" d="M 0 352.49 L 3.72 335.6 L 85.09 353.52 L 85.32 352.49"/>
</g></svg>''',
                encoding="utf-8",
            )
            result = publication.normalize_svg_connector_paths(svg, [{
                "id": "kernel_blue_to_concat", "to_side": "top",
                "enforce_port_entry_direction": True,
            }])
            self.assertEqual(result["status"], "fail")
            record = result["records"][0]
            self.assertEqual(record["reason"], "target-port-entry-direction")
            self.assertGreater(record["terminal_direction_error_degrees"], 89)
            self.assertEqual(record["marker_end"], "url(#arrow)")

    def test_svg_arrow_entry_uses_nested_and_path_transforms_without_deleting_corner(self):
        with tempfile.TemporaryDirectory() as directory:
            svg = Path(directory) / "nested.svg"
            svg.write_text(
                '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200">
<g transform="translate(5,7)"><g transform="rotate(30)">
<g><title>connector_corner</title>
<path transform="rotate(60)" marker-end="url(#arrow)" d="M 0 0 L 0 20 L 20 20"/>
</g></g></g></svg>''',
                encoding="utf-8",
            )
            definition = [{"id": "corner", "to_side": "top", "enforce_port_entry_direction": True}]
            first = publication.normalize_svg_connector_paths(svg, definition)
            self.assertEqual(first["status"], "pass")
            self.assertEqual(first["modified_count"], 0)
            self.assertLess(first["records"][0]["terminal_direction_error_degrees"], 0.001)
            self.assertIn('L 0 20 L 20 20', svg.read_text(encoding="utf-8"))
            saved = svg.read_bytes()
            self.assertEqual(publication.normalize_svg_connector_paths(svg, definition)["status"], "pass")
            self.assertEqual(svg.read_bytes(), saved)

    def test_visio_lend4_marker_tip_anchors_at_actual_glued_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            svg = Path(directory) / "marker.svg"
            svg.write_text('''<svg xmlns="http://www.w3.org/2000/svg" xmlns:v="http://schemas.microsoft.com/visio/2003/SVGExtensions/" width="1.388889in" height="1.388889in" viewBox="0 0 100 100">
<style>.st68 {marker-end:url(#visio_arrow);stroke:#0a477e;stroke-width:1.5}</style>
<defs><g id="lend4"><path d="M 2 1 L 0 0 L 2 -1 L 2 1"/></g>
<marker id="visio_arrow" v:arrowType="4" refX="-5.12" markerUnits="strokeWidth" orient="auto"><use href="#lend4" transform="scale(-2.68,-2.68)"/></marker>
<marker id="other" v:arrowType="5" refX="-4"><path d="M 0 0 L 2 1"/></marker></defs>
<g><title>connector_in</title><path class="st68" d="M 50 0 L 50 50"/></g>
<g><title>connector_normal</title><path class="st68" d="M 10 0 L 30 0"/></g>
<g><title>connector_setback</title><path class="st68" d="M 80 0 L 80 40"/></g></svg>''', encoding="utf-8")
            definitions = [{"id": "in", "to_side": "top", "end_x": 0.6944445, "end_y": 0.6944445},
                           {"id": "normal", "end_x": 0.5, "end_y": 1.388889},
                           {"id": "setback", "to_side": "top", "enforce_port_entry_direction": True,
                            "end_x": 1.111111, "end_y": 0.6944445}]
            first = publication.normalize_svg_connector_paths(svg, definitions)
            self.assertEqual(first["status"], "pass")
            self.assertEqual(len(first["marker_tip_corrections"]), 1)
            records = {record["id"]: record for record in first["records"]}
            self.assertLess(records["in"]["saved_vsdx_end_delta_mm"], 0.05)
            self.assertGreater(records["normal"]["saved_vsdx_end_delta_mm"], 1.0)
            self.assertGreater(records["setback"]["saved_vsdx_end_delta_mm"], 1.0)
            self.assertLess(records["setback"]["terminal_direction_error_degrees"], 0.001)
            tree = ET.parse(svg)
            markers = {node.attrib["id"]: node for node in tree.iter() if node.tag.endswith("marker")}
            self.assertEqual(markers["visio_arrow"].attrib["refX"], "-5.12")
            self.assertEqual(markers["visio_arrow-port-tip"].attrib["refX"], "0")
            self.assertEqual(markers["other"].attrib["refX"], "-4")
            paths = {next(child.text for child in group if child.tag.endswith("title")):
                     next(child for child in group if child.tag.endswith("path"))
                     for group in tree.iter() if any(child.tag.endswith("title") for child in group)}
            self.assertIn("url(#visio_arrow-port-tip)", paths["connector_in"].attrib["style"])
            self.assertNotIn("style", paths["connector_normal"].attrib)
            self.assertNotIn("style", paths["connector_setback"].attrib)
            saved = svg.read_bytes()
            self.assertEqual(publication.normalize_svg_connector_paths(svg, definitions)["marker_tip_corrections"], [])
            self.assertEqual(svg.read_bytes(), saved)

    def test_parallel_projection_basis_is_continuous_near_35_degrees(self):
        def corners(y_deg: float, perspective: float = 0.0):
            return publication._sheet_3d_projection_record(
                {
                    "id": "probe",
                    "x": 2.0,
                    "y": 2.0,
                    "width": 1.0,
                    "height": 1.5,
                    "rotation_3d": {
                        "x_deg": 315,
                        "y_deg": y_deg,
                        "z_deg": 0,
                        "perspective_deg": perspective,
                        "type": 1,
                    },
                }
            )["corners"]

        before, at, after = corners(34.99), corners(35.0), corners(35.01)
        for first, second in ((before, at), (at, after)):
            movement_mm = max(
                ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5 * 25.4
                for a, b in zip(first, second)
            )
            self.assertLess(movement_mm, 0.05)
        self.assertNotEqual(before, after)

    def test_projected_ports_use_current_size_and_equivalent_angles(self):
        shape = {
            "id": "sheet", "kind": "rectangle", "width": 0.62, "height": 0.96,
            "rotation_3d": {"x_deg": -45, "y_deg": 35, "z_deg": 0, "type": 1},
        }
        original = publication._sheet_3d_projected_ports_numeric(shape)
        equivalent = publication._sheet_3d_projected_ports_numeric({
            **shape, "rotation_3d": {**shape["rotation_3d"], "x_deg": 315}
        })
        self.assertEqual(original, equivalent)
        wider = publication._sheet_3d_projected_ports_numeric({**shape, "width": 0.62 * 1.2})
        self.assertNotEqual(original["left"]["y"], wider["left"]["y"])
        formula = publication._sheet_3d_projected_ports(shape)["left"]["y_formula"]
        self.assertIn("Width", formula)
        self.assertIn("Height", formula)
        self.assertIn("RotationXAngle", formula)
        self.assertIn("RotationYAngle", formula)

    def test_saved_vsdx_readback_replaces_stale_projection_and_port_state(self):
        with tempfile.TemporaryDirectory() as directory:
            vsdx = Path(directory) / "edited.vsdx"
            cells = {
                "PinX": 2.25, "PinY": 3.5, "Width": 1.2, "Height": 0.8,
                "LocPinX": 0.6, "LocPinY": 0.4, "LineWeight": 0.01,
                "Angle": 0, "RotationXAngle": -0.5, "RotationYAngle": 0.7,
                "RotationZAngle": 0, "RotationType": 1, "KeepTextFlat": 1,
            }
            cell_xml = "".join(f'<Cell N="{name}" V="{value}"/>' for name, value in cells.items())
            page = (f'<PageContents xmlns="http://schemas.microsoft.com/office/visio/2012/main">'
                    f'<Shapes><Shape ID="1" NameU="node_sheet">{cell_xml}'
                    f'<Section N="Connection"><Row N="left">'
                    f'<Cell N="X" V="0.1" F="Width*0.1"/>'
                    f'<Cell N="Y" V="0.4" F="Height/2"/>'
                    f'</Row></Section></Shape>'
                    f'<Shape ID="2" NameU="connector_link">'
                    f'<Cell N="EndX" V="2.5"/><Cell N="EndY" V="3.25"/>'
                    f'</Shape></Shapes></PageContents>')
            with ZipFile(vsdx, "w") as archive:
                archive.writestr("visio/pages/page1.xml", page)
            stale = {"source_vsdx": str(vsdx), "connectors": [{"id": "link"}], "shapes": [{
                "id": "sheet", "width": 0.5, "rotation_3d": {"y_deg": 20},
            }]}
            current = publication.read_final_native_3d_state(stale)
            shape = current["shapes"][0]
            self.assertEqual(current["source"], "saved-vsdx-xml-readback")
            self.assertEqual(current["source_vsdx_sha256"], sha256_file(vsdx))
            self.assertEqual(shape["width"], 1.2)
            self.assertAlmostEqual(shape["rotation_3d"]["y_deg"], 40.10704566)
            self.assertEqual(shape["rotation_3d"]["perspective_deg"], 0.0)
            self.assertEqual(shape["ports"]["left"]["x_formula"], "Width*0.1")
            self.assertEqual(current["connectors"][0]["end_x"], 2.5)
            self.assertEqual(current["connectors"][0]["end_y"], 3.25)

    def test_parallelogram_svg_is_projected_and_not_accepted_by_element_type(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            svg = root / "parallelogram.svg"
            svg.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
<g transform="translate(20,-5)"><title>node_sheet</title>
<path class="sheet" d="M 10 20 L 90 20 L 80 70 L 0 70 L 10 20 Z"/></g>
</svg>""",
                encoding="utf-8",
            )
            state = {"shapes": [{"id": "sheet", "kind": "parallelogram", "width": 1.0,
                                  "height": 0.6, "rotation_3d": {"x_deg": 326, "y_deg": 24,
                                  "z_deg": 0, "perspective_deg": 24, "type": 1}}]}
            audit = publication.adapt_native_3d_svg(svg, state)
            self.assertEqual(audit["status"], "pass")
            self.assertEqual(audit["shapes"][0]["status"], "adapted")
            self.assertGreater(audit["shapes"][0]["max_projection_delta_svg_units"], 0.01)
            path = next(element for element in ET.parse(svg).iter() if element.tag.endswith("path"))
            self.assertEqual(path.attrib["data-visio-native-3d-adapter"], "analytic-r5-stroke-projected")
            self.assertEqual(path.attrib["d"], "M 10 20 L 90 20 L 80 70 L 0 70 L 10 20 Z")

    def test_tensor_padding_masks_cover_adjacent_front_edges_and_visible_faces(self):
        component = {
            "id": "padded",
            "type": "tensor",
            "x": 2.0,
            "y": 2.0,
            "width": 1.0,
            "height": 1.0,
            "rows": 5,
            "cols": 5,
            "highlights": [{"row": 0, "col": col} for col in range(5)]
            + [{"row": row, "col": 0} for row in range(1, 5)],
            "top_highlights": list(range(5)),
            "side_highlights": [0],
            "highlight_fill": "#8FC2FA",
            "text": "1 x 3",
            "label_inside": True,
        }
        shapes = {shape["id"]: shape for shape in publication._tensor_component_shapes(component)}
        self.assertEqual(shapes["padded_front_r0_c4"]["fill"], "#8FC2FA")
        self.assertEqual(shapes["padded_front_r4_c0"]["fill"], "#8FC2FA")
        self.assertEqual(shapes["padded_top_c3"]["fill"], "#8FC2FA")
        self.assertEqual(shapes["padded_side_r0"]["fill"], "#8FC2FA")
        self.assertAlmostEqual(shapes["padded_label"]["y"], 2.0)

    def test_tensor_depth_masks_keep_neutral_front_strip_and_rear_color_band(self):
        component = {
            "id": "padded_red", "type": "tensor", "x": 2.0, "y": 2.0,
            "width": 1.0, "height": 1.0, "rows": 5, "cols": 5,
            "depth_cells": 2,
            "highlights": [{"row": row, "col": 0} for row in range(5)]
            + [{"row": 4, "col": col} for col in range(1, 5)],
            "top_highlight_cells": [{"depth": 0, "col": 0}]
            + [{"depth": 1, "col": col} for col in range(5)],
            "side_highlight_cells": [{"row": 0, "depth": 1},
                                     {"row": 4, "depth": 0}, {"row": 4, "depth": 1}],
            "top_fill": "#eeeeee", "side_fill": "#dddddd",
            "highlight_fill": "#ff7777",
        }
        shapes = {shape["id"]: shape for shape in publication._tensor_component_shapes(component)}
        self.assertEqual(shapes["padded_red_top_d1_c3"]["fill"], "#ff7777")
        self.assertEqual(shapes["padded_red_top_d0_c3"]["fill"], "#eeeeee")
        self.assertEqual(shapes["padded_red_side_r0_d1"]["fill"], "#ff7777")
        self.assertEqual(shapes["padded_red_side_r0_d0"]["fill"], "#dddddd")
        front_top = shapes["padded_red_top_d0_c3"]["points"]
        rear_top = shapes["padded_red_top_d1_c3"]["points"]
        self.assertEqual(front_top[2], rear_top[1])
        self.assertEqual(front_top[3], rear_top[0])

    def test_inside_tensor_labels_cover_only_front_grid_text_region(self):
        for component_id, rows, cols, label_width in (
            ("kernel", 1, 3, 0.38), ("pool", 2, 2, 0.40),
        ):
            with self.subTest(component_id=component_id):
                component = {
                    "id": component_id, "type": "tensor", "x": 2.0, "y": 3.0,
                    "width": 0.82, "height": 0.46, "rows": rows, "cols": cols,
                    "front_fill": "#93C5FD", "text": "1×3" if rows == 1 else "2×2",
                    "label_inside": True, "label_fill": "#93C5FD",
                    "label_width": label_width, "label_height": 0.20,
                    "font_family": "Times New Roman", "font_size": 10,
                }
                shapes = publication._tensor_component_shapes(component)
                label = next(item for item in shapes if item["id"] == component_id + "_label")
                front_indices = [index for index, item in enumerate(shapes)
                                 if item["id"].startswith(component_id + "_front_")]
                self.assertGreater(shapes.index(label), max(front_indices))
                self.assertEqual(label["fill"], component["front_fill"])
                self.assertEqual(label["font_family"], "Times New Roman")
                self.assertEqual(label["font_size"], 10)
                self.assertAlmostEqual(label["x"], component["x"])
                self.assertAlmostEqual(label["y"], component["y"])
                self.assertLess(label["width"], component["width"])
                self.assertLess(label["height"], component["height"])
                self.assertGreaterEqual(label["x"]-label["width"]/2,
                                        component["x"]-component["width"]/2)
                self.assertLessEqual(label["x"]+label["width"]/2,
                                     component["x"]+component["width"]/2)

    def test_explicit_orthogonal_channel_uses_endpoint_driven_shapesheet_bends(self):
        # Exercise the actual channel writer against a minimal ShapeSheet surface.
        script = ROOT / "scripts" / "visio.ps1"
        ps = """
        . $env:VISIO_TEST_SCRIPT
        $shape = [pscustomobject]@{ cells = @{} }
        $shape | Add-Member ScriptMethod CellExistsU { return 1 }
        $shape | Add-Member ScriptMethod CellsU {
            param($name)
            $this.cells[$name] = [pscustomobject]@{FormulaU = ''}
            return $this.cells[$name]
        }
        Apply-ExplicitOrthogonalChannelFormula $shape @{id='c';waypoints=@(@{x=1;y=2.5},@{x=3;y=2.5})}
        $shape.cells | ConvertTo-Json -Compress
        """
        result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                                env=dict(os.environ, VISIO_TEST_SCRIPT=str(script)), capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        cells = json.loads(result.stdout)
        self.assertEqual(cells["ShapeRouteStyle"]["FormulaU"], "1")
        self.assertEqual(cells["ConFixedCode"]["FormulaU"], "2")
        formula = cells["Geometry1.A2"]["FormulaU"]
        self.assertIn("(2.5 in)-BeginY", formula)
        self.assertIn("(2.5 in)-EndY", formula)
        self.assertIn("Height*Width", formula)


if __name__ == "__main__":
    unittest.main()
