"""Public contracts relied on by an agent running a skill in a fresh workspace."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import visio_publication as api
from test_publication_v2 import require_visio_or_skip


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = self.root / "figure.json"

    def write_spec(self, **values):
        data = {
            "version": 2,
            "output": "out/figure.vsdx",
            "page": {"width": 6, "height": 3},
            "shapes": [
                {"id": "n", "kind": "rectangle", "x": 3, "y": 1.5, "width": 4, "height": 2, "text": "Input"}
            ],
        }
        data.update(values)
        api.write_json(self.spec, data)

    def test_inferred_hybrid_cannot_skip_publication_checks(self):
        self.write_spec(
            assets={"a": {"path": "missing.png"}}, quality={"enabled": False, "min_font_size_pt": 2}
        )
        result = api.compile_spec(self.spec)
        compiled = api.load_json(Path(result["compiled_spec"]))
        self.assertEqual(result["mode"], "hybrid")
        self.assertEqual(result["quality_policy"]["profile"], "publication")
        self.assertTrue(compiled["quality"]["enabled"])
        self.assertGreaterEqual(compiled["quality"]["min_font_size_pt"], 8)

    def validate(self, *args):
        return self.invoke("-ValidateOnly", *args)

    def invoke(self, *args):
        return subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ROOT / "scripts/visio.ps1"),
                "-SpecPath",
                str(self.spec),
                *args,
            ],
            env=dict(os.environ, PYTHON=sys.executable),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=150,
        )

    def test_invalid_asset_fails_validation_without_visio(self):
        self.write_spec(mode="hybrid", assets={"a": {"path": "missing.png"}})
        proc = self.validate()
        self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout[:300])
        result = json.loads(proc.stdout)
        self.assertEqual(result["status"], "fail")
        self.assertIn("asset-missing", {issue["code"] for issue in result["quality"]["issues"]})
        self.assertFalse((self.root / "out/figure.vsdx").exists())
        self.assertEqual(api.load_json(Path(result["runtime_manifest"]))["status"], "failed")

    def test_publication_pdf_review_uses_converted_file_and_rejects_stale_bytes(self):
        from publication_pdf import fingerprint

        paths = [self.root / ("figure." + ext) for ext in ("svg", "pdf", "png", "vsdx")]
        svg, native, _, vsdx = paths
        candidate = self.root / "figure-publication.pdf"
        for path in paths + [candidate]:
            path.write_bytes(path.name.encode())
        compiled = {
            "output": str(vsdx),
            "_mode": "native",
            "_quality_policy": {"profile": "publication"},
            "_visual_review_path": str(self.root / "review.json"),
        }
        report = {
            "status": "technical_pass",
            "source_svg": fingerprint(svg),
            "source_vsdx": fingerprint(vsdx),
            "native_pdf": fingerprint(native),
            "publication_pdf": fingerprint(candidate),
        }

        def audit():
            return api.finalize_quality(
                {"publication_pdf": report, "issues": []}, compiled, None, list(map(str, paths[:3]))
            )

        result = audit()
        review = {r["role"]: r for r in result["visual_review"]["artifacts"]}
        self.assertEqual(review["pdf"]["path"], candidate.name)
        self.assertEqual(result["status"], "visual_review_required")
        candidate.write_bytes(b"changed")
        self.assertEqual(audit()["status"], "fail")

    def test_refused_overwrite_keeps_previous_evidence(self):
        self.write_spec()
        first = self.validate()
        self.assertEqual(first.returncode, 0, first.stderr)
        out = self.root / "out"
        (out / "figure.vsdx").write_bytes(b"user work")
        before = {f.name: f.read_bytes() for f in out.iterdir()}
        self.write_spec(shapes=[{"id": "changed", "kind": "ellipse", "width": 1, "height": 1, "x": 1, "y": 1}])
        self.assertNotEqual(self.validate().returncode, 0)
        self.assertFalse([f.name for f in out.iterdir() if before.get(f.name) != f.read_bytes()])

    def test_summary_is_one_json_object_and_names_next_step(self):
        self.write_spec(quality={"enabled": True})
        valid = self.validate("-Summary")
        self.assertEqual(valid.returncode, 0, valid.stderr)
        result = json.loads(valid.stdout)
        self.assertEqual(result["status"], "valid")
        self.assertEqual(result["next_step"], "render")
        self.assertLess(len(valid.stdout), 4096)
        self.write_spec(mode="hybrid", assets={"a": {"path": "missing.png"}})
        failed = self.validate("-Summary")
        self.assertEqual(failed.returncode, 2)
        result = json.loads(failed.stdout)
        self.assertIn("asset-missing", result["issue_codes"])
        self.assertEqual(result["next_step"], "fix_issues")
        self.assertTrue(Path(result["asset_audit"]).is_file())

    def test_protected_inputs_and_ambiguous_output_settings(self):
        for options in (
            {"overwrite": "false"},
            {"mode": "referance"},
            {"overwrite": True, "quality": {"enabled": True, "report": "figure.json"}},
            {"overwrite": True, "exports": ["figure.svg", "figure.svg"]},
            {"overwrite": True, "reference_structure": "out/figure-compiled-v1.json"},
        ):
            with self.subTest(options=options):
                self.write_spec(**options)
                original = self.spec.read_bytes()
                with self.assertRaises(api.SpecError):
                    api.compile_spec(self.spec)
                self.assertEqual(self.spec.read_bytes(), original)
                self.assertFalse((self.root / "out").exists())

    def test_visio_e2e_bundled_example_review_and_short_pdf(self):
        require_visio_or_skip(self)
        self.spec = self.root / "示例 folder" / "绘图.json"
        api.write_json(self.spec, api.load_json(ROOT / "assets/examples/pipeline.json"))
        proc = self.invoke("-Summary", "-PublicationPdf")
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout[:550])
        summary = json.loads(proc.stdout)
        self.assertEqual(summary["next_step"], "independent_review")
        self.assertEqual(summary["quality_status"], "visual_review_required")
        review = api.load_json(Path(summary["visual_review"]))
        self.assertFalse(review["confirmed"])
        pdf = Path(summary["publication_pdf"])
        artifact = next(item for item in review["artifacts"] if item["role"] == "pdf")
        self.assertEqual(artifact["path"], pdf.name)
        self.assertEqual(artifact["sha256"], api.sha256_file(pdf))
        report = api.load_json(Path(summary["quality_report"]))
        self.assertEqual(report["connector_visibility"]["status"], "pass")
        self.assertEqual(report["connector_routing"]["status"], "pass")
        inspection = report["publication_pdf"]["inspection"]
        self.assertIn("Validate records", "".join(inspection["text"]))
        self.assertEqual(inspection["page_count"], 1)
        for actual, expected in zip(inspection["pages"][0]["page_mm"], (180, 45)):
            self.assertAlmostEqual(actual, expected, places=5)

    def test_publication_requires_fresh_evidence(self):
        from PIL import Image
        from test_publication_v2 import write_review

        self.write_spec(
            quality={"profile": "publication"}, exports=["out/figure.svg", "out/figure.pdf", "out/figure.png"]
        )
        compiled = api.load_json(Path(api.compile_spec(self.spec)["compiled_spec"]))
        figures = [Path(compiled["output"]), *(Path(p) for p in compiled["exports"])]
        for path in figures[:-1]:
            path.write_bytes(b"fixture")
        Image.new("RGB", (20, 12)).save(figures[-1])
        review = Path(compiled["_visual_review_path"])
        write_review(review, figures)
        self.assertEqual(
            api.finalize_quality({}, compiled, None, compiled["exports"])["status"], "publication_pass"
        )
        self.assertNotEqual(api.finalize_quality({}, compiled, None, [])["status"], "publication_pass")
        review.write_text("[]", encoding="utf-8")
        result = api.finalize_quality({}, compiled, None, compiled["exports"])
        self.assertFalse(result["visual_review"]["valid"])
        self.assertEqual(review.read_text(encoding="utf-8"), "[]")
