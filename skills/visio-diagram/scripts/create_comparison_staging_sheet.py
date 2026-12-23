#!/usr/bin/env python3
"""Create actual, content-scale comparison sheets for Visio publication output.

The overview compares the independently detected drawing-content bounds of each
real input at one display scale. It never normalizes whole page frames. Local
review rows use explicitly supplied, per-image bounding boxes so that a source
detail, a historical baseline, and a current render can be compared without
pretending their page coordinates describe the same object.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont


REFERENCE_IMAGE_MAX_PIXELS = 300_000_000
COMPARISON_WORKING_MAX_SIDE_PX = 4096


@dataclass(frozen=True)
class FocusRegion:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class FocusComparison:
    label: str
    regions: dict[str, FocusRegion]


@dataclass
class ImageRecord:
    key: str
    heading: str
    path: Path
    trusted_size_px: tuple[int, int]
    image: Image.Image
    content_bbox_px: tuple[int, int, int, int]


def load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_rgb(path: Path) -> Image.Image:
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = REFERENCE_IMAGE_MAX_PIXELS
    try:
        with Image.open(path) as image:
            image.thumbnail(
                (COMPARISON_WORKING_MAX_SIDE_PX, COMPARISON_WORKING_MAX_SIDE_PX),
                Image.Resampling.LANCZOS,
            )
            return image.convert("RGB")
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


def trusted_image_size(path: Path) -> tuple[int, int]:
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = REFERENCE_IMAGE_MAX_PIXELS
    try:
        with Image.open(path) as image:
            return image.size
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


def _corner_background(image: Image.Image) -> tuple[int, int, int]:
    inset_x = max(1, image.width // 100)
    inset_y = max(1, image.height // 100)
    points = (
        (inset_x, inset_y),
        (image.width - 1 - inset_x, inset_y),
        (inset_x, image.height - 1 - inset_y),
        (image.width - 1 - inset_x, image.height - 1 - inset_y),
        (image.width // 2, inset_y),
        (image.width // 2, image.height - 1 - inset_y),
    )
    samples = [image.getpixel(point) for point in points]
    return tuple(int(statistics.median(sample[channel] for sample in samples)) for channel in range(3))


def detect_drawing_content_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    """Detect a non-page content rectangle without sharing bounds across images."""
    background = Image.new("RGB", image.size, _corner_background(image))
    difference = ImageChops.difference(image, background)
    strongest = ImageChops.lighter(
        ImageChops.lighter(difference.getchannel("R"), difference.getchannel("G")),
        difference.getchannel("B"),
    )
    mask = strongest.point(lambda value: 255 if value > 18 else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return (0, 0, image.width, image.height)
    left, top, right, bottom = bbox
    padding = max(2, round(min(image.width, image.height) * 0.004))
    return (
        max(0, left - padding),
        max(0, top - padding),
        min(image.width, right + padding),
        min(image.height, bottom + padding),
    )


def crop_bbox(image: Image.Image, bbox: tuple[int, int, int, int]) -> Image.Image:
    return image.crop(bbox)


def resize_to_width(image: Image.Image, width: int) -> Image.Image:
    height = max(1, round(image.height * width / image.width))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def place_top_centered(canvas: Image.Image, image: Image.Image, box: tuple[int, int, int, int]) -> None:
    x, y, width, _height = box
    placed = resize_to_width(image, width)
    canvas.paste(placed, (x + (width - placed.width) // 2, y))


def draw_panel(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], heading: str, heading_font: ImageFont.ImageFont) -> None:
    x, y, width, height = box
    draw.rounded_rectangle((x, y, x + width, y + height), radius=18, fill="#FFFFFF", outline="#94A3B8", width=2)
    draw.text((x + 22, y + 16), heading, fill="#142033", font=heading_font)


def _region_from_value(value: object, context: str) -> FocusRegion:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"{context} must be [x, y, width, height].")
    x, y, width, height = (float(item) for item in value)
    if min(x, y, width, height) < 0 or x + width > 1 or y + height > 1 or width == 0 or height == 0:
        raise ValueError(f"{context} must be a normalized rectangle inside [0, 1].")
    return FocusRegion(x, y, width, height)


def parse_focus(value: str) -> tuple[str, FocusRegion]:
    try:
        label, coordinate_text = value.split(":", 1)
        region = _region_from_value([float(item) for item in coordinate_text.split(",")], "focus")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("focus must be LABEL:x,y,width,height") from exc
    if not label.strip():
        raise argparse.ArgumentTypeError("focus label must not be empty.")
    return label.strip(), region


def parse_focus_json(path: Path, record_keys: list[str]) -> list[FocusComparison]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    entries = payload.get("focus_regions", payload) if isinstance(payload, dict) else payload
    if not isinstance(entries, list) or not entries:
        raise ValueError("focus-json must contain a non-empty list or a focus_regions list.")
    comparisons: list[FocusComparison] = []
    for index, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"focus-json entry {index} must be an object.")
        label = str(entry.get("label") or "").strip()
        regions_payload = entry.get("regions")
        if not label or not isinstance(regions_payload, dict):
            raise ValueError(f"focus-json entry {index} requires label and regions.")
        missing = [key for key in record_keys if key not in regions_payload]
        if missing:
            raise ValueError(f"focus-json entry {index} is missing regions for: {', '.join(missing)}.")
        regions = {key: _region_from_value(regions_payload[key], f"focus-json entry {index} {key}") for key in record_keys}
        comparisons.append(FocusComparison(label, regions))
    return comparisons


def crop_normalized(image: Image.Image, focus: FocusRegion) -> Image.Image:
    left = round(image.width * focus.x)
    top = round(image.height * focus.y)
    right = round(image.width * (focus.x + focus.width))
    bottom = round(image.height * (focus.y + focus.height))
    return image.crop((left, top, right, bottom))


def normalized_bbox(bbox: tuple[int, int, int, int], image: Image.Image) -> list[float]:
    left, top, right, bottom = bbox
    return [
        round(left / image.width, 6),
        round(top / image.height, 6),
        round((right - left) / image.width, 6),
        round((bottom - top) / image.height, 6),
    ]


def build_records(args: argparse.Namespace) -> list[ImageRecord]:
    inputs: list[tuple[str, str, Path]] = [("source", "SOURCE REFERENCE", args.reference)]
    if args.baseline:
        inputs.append(("baseline", "BASELINE", args.baseline))
    inputs.append(("current", "CURRENT VISIO RENDER", args.current))
    records: list[ImageRecord] = []
    for key, heading, path in inputs:
        if not path.is_file():
            raise SystemExit(f"Missing input image: {path}")
        image = load_rgb(path)
        records.append(
            ImageRecord(
                key=key,
                heading=heading,
                path=path,
                trusted_size_px=trusted_image_size(path),
                image=image,
                content_bbox_px=detect_drawing_content_bbox(image),
            )
        )
    return records


def make_overview(
    output: Path,
    *,
    title: str,
    target_width_mm: int,
    records: list[ImageRecord],
    title_font: ImageFont.ImageFont,
    heading_font: ImageFont.ImageFont,
    body_font: ImageFont.ImageFont,
    caption_font: ImageFont.ImageFont,
) -> None:
    column_width = 680 if len(records) == 3 else 1010
    inner_width = column_width - 48
    content_images = [resize_to_width(crop_bbox(record.image, record.content_bbox_px), inner_width) for record in records]
    max_content_height = max(image.height for image in content_images)
    panel_height = 88 + max_content_height + 28
    canvas_width = 70 + len(records) * column_width + (len(records) - 1) * 35 + 70
    canvas_height = 180 + panel_height + 92
    overview = Image.new("RGB", (canvas_width, canvas_height), "#F8FAFC")
    draw = ImageDraw.Draw(overview)
    draw.text((70, 38), title, fill="#142033", font=title_font)
    draw.text(
        (70, 88),
        f"Actual drawing content at equal scale — independently cropped source, baseline, and native render; target {target_width_mm} mm",
        fill="#475569",
        font=body_font,
    )
    for index, (record, content) in enumerate(zip(records, content_images)):
        panel_x = 70 + index * (column_width + 35)
        panel = (panel_x, 150, column_width, panel_height)
        draw_panel(draw, panel, record.heading, heading_font)
        place_top_centered(overview, content, (panel_x + 24, panel[1] + 66, inner_width, max_content_height))
    draw.text(
        (70, canvas_height - 52),
        "Scale basis: each real image's detected drawing-content bounding box, not equal page frames. Low-resolution source detail cannot be recovered.",
        fill="#475569",
        font=caption_font,
    )
    overview.save(output)


def make_local_sheet(
    output: Path,
    *,
    title: str,
    records: list[ImageRecord],
    focus_regions: list[FocusComparison],
    title_font: ImageFont.ImageFont,
    heading_font: ImageFont.ImageFont,
    caption_font: ImageFont.ImageFont,
) -> None:
    column_width = 680 if len(records) == 3 else 1010
    inner_width = column_width - 48
    gap = 35
    canvas_width = 70 + len(records) * column_width + (len(records) - 1) * gap + 70
    prepared_rows: list[tuple[FocusComparison, list[Image.Image], int]] = []
    for focus in focus_regions:
        crops = [resize_to_width(crop_normalized(record.image, focus.regions[record.key]), inner_width) for record in records]
        row_height = 122 + max(crop.height for crop in crops)
        prepared_rows.append((focus, crops, row_height))
    canvas_height = 150 + sum(row[2] for row in prepared_rows) + 50
    local = Image.new("RGB", (canvas_width, canvas_height), "#F8FAFC")
    draw = ImageDraw.Draw(local)
    draw.text((70, 38), f"{title} — per-image local comparisons", fill="#142033", font=title_font)
    cursor_y = 125
    for focus, crops, row_height in prepared_rows:
        draw.text((70, cursor_y), focus.label, fill="#334155", font=heading_font)
        panel_top = cursor_y + 42
        for index, (record, crop) in enumerate(zip(records, crops)):
            panel_x = 70 + index * (column_width + gap)
            panel = (panel_x, panel_top, column_width, row_height - 50)
            heading = "VISIO" if record.key == "current" else record.heading
            draw_panel(draw, panel, heading, heading_font)
            place_top_centered(local, crop, (panel_x + 24, panel_top + 64, inner_width, crop.height))
        cursor_y += row_height
    draw.text(
        (70, canvas_height - 36),
        "Each column uses its own matching object bounding box; these are not a shared normalized crop.",
        fill="#475569",
        font=caption_font,
    )
    local.save(output)


def save_metadata(
    output_path: Path,
    *,
    records: list[ImageRecord],
    overview: Path,
    local: Path,
    focus_regions: list[FocusComparison],
    target_width_mm: int,
) -> None:
    payload = {
        "schema_version": 3,
        "purpose": "Actual drawing-content-scale comparison of the trusted source, optional v5.1 baseline, and current native Visio render.",
        "target_width_mm": target_width_mm,
        "columns": [
            {
                "key": record.key,
                "heading": record.heading,
                "path": str(record.path),
                "sha256": sha256(record.path),
                "source_size_px": list(record.trusted_size_px),
                "working_size_px": list(record.image.size),
                "drawing_content_bbox_px": list(record.content_bbox_px),
                "drawing_content_bbox_normalized": normalized_bbox(record.content_bbox_px, record.image),
            }
            for record in records
        ],
        "same_scale_sheet": str(overview),
        "local_comparison_sheet": str(local),
        "scaling_basis": {
            "overview": "Each actual image is independently cropped to its detected drawing-content bounding box; cropped drawing content is displayed at equal width.",
            "local": "Each review row uses explicit matching object bounding boxes per image and displays the resulting object crops at equal width.",
        },
        "focus_regions_per_image": [
            {"label": focus.label, "regions": {key: asdict(region) for key, region in focus.regions.items()}}
            for focus in focus_regions
        ],
        "limitations": [
            "The trusted source may be lower resolution than the native export; this comparison cannot recover unavailable source detail.",
            "Independent content-bbox scaling does not prove semantic topology, native editability, or formula baseline correctness.",
            "These sheets are review evidence and do not confirm the required independent visual review.",
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--baseline", type=Path, help="optional actual v5.1 baseline PNG")
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="drawing-content-scale overview PNG")
    parser.add_argument("--local-output", required=True, type=Path, help="per-image local comparison PNG")
    parser.add_argument("--metadata-output", required=True, type=Path)
    parser.add_argument("--target-width-mm", required=True, type=int)
    parser.add_argument("--title", required=True)
    parser.add_argument("--focus", action="append", type=parse_focus, default=[])
    parser.add_argument("--focus-json", type=Path, help="JSON with label plus source/baseline/current matching normalized boxes")
    args = parser.parse_args()

    if bool(args.focus) == bool(args.focus_json):
        raise SystemExit("Provide exactly one of --focus-json or one or more --focus values.")
    for path in (args.output, args.local_output, args.metadata_output):
        path.parent.mkdir(parents=True, exist_ok=True)
    records = build_records(args)
    record_keys = [record.key for record in records]
    if args.focus_json:
        if not args.focus_json.is_file():
            raise SystemExit(f"Missing focus JSON: {args.focus_json}")
        focus_regions = parse_focus_json(args.focus_json, record_keys)
    else:
        focus_regions = [FocusComparison(label, {key: region for key in record_keys}) for label, region in args.focus]

    title_font = load_font(34, bold=True)
    heading_font = load_font(22, bold=True)
    body_font = load_font(18)
    caption_font = load_font(16)
    make_overview(
        args.output,
        title=args.title,
        target_width_mm=args.target_width_mm,
        records=records,
        title_font=title_font,
        heading_font=heading_font,
        body_font=body_font,
        caption_font=caption_font,
    )
    make_local_sheet(
        args.local_output,
        title=args.title,
        records=records,
        focus_regions=focus_regions,
        title_font=title_font,
        heading_font=heading_font,
        caption_font=caption_font,
    )
    save_metadata(
        args.metadata_output,
        records=records,
        overview=args.output,
        local=args.local_output,
        focus_regions=focus_regions,
        target_width_mm=args.target_width_mm,
    )


if __name__ == "__main__":
    main()
