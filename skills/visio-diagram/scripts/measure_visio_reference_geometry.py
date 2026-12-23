"""Measure flat-fill blocks and dashed ROI boxes on a reference page render.

Used to build the schema-v4 ``reference_structure`` evidence for the VIMA
rebuild: the reference's panels, attention bars, token strips, module blocks and
dashed object-ROI rectangles are recovered from the render itself by connected
component analysis of its own fill colours and dash colours, then reported in
page inches.  That keeps the evidence a measurement of the reference rather than
a transcription of the Visio spec.

Example:

    python measure_visio_reference_geometry.py \
        --reference 06_vima_cross_attention_architecture.png \
        --page-width-mm 180 --page-height-mm 130 \
        --colour "#FFD5D1" --colour "#FF968D" --colour "#FFFBDA" \
        --roi-colour "#14AE5C:green" --roi-colour "#F24822:red" \
        --roi-region 2.60:3.90:0.55:1.25 --roi-region 4.10:5.35:0.55:1.25
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

Image.MAX_IMAGE_PIXELS = 400_000_000
WORK_SCALE = 4


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def regions(mask: np.ndarray, min_pixels: int, sort_key) -> list[dict]:
    labels, count = ndimage.label(mask)
    found = []
    for index in range(1, count + 1):
        rows, cols = np.where(labels == index)
        if rows.size < min_pixels:
            continue
        found.append({"top": int(rows.min()), "bottom": int(rows.max()),
                      "left": int(cols.min()), "right": int(cols.max()), "pixels": int(rows.size)})
    found.sort(key=sort_key)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="Write the measurement report here.")
    parser.add_argument("--page-width-mm", type=float, default=180.0)
    parser.add_argument("--page-height-mm", type=float, default=130.0)
    parser.add_argument("--colour", action="append", default=[], help="Flat fill to measure, e.g. '#FFD5D1'.")
    parser.add_argument("--roi-colour", action="append", default=[],
                        help="Dashed ROI colour with a name, e.g. '#14AE5C:green'.")
    parser.add_argument("--roi-region", action="append", default=[],
                        help="x0:x1:y0:y1 page inches to search for dashed ROIs in.")
    parser.add_argument("--min-pixels", type=int, default=300)
    args = parser.parse_args()

    page_w = args.page_width_mm / 25.4
    page_h = args.page_height_mm / 25.4

    with Image.open(args.reference) as source:
        image = source.convert("RGB")
    image = image.resize((image.width // WORK_SCALE, image.height // WORK_SCALE), Image.LANCZOS)
    data = np.array(image).astype(int)
    height, width = data.shape[:2]

    def to_page(left: int, right: int, top: int, bottom: int) -> dict:
        x0 = left / width * page_w
        x1 = (right + 1) / width * page_w
        y1 = (1 - top / height) * page_h
        y0 = (1 - (bottom + 1) / height) * page_h
        return {"x0": round(x0, 4), "x1": round(x1, 4), "y0": round(y0, 4), "y1": round(y1, 4),
                "width": round(x1 - x0, 4), "height": round(y1 - y0, 4)}

    report: dict = {"reference": str(args.reference.resolve()),
                    "page_inches": [round(page_w, 4), round(page_h, 4)], "fills": {}, "roi_boxes": []}

    for colour in args.colour:
        mask = np.all(data == np.array(hex_to_rgb(colour)), axis=-1)
        found = regions(mask, args.min_pixels, lambda r: (-r["left"], r["top"]))
        measured = []
        for region in found:
            box = to_page(region["left"], region["right"], region["top"], region["bottom"])
            box["pixels"] = region["pixels"]
            measured.append(box)
        report["fills"][colour] = measured

    for spec in args.roi_colour:
        colour, name = spec.split(":", 1)
        rgb = np.array(hex_to_rgb(colour))
        for region in args.roi_region:
            x0, x1, y0, y1 = (float(v) for v in region.split(":"))
            c0, c1 = int(x0 / page_w * width), int(x1 / page_w * width)
            r0, r1 = int((1 - y1 / page_h) * height), int((1 - y0 / page_h) * height)
            tile = data[r0:r1, c0:c1]
            mask = np.max(np.abs(tile - rgb), axis=-1) < 70
            if mask.sum() < 30:
                continue
            grown = ndimage.binary_dilation(mask, iterations=10)
            labels, count = ndimage.label(grown)
            for index in range(1, count + 1):
                selected = (labels == index) & mask
                if selected.sum() < 60:
                    continue
                rows, cols = np.where(selected)
                box = to_page(c0 + int(cols.min()), c0 + int(cols.max()),
                              r0 + int(rows.min()), r0 + int(rows.max()))
                report["roi_boxes"].append({"colour": name, "region": [x0, x1, y0, y1],
                                            "pixels": int(selected.sum()), **box})

    text = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
