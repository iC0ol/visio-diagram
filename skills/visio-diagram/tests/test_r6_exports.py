import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from publication_pdf import export, inspect_pdf
from svg_marker_audit import audit


class MarkerTests(unittest.TestCase):
    def synthetic(
        self,
        path_b,
        *,
        bfrom="other",
        bto="else",
        marker='<path d="M -5 -1 L 0 0 L -5 1 Z" fill="black" stroke="none"/>',
        extra="",
    ):
        source = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><style>.arrow{{marker-end:url(#tip);stroke:black;stroke-width:1}}</style><defs><marker id="tip" refX="0" refY="0" orient="auto" markerUnits="userSpaceOnUse" overflow="visible">{marker}</marker></defs><g transform="translate(0 0)"><g><title>connector_a</title><path d="M 0 50 L 50 50" class="arrow" {extra}/></g><g><title>connector_b</title><path d="{path_b}" stroke="black" stroke-width="1"/></g></g></svg>'''
        spec = {
            "page": {"width": 100 / 25.4, "height": 100 / 25.4},
            "connectors": [
                {"id": "a", "from": "source", "to": "target"},
                {"id": "b", "from": bfrom, "to": bto},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "case.svg"
            p.write_text(source)
            return audit(p, spec)

    def test_shared_source_does_not_hide_remote_arrow_collision(self):
        r = self.synthetic("M 0 50 L 48 10 L 48 90", bfrom="source")
        self.assertTrue(
            any(x["decision"] == "unexplained_overlap" and x["segment"] == 1 for x in r["findings"])
        )

    def test_legitimate_endpoint_contact_is_local(self):
        r = self.synthetic("M 50 50 L 80 50", bfrom="target")
        self.assertEqual(r["issues"], [])
        self.assertEqual(r["findings"][0]["exception"]["type"], "local_shared_endpoint")

    def test_visible_stroke_hits_even_without_centerline_interior(self):
        r = self.synthetic("M 44 51.2 L 46 51.2")
        self.assertTrue(r["issues"])
        self.assertEqual(r["findings"][0]["centerline_interior_length_mm"], 0)

    def test_unsupported_marker_fails_closed(self):
        r = self.synthetic("M 80 0 L 80 100", marker='<circle r="2"/>')
        self.assertEqual(r["issues"][0]["code"], "connector-marker-unsupported")

    def test_path_transform_is_applied(self):
        r = self.synthetic("M 58 40 L 58 60", extra='transform="translate(10 0)"')
        self.assertTrue(r["issues"])
        self.assertAlmostEqual(r["markers"][0]["path_transform"][4], 10 / 25.4)


class PublicationPdfTests(unittest.TestCase):
    def files(self, tmp):
        p = Path(tmp)
        svg = p / "source.svg"
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="180mm" height="90mm" viewBox="0 0 180 90"><path d="M10 10 L170 10 L170 80 L10 80 Z" fill="#eee" stroke="black"/><text x="20" y="45" font-size="10">Vector PDF test</text></svg>'
        )
        vsdx = p / "source.vsdx"
        vsdx.write_bytes(b"source-binding-unit-fixture")
        native = p / "source.pdf"
        native.write_bytes(b"native-diagnostic-binding-fixture")
        return svg, vsdx, native, p / "source-publication.pdf"

    def test_native_pdf_cannot_be_relabelled(self):
        with tempfile.TemporaryDirectory() as t:
            s, v, n, o = self.files(t)
            with self.assertRaises(ValueError):
                export(s, v, n, n, 180, 90)
            self.assertEqual(n.read_bytes(), b"native-diagnostic-binding-fixture")

    def test_missing_converter_records_failure(self):
        with tempfile.TemporaryDirectory() as t:
            s, v, n, o = self.files(t)
            with self.assertRaises(FileNotFoundError):
                export(s, v, n, o, 180, 90, edge=str(Path(t) / "missing.exe"))
            self.assertFalse(o.exists())
            self.assertEqual(json.loads(o.with_suffix(".export.json").read_text())["status"], "fail")

    def test_failed_rebuild_cannot_reuse_old_publication_pdf(self):
        with tempfile.TemporaryDirectory() as t:
            s, v, n, o = self.files(t)
            o.write_bytes(b"old-pdf")
            s.write_text(s.read_text().replace("Vector PDF test", "Changed final SVG"))
            with self.assertRaises(FileNotFoundError):
                export(s, v, n, o, 180, 90, edge=str(Path(t) / "missing.exe"), overwrite=True)
            self.assertFalse(o.exists())
            self.assertTrue(list(Path(t).rglob("previous-source-publication.pdf")))

    def test_wrong_target_aspect_fails_before_print(self):
        with tempfile.TemporaryDirectory() as t:
            s, v, n, o = self.files(t)
            with self.assertRaisesRegex(ValueError, "distort"):
                export(s, v, n, o, 180, 180)

    def test_image_objects_in_forms_are_inspected(self):
        from pypdf import PdfWriter
        from pypdf.generic import (
            ArrayObject,
            DecodedStreamObject,
            DictionaryObject,
            NameObject,
            NumberObject,
        )

        with tempfile.TemporaryDirectory() as t:
            w = PdfWriter()
            page = w.add_blank_page(100, 100)
            im = DecodedStreamObject()
            im.set_data(b"\xff\x00\x00")
            im.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Image"),
                    NameObject("/Width"): NumberObject(1),
                    NameObject("/Height"): NumberObject(1),
                    NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                }
            )
            form = DecodedStreamObject()
            form.set_data(b"/Hidden Do")
            form.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Form"),
                    NameObject("/BBox"): ArrayObject([NumberObject(x) for x in [0, 0, 100, 100]]),
                    NameObject("/Resources"): DictionaryObject(
                        {NameObject("/XObject"): DictionaryObject({NameObject("/Hidden"): w._add_object(im)})}
                    ),
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/XObject"): DictionaryObject({NameObject("/Form"): w._add_object(form)})}
            )
            stream = DecodedStreamObject()
            stream.set_data(b"/Form Do")
            page[NameObject("/Contents")] = w._add_object(stream)
            p = Path(t) / "nested.pdf"
            w.write(p)
            r = inspect_pdf(p)
            self.assertEqual(len(r["images_recursive"]), 1)
            self.assertIn("/Form", r["images_recursive"][0]["location"])

    def test_real_vector_export_exact_page_and_fresh_source_binding(self):
        with tempfile.TemporaryDirectory() as t:
            s, v, n, o = self.files(t)
            r = export(s, v, n, o, 180, 90)
            self.assertEqual(r["inspection"]["page_count"], 1)
            self.assertEqual(r["inspection"]["images_recursive"], [])
            self.assertAlmostEqual(r["inspection"]["pages"][0]["page_mm"][0], 180, places=6)
            self.assertAlmostEqual(r["inspection"]["pages"][0]["page_mm"][1], 90, places=6)
            self.assertIn("Vector PDF test", "".join(r["inspection"]["text"]))
            first = r["source_svg"]["sha256"]
            s.write_text(s.read_text().replace("Vector PDF test", "Changed source text"))
            r2 = export(s, v, n, o, 180, 90, overwrite=True)
            self.assertNotEqual(first, r2["source_svg"]["sha256"])
            self.assertIn("Changed source text", "".join(r2["inspection"]["text"]))


if __name__ == "__main__":
    unittest.main()
