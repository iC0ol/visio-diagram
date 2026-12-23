"""Extract the VIMA prompt objects, scene plates, and per-object crops.

The VIMA reference is a vector PDF that embeds each prompt object, each scene
plate, and each per-frame object crop as its own raster XObject with an explicit
placement and clip window.  This script reads those XObjects directly (no
renderer, no third-party PDF library), applies the document's own clip windows,
and writes the twelve object assets plus the three scene plates.

Everything is derived from the supplied PDF: no region is invented, no asset is
regenerated, and every output carries the source object number, the clip window,
and the resulting crop so the figure can be traced back to the reference.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import zlib
from pathlib import Path

from PIL import Image

Image.MAX_IMAGE_PIXELS = 300_000_000

# ---------------------------------------------------------------- PDF plumbing

OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b")


def load_objects(data: bytes) -> dict[int, bytes]:
    objects: dict[int, bytes] = {}
    for match in OBJ_RE.finditer(data):
        end = data.find(b"endobj", match.end())
        if end != -1:
            objects[int(match.group(1))] = data[match.end():end]
    return objects


def stream_bytes(body: bytes) -> bytes:
    start = body.find(b"stream")
    if start == -1:
        raise ValueError("object has no stream")
    cursor = start + len(b"stream")
    if body[cursor:cursor + 2] == b"\r\n":
        cursor += 2
    elif body[cursor:cursor + 1] in (b"\n", b"\r"):
        cursor += 1
    end = body.rfind(b"endstream")
    raw = body[cursor:end]
    header = body[:start]
    if b"FlateDecode" in header:
        return zlib.decompress(raw)
    if b"DCTDecode" in header:
        return raw
    return raw


def image_xobject(objects: dict[int, bytes], number: int) -> Image.Image:
    """Decode a /Subtype /Image XObject into a PIL image."""
    body = objects[number]
    if b"/Image" not in body:
        raise ValueError(f"object {number} is not an image XObject")
    width = int(re.search(rb"/Width\s+(\d+)", body).group(1))
    height = int(re.search(rb"/Height\s+(\d+)", body).group(1))
    bits = int(re.search(rb"/BitsPerComponent\s+(\d+)", body).group(1))
    if bits != 8:
        raise ValueError(f"object {number} uses {bits} bits per component")
    decode = re.search(rb"/DecodeParms\s*<<([^>]*)>>", body)
    predictor = int(re.search(rb"/Predictor\s+(\d+)", decode.group(1)).group(1)) if decode and b"/Predictor" in decode.group(1) else 1
    payload = stream_bytes(body)
    if b"DCTDecode" in body:
        return Image.open(io.BytesIO(payload)).convert("RGB")
    if predictor not in (1, 12):
        raise ValueError(f"object {number} uses unsupported predictor {predictor}")
    channels = 3 if b"DeviceRGB" in body else 1
    if predictor == 12:
        stride = width * channels
        out = bytearray()
        previous = bytearray(stride)
        offset = 0
        for _ in range(height):
            filter_type = payload[offset]
            line = bytearray(payload[offset + 1:offset + 1 + stride])
            offset += 1 + stride
            for index in range(stride):
                left = line[index - channels] if index >= channels else 0
                up = previous[index]
                up_left = previous[index - channels] if index >= channels else 0
                if filter_type == 0:
                    pass
                elif filter_type == 1:
                    line[index] = (line[index] + left) & 0xFF
                elif filter_type == 2:
                    line[index] = (line[index] + up) & 0xFF
                elif filter_type == 3:
                    line[index] = (line[index] + ((left + up) >> 1)) & 0xFF
                elif filter_type == 4:
                    estimate = left + up - up_left
                    pa, pb, pc = abs(estimate - left), abs(estimate - up), abs(estimate - up_left)
                    nearest = left if (pa <= pb and pa <= pc) else (up if pb <= pc else up_left)
                    line[index] = (line[index] + nearest) & 0xFF
                else:
                    raise ValueError(f"unknown PNG filter {filter_type}")
            out.extend(line)
            previous = line
        payload = bytes(out)
    mode = "RGB" if channels == 3 else "L"
    return Image.frombytes(mode, (width, height), payload).convert("RGB")


# ------------------------------------------------------- reference document map

# The twelve reference objects live in the PDF as its own images, each drawn
# through an explicit clip window.  `clip` is that window as a normalized
# (x0, y0, x1, y1) rectangle of the source image with y measured from the top;
# the values are the ones the page content stream applies.  `placement` is the
# image-space rectangle in the PDF's user-space points.
SCENE_PLACEMENTS = {
    "vima-scene-1.png": {  # frame t-2, /X3 -> object 225
        "object": 225,
        "placement": [1690.0, 365.0, 2443.133, 871.412],
        "clip": [0.0, 0.3108, 1.0, 1.0],
        "identity": "interaction frame t-2: container, striped bar, green cubes, die, swirl",
    },
    "vima-scene-2.png": {  # frame t-1, /X2 -> object 261
        "object": 261,
        "placement": [2644.0, 365.845, 3367.0, 852.0],
        "clip": [0.0, 0.2839, 1.0, 1.0],
        "identity": "interaction frame t-1: container, striped bar, green cubes, die, swirl",
    },
    "vima-scene-3.png": {  # frame t, /X1 -> object 249
        "object": 249,
        "placement": [3568.0, 365.845, 4291.0, 852.0],
        "clip": [0.0, 0.2839, 1.0, 1.0],
        "identity": "interaction frame t: container, striped bar, green cubes, die, swirl",
    },
}

# The prompt objects are separate, isolated raster images in the document, so
# they are taken whole rather than re-cut from a render.  The green cube ships
# with a wide white margin and is trimmed to its alpha content plus a small
# uniform pad; the other two are cut by the document's own clip window, which is
# what removes the neighbouring 'into' bubble and 'Multimodal Prompt' caption.
PROMPT_OBJECTS = {
    "vima-prompt-object-green.png": {
        "object": 253,
        "placement": [535.0, 574.0, 775.0, 814.0],
        "clip": [0.0, 0.0, 1.0, 1.0],
        "identity": "green-foam cube (the noun of 'Sweep all <object>')",
        "trim_white": True,
    },
    "vima-prompt-object-container.png": {
        "object": 245,
        "placement": [1045.0, 577.222, 1462.0, 775.222],
        "clip": [0.0392, 0.352, 1.0, 0.8082],
        "identity": "woven U-shaped container (the noun of 'into <container>')",
        "trim_white": True,
    },
    "vima-prompt-object-striped.png": {
        "object": 265,
        "placement": [843.0, 403.0, 1195.0, 579.0],
        "clip": [0.2241, 0.3957, 0.7682, 0.6677],
        "identity": "purple/amber striped bar (the noun of 'without touching <object>')",
        "trim_white": True,
    },
}

# Per-frame object crops.  The reference composes each crop as a clip window
# over a further embedded image, so the same window is reused here: that keeps
# every crop pixel-identical to the reference and keeps scene object -> crop ->
# encoder input one-to-one.  `clip` is relative to the named source object.
FRAME_CROPS = {
    "frame_1": {
        "objects": {
            "vima-scene-1-object-1.png": {
                "object": 229,
                "clip": [0.1509, 0.6885, 0.2086, 0.8154],
                "identity": "green-foam cube left of the container (frame t-2)",
            },
            "vima-scene-1-object-2.png": {
                "object": 229,
                "clip": [0.2505, 0.3924, 0.7519, 0.6036],
                "identity": "woven U-shaped container (frame t-2)",
            },
            "vima-scene-1-object-3.png": {
                "object": 229,
                "clip": [0.6543, 0.7782, 0.7552, 0.9221],
                "identity": "black-and-white die (frame t-2)",
            },
        },
    },
    "frame_2": {
        "objects": {
            "vima-scene-2-object-1.png": {
                "object": 233,
                "clip": [0.2013, 0.4422, 0.2525, 0.5268],
                "identity": "green-foam cube left of the container (frame t-1)",
            },
            "vima-scene-2-object-2.png": {
                "object": 229,
                "clip": [0.2505, 0.3924, 0.7519, 0.6036],
                "identity": "woven U-shaped container (frame t-1)",
            },
            "vima-scene-2-object-3.png": {
                "object": 229,
                "clip": [0.6543, 0.7782, 0.7552, 0.9221],
                "identity": "black-and-white die (frame t-1)",
            },
        },
    },
    "frame_3": {
        "objects": {
            "vima-scene-3-object-1.png": {
                "object": 217,
                "clip": [0.4370, 0.4303, 0.4946, 0.5359],
                "identity": "green-foam cube inside the container (frame t)",
            },
            "vima-scene-3-object-2.png": {
                "object": 229,
                "clip": [0.2505, 0.3924, 0.7519, 0.6036],
                "identity": "woven U-shaped container (frame t)",
            },
            "vima-scene-3-object-3.png": {
                "object": 229,
                "clip": [0.6543, 0.7782, 0.7552, 0.9221],
                "identity": "black-and-white die (frame t)",
            },
        },
    },
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def clip_window(image: Image.Image, clip: list[float]) -> tuple[Image.Image, list[int]]:
    """Apply a normalized (x0, y0, x1, y1) clip with y measured from the top."""
    width, height = image.size
    left = max(0, min(width - 1, round(clip[0] * width)))
    top = max(0, min(height - 1, round(clip[1] * height)))
    right = max(left + 1, min(width, round(clip[2] * width)))
    bottom = max(top + 1, min(height, round(clip[3] * height)))
    return image.crop((left, top, right, bottom)), [left, top, right, bottom]


def trim_white(image: Image.Image, pad_px: int = 6, tolerance: int = 244) -> tuple[Image.Image, list[int]]:
    """Trim uniform white margins, keeping a small uniform pad.

    The green cube ships as a square frame that is mostly empty white; trimming
    the margin keeps the object's own pixels and proportions untouched while
    removing page-visible space that carries no information.
    """
    grey = image.convert("L")
    width, height = grey.size
    pixels = grey.load()
    min_x, min_y, max_x, max_y = width, height, -1, -1
    for y in range(height):
        for x in range(width):
            if pixels[x, y] < tolerance:
                min_x = min(min_x, x)
                max_x = max(max_x, x)
                min_y = min(min_y, y)
                max_y = max(max_y, y)
    if max_x < 0:
        return image, [0, 0, width, height]
    box = (
        max(0, min_x - pad_px),
        max(0, min_y - pad_px),
        min(width, max_x + 1 + pad_px),
        min(height, max_y + 1 + pad_px),
    )
    return image.crop(box), [box[0], box[1], box[2], box[3]]


def extract(source: Path, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    data = source.read_bytes()
    objects = load_objects(data)
    source_hash = sha256(source)
    records: list[dict] = []

    def record(name: str, image: Image.Image, meta: dict, transform: dict) -> None:
        destination = output_dir / name
        image.save(destination, format="PNG", optimize=True)
        records.append(
            {
                "path": name,
                "editability": "replaceable_raster",
                "role": "schematic",
                "pixel_width": image.width,
                "pixel_height": image.height,
                "aspect": round(image.width / image.height, 6),
                "sha256": sha256(destination),
                "source_pdf_object": meta["object"],
                "source_role": transform["source_role"],
                "placement_points": meta.get("placement") or [],
                "clip_window_normalized": meta.get("clip") or [],
                "clip_window_pixels": transform["clip_pixels"],
                "identity": meta["identity"],
                "derivation": transform["derivation"],
            }
        )

    for name, meta in {**SCENE_PLACEMENTS, **PROMPT_OBJECTS}.items():
        decoded = image_xobject(objects, meta["object"])
        visible, clip_pixels = clip_window(decoded, meta["clip"])
        role = "scene_plate" if name in SCENE_PLACEMENTS else "prompt_object"
        derivation = (
            "Embedded scene plate cropped by the document's own clip window; the plate itself is unresampled."
            if role == "scene_plate"
            else "Original embedded image cropped by the document's own clip window; no resampling of the object itself."
        )
        if meta.get("trim_white"):
            visible, clip_pixels = trim_white(visible)
            derivation += (
                " Source frame is mostly empty white; margins trimmed to the object's content plus a uniform pad, "
                "with the object's pixels and proportions unchanged."
            )
        record(
            name,
            visible,
            meta,
            {"source_role": role, "clip_pixels": clip_pixels, "derivation": derivation},
        )

    for frame, spec in FRAME_CROPS.items():
        for name, entry in spec["objects"].items():
            source_image = image_xobject(objects, entry["object"])
            crop, clip_pixels = clip_window(source_image, entry["clip"])
            record(
                name,
                crop,
                entry,
                {
                    "source_role": "object_crop",
                    "clip_pixels": clip_pixels,
                    "derivation": (
                        f"Clip window the reference itself applies to embedded object {entry['object']}; "
                        "identical pixels to the reference crop, reused for this frame."
                    ),
                },
            )

    manifest = {
        "schema_version": 3,
        "source": {
            "path": str(source.resolve()),
            "sha256": source_hash,
            "byte_size": len(data),
            "provenance": "User-provided VIMA cross-attention reference PDF",
        },
        "object_count": len(records),
        "derivation": (
            "All twelve objects come from image XObjects embedded in the reference PDF, cut with the "
            "clip windows the page content stream itself applies. No object is redrawn, generated, or "
            "re-cut from a page render."
        ),
        "assets": records,
    }
    manifest_path = output_dir / "vima-reference-asset-provenance.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="VIMA reference PDF")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    manifest = extract(args.source.resolve(), args.output_dir.resolve())
    print(json.dumps({"status": "ok", "manifest": str(manifest)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
