"""Explicit SVG vector publication-PDF export, independent of workspace history."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path


def print_svg(edge: Path, html_path: Path, printed: Path) -> dict:
    """Some Edge launchers exit before the background print job even starts."""
    with tempfile.TemporaryDirectory(prefix="visio-print-", ignore_cleanup_errors=True) as profile:
        result = run(
            [
                edge,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-pdf-header-footer",
                f"--user-data-dir={profile}",
                f"--print-to-pdf={printed}",
                html_path.as_uri(),
            ]
        )
        # Each run has a fresh evidence directory, so an old PDF cannot win.
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                with printed.open("rb") as stream:
                    if stream.read(5) == b"%PDF-":
                        stream.seek(max(0, printed.stat().st_size - 1024))
                        if stream.read().rstrip().endswith(b"%%EOF"):
                            return result
            except (FileNotFoundError, PermissionError):
                pass
            time.sleep(0.1)
        raise TimeoutError(f"Edge did not finish printing {printed}: {result['stderr'][-500:]}")


def fingerprint(p):
    p = Path(p)
    return dict(
        path=str(p.resolve()), bytes=p.stat().st_size, sha256=hashlib.sha256(p.read_bytes()).hexdigest()
    )


def save(p, value):
    Path(p).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def dependency(name, explicit=None):
    candidates = [
        explicit,
        os.environ.get("VISIO_" + name.upper()),
        shutil.which("msedge" if name == "edge" else "pdftoppm"),
    ]
    if name == "edge":
        candidates += [
            str(
                Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
                / "Microsoft/Edge/Application/msedge.exe"
            )
        ]
    else:
        candidates += [
            str(
                Path.home()
                / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/Library/bin/pdftoppm.exe"
            )
        ]
    if explicit:
        if not Path(explicit).is_file():
            raise FileNotFoundError(f"Missing {name}: {explicit}")
        return Path(explicit)
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    raise FileNotFoundError(f"Missing {name}; set VISIO_{name.upper()} or pass --{name}")


def run(command, timeout=120):
    p = subprocess.run([str(x) for x in command], capture_output=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"Command failed ({p.returncode}): {command}\n{p.stderr.decode(errors='replace')}")
    return dict(
        command=[str(x) for x in command],
        returncode=p.returncode,
        stdout=p.stdout.decode(errors="replace"),
        stderr=p.stderr.decode(errors="replace"),
    )


def version(path, name):
    if name == "poppler":
        p = subprocess.run([str(path), "-v"], capture_output=True, timeout=20)
        return (p.stdout + p.stderr).decode(errors="replace").strip()
    if os.name == "nt":
        # .NET reads PE version without launching a user browser session.
        p = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "(Get-Item -LiteralPath '" + str(path).replace("'", "''") + "').VersionInfo.FileVersion",
            ],
            capture_output=True,
            timeout=20,
        )
        if p.returncode == 0:
            return p.stdout.decode(errors="replace").strip()
    return "unknown; executable SHA-256 bound"


def inspect_pdf(path):
    from pypdf import PdfReader
    from pypdf.generic import ContentStream

    reader = PdfReader(path)
    images = []
    fonts = []
    operators = {}
    seen = set()

    def resources(res, location):
        if not res:
            return
        res = res.get_object()
        for key, ref in res.get("/Font", {}).items():
            f = ref.get_object()
            fonts.append(
                dict(
                    location=location,
                    name=str(key),
                    basefont=str(f.get("/BaseFont")),
                    subtype=str(f.get("/Subtype")),
                )
            )
        for key, ref in res.get("/XObject", {}).items():
            obj = ref.get_object()
            identity = (getattr(ref, "idnum", None), getattr(ref, "generation", None))
            if identity in seen:
                continue
            seen.add(identity)
            loc = location + "/" + str(key)
            if obj.get("/Subtype") == "/Image":
                images.append(
                    dict(
                        location=loc,
                        width=obj.get("/Width"),
                        height=obj.get("/Height"),
                        filter=str(obj.get("/Filter")),
                    )
                )
            elif obj.get("/Subtype") == "/Form":
                resources(obj.get("/Resources"), loc)
                for operands, op in ContentStream(obj, reader).operations:
                    operators[op.decode()] = operators.get(op.decode(), 0) + 1

    text = []
    matrices = []
    for index, page in enumerate(reader.pages):
        resources(page.get("/Resources"), f"page{index + 1}")
        for operands, op in ContentStream(page.get_contents(), reader).operations:
            operators[op.decode()] = operators.get(op.decode(), 0) + 1

        def visitor(value, cm, tm, font, size):
            if not value.strip():
                return
            # Perpendicular glyph height is invariant to italic shear.
            a = tm[0] * cm[0] + tm[1] * cm[2]
            b = tm[0] * cm[1] + tm[1] * cm[3]
            c = tm[2] * cm[0] + tm[3] * cm[2]
            d = tm[2] * cm[1] + tm[3] * cm[3]
            height = abs(a * d - b * c) / math.hypot(a, b) * size if math.hypot(a, b) else 0.0
            matrices.append(
                dict(
                    text=value,
                    stored_font_size_pt=size,
                    effective_perpendicular_pt=height,
                    cm=cm,
                    tm=tm,
                    font=str((font or {}).get("/BaseFont")),
                )
            )

        text.append(page.extract_text(visitor_text=visitor))
    return dict(
        page_count=len(reader.pages),
        pages=[
            dict(
                media_box_pt=list(map(float, p.mediabox)),
                crop_box_pt=list(map(float, p.cropbox)),
                page_mm=[float(p.mediabox.width) / 72 * 25.4, float(p.mediabox.height) / 72 * 25.4],
            )
            for p in reader.pages
        ],
        images_recursive=images,
        fonts_recursive=fonts,
        content_operators=[dict(operator=k, count=v) for k, v in sorted(operators.items())],
        text=text,
        text_matrices=matrices,
        minimum_effective_text_pt=min((x["effective_perpendicular_pt"] for x in matrices), default=None),
    )


def export(svg, vsdx, native_pdf, output, width_mm, height_mm, *, edge=None, poppler=None, overwrite=False):
    svg, vsdx, native_pdf, output = map(lambda p: Path(p).resolve(), (svg, vsdx, native_pdf, output))
    if len({svg, vsdx, native_pdf, output}) != 4:
        raise ValueError("Publication output must be distinct from every input/native PDF")
    output.parent.mkdir(parents=True, exist_ok=True)
    report = output.with_suffix(".export.json")
    png = output.with_name(output.stem + "-poppler-600dpi.png")
    if len({svg, vsdx, native_pdf, output, report, png}) != 6:
        raise ValueError("PDF sidecars must not collide with inputs or outputs")
    if any(p.exists() for p in (output, report, png)) and not overwrite:
        raise FileExistsError(f"Output already exists: {output}")
    evidence = Path(tempfile.mkdtemp(prefix=output.stem + "-", dir=output.parent))
    # A requested rebuild cannot expose an old file as a successful new export.
    for old in (output, report, png):
        if old.exists():
            shutil.move(str(old), str(evidence / ("previous-" + old.name)))
    result = dict(
        schema_version=1,
        status="started",
        role="publication_candidate",
        created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        code=fingerprint(Path(__file__)),
        evidence_directory=str(evidence),
        publication_pass_signed=False,
    )
    save(report, result)
    try:
        from PIL import Image
        from pypdf import PageObject, PdfReader, PdfWriter, Transformation
        from pypdf import __version__ as pypdf_version

        if not all(math.isfinite(x) and x > 0 for x in (width_mm, height_mm)):
            raise ValueError("Invalid physical page size")
        source = fingerprint(svg)
        native = fingerprint(native_pdf)
        native["role"] = "diagnostic"
        result.update(
            source_svg=source,
            source_vsdx=fingerprint(vsdx),
            native_pdf=native,
            target_page_mm=[width_mm, height_mm],
        )
        tree = ET.parse(svg).getroot()
        vb = list(map(float, tree.get("viewBox", "").split()))
        if len(vb) != 4 or abs((vb[2] / vb[3]) / (width_mm / height_mm) - 1) > 0.002:
            raise ValueError("Target page would distort SVG aspect ratio")
        edge = dependency("edge", edge)
        poppler = dependency("poppler", poppler)
        result["tools"] = dict(
            edge=dict(**fingerprint(edge), version=version(edge, "edge")),
            poppler=dict(**fingerprint(poppler), version=version(poppler, "poppler")),
            pypdf=pypdf_version,
            python=sys.version,
        )
        printed = evidence / "edge-before-page-normalization.pdf"
        html_path = evidence / "print-final-svg.html"
        # Chromium quantizes print dimensions. Enlarge the intermediate vector
        # page for short figures, then scale all content and boxes together.
        print_scale = max(1, min(4, math.ceil(85 / min(width_mm, height_mm))))
        print_width, print_height = width_mm * print_scale, height_mm * print_scale
        html_path.write_text(
            f'<!doctype html><meta charset="utf-8"><style>@page{{size:{print_width}mm {print_height}mm;margin:0}}'
            f"html,body{{width:{print_width}mm;height:{print_height}mm;margin:0;padding:0;overflow:hidden}}"
            "img{display:block;width:100%;height:100%;print-color-adjust:exact;-webkit-print-color-adjust:exact}"
            f'</style><img src="{html.escape(svg.as_uri(), quote=True)}">',
            encoding="utf-8",
        )
        result["edge_command"] = print_svg(edge, html_path, printed)
        reader = PdfReader(printed)
        if len(reader.pages) != 1:
            raise ValueError(f"Expected one page; found {len(reader.pages)}")
        page = reader.pages[0]
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        tw, th = width_mm / 25.4 * 72, height_mm / 25.4 * 72
        sx, sy = tw / w, th / h
        if max(abs(sx * print_scale - 1), abs(sy * print_scale - 1), abs(sx / sy - 1)) > 0.003:
            raise ValueError("Unexpected browser page/content scaling")
        result["page_normalization"] = dict(
            intermediate_scale=print_scale,
            before_pt=[w, h],
            after_pt=[tw, th],
            scale_x=sx,
            scale_y=sy,
            aspect_change_ratio=sx / sy,
            method="Same affine scaling applied to all page content and final MediaBox/CropBox; including intermediate scale and browser rounding",
        )
        exact = PageObject.create_blank_page(width=tw, height=th)
        exact.merge_transformed_page(page, Transformation().scale(sx, sy))
        writer = PdfWriter()
        writer.add_page(exact)
        temporary = evidence / "new-publication.pdf"
        with temporary.open("wb") as f:
            writer.write(f)
        result["inspection"] = inspect_pdf(temporary)
        if not result["inspection"]["text_matrices"]:
            raise ValueError("PDF has no extractable vector text")
        if not any(
            row["operator"] in ("m", "l", "re", "c") and row["count"]
            for row in result["inspection"]["content_operators"]
        ):
            raise ValueError("PDF lacks vector drawing operators")
        result["poppler_command"] = run(
            [poppler, "-singlefile", "-r", "600", "-png", temporary, png.with_suffix("")]
        )
        if (
            fingerprint(svg) != source
            or fingerprint(vsdx) != result["source_vsdx"]
            or fingerprint(native_pdf)["sha256"] != native["sha256"]
        ):
            raise ValueError("Source changed during export")
        temporary.replace(output)
        result["publication_pdf"] = dict(**fingerprint(output), role="publication_candidate")
        with Image.open(png) as rendered_image:
            result["independent_render"] = dict(
                **fingerprint(png), dpi=600, pixel_size=list(rendered_image.size)
            )
        result.update(
            status="technical_pass",
            visual_review="required",
            certified_scope="Measured 180 mm cases only; numeric geometry acceptance is a separate per-object audit",
        )
        save(report, result)
        return result
    except Exception as exc:
        result.update(status="fail", failure=str(exc), publication_pdf=None)
        save(report, result)
        raise


def main():
    p = argparse.ArgumentParser()
    for flag in ("svg", "vsdx", "native-pdf", "output"):
        p.add_argument("--" + flag, required=True)
    for flag in ("width-mm", "height-mm"):
        p.add_argument("--" + flag, required=True, type=float)
    p.add_argument("--edge")
    p.add_argument("--poppler")
    p.add_argument("--overwrite", action="store_true")
    a = p.parse_args()
    r = export(
        a.svg,
        a.vsdx,
        a.native_pdf,
        a.output,
        a.width_mm,
        a.height_mm,
        edge=a.edge,
        poppler=a.poppler,
        overwrite=a.overwrite,
    )
    print(
        json.dumps(dict(status=r["status"], publication_pdf=r["publication_pdf"], native_pdf=r["native_pdf"]))
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"status": "fail", "message": str(error)}))
        raise SystemExit(1)
