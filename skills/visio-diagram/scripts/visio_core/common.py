"""JSON, path, image and measurement primitives shared by compiler and audits."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parents[2]


RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}


VECTOR_EXTENSIONS = {".svg", ".emf"}


REFERENCE_IMAGE_MAX_PIXELS = 300_000_000


ACCESSIBILITY_MODES = {"color", "grayscale"}


class SpecError(RuntimeError):
    pass


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # A signed visual review is finalized by re-running the audit over the
    # existing render directory.  Avoid reopening unchanged evidence files:
    # previewers/indexers may hold them with restrictive sharing flags on
    # Windows, and rewriting identical evidence adds no value.
    if path.exists():
        try:
            if path.read_text(encoding="utf-8-sig") == payload:
                return
        except OSError:
            # Preserve fail-closed behavior when content really must change;
            # the write below will surface the concrete filesystem failure.
            pass
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def resolve_path(base_dir: Path, raw: str | os.PathLike[str]) -> Path:
    value = os.path.expandvars(str(raw)).strip()
    if value == "~":
        value = str(Path.home())
    elif value.startswith("~/") or value.startswith("~\\"):
        value = str(Path.home() / value[2:])
    path = Path(value)
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def path_is_portable(raw: str) -> bool:
    if not raw or Path(raw).is_absolute():
        return False
    return not raw.startswith(("~", "%"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def mm_to_in(value: float) -> float:
    return value / 25.4


def in_to_mm(value: float) -> float:
    return value * 25.4


def number(value: Any, default: float | None = None) -> float:
    if value is None:
        if default is None:
            raise SpecError("Expected a number.")
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise SpecError(f"Expected a number, got {value!r}.") from exc


def deep_merge(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    merged = json.loads(json.dumps(base, ensure_ascii=False))
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_theme(theme_name: str | None, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    if not theme_name:
        return deep_merge({}, overrides)
    if not theme_name.replace("-", "").isalnum() or theme_name.lower() != theme_name:
        raise SpecError("theme must contain lowercase letters, digits, and hyphens.")
    theme_path = SKILL_ROOT / "assets" / "themes" / f"{theme_name}.json"
    if not theme_path.exists():
        raise SpecError(f"Unknown theme: {theme_name}")
    return deep_merge(load_json(theme_path), overrides)


def resolve_accessibility_mode(source: dict[str, Any]) -> str:
    """Return the explicit output mode used for fallback-only visual styles.

    A theme can declare grayscale fallback patterns without making them the
    default for every color figure.  The mode belongs to the source spec so it
    is reproducible and visible in the compiled artifact.
    """
    raw_mode = source.get("accessibility_mode", "color")
    if not isinstance(raw_mode, str):
        raise SpecError("accessibility_mode must be either 'color' or 'grayscale'.")
    mode = raw_mode.strip().lower()
    if mode not in ACCESSIBILITY_MODES:
        raise SpecError("accessibility_mode must be either 'color' or 'grayscale'.")
    return mode


def load_figure_grammars() -> dict[str, Any]:
    grammar_path = SKILL_ROOT / "assets" / "components" / "figure-grammars.json"
    if not grammar_path.exists():
        raise SpecError("Missing figure grammar registry.")
    data = load_json(grammar_path)
    grammars = data.get("grammars")
    if not isinstance(grammars, dict):
        raise SpecError("figure-grammars.json must define a grammars object.")
    return grammars


def relative_path(path: Path, base_dir: Path) -> str:
    try:
        return path.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def image_pixel_dimensions(path: Path) -> dict[str, int | None]:
    if path.suffix.lower() not in RASTER_EXTENSIONS:
        return {"pixel_width": None, "pixel_height": None}
    try:
        from PIL import Image

        with Image.open(path) as image:
            return {"pixel_width": int(image.width), "pixel_height": int(image.height)}
    except Exception:
        return {"pixel_width": None, "pixel_height": None}


def image_info(path: Path, asset_type: str, max_pixels: int | None = None) -> dict[str, Any]:
    suffix = path.suffix.lower()
    info: dict[str, Any] = {
        "path": str(path),
        "extension": suffix,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    if asset_type == "vector" or suffix in VECTOR_EXTENSIONS:
        info["kind"] = "vector"
        if suffix == ".svg":
            text = path.read_text(encoding="utf-8", errors="ignore")
            width = _extract_svg_number(text, "width")
            height = _extract_svg_number(text, "height")
            if width and height:
                info["native_width"] = width
                info["native_height"] = height
                info["native_aspect"] = width / height
            else:
                view_box = _extract_svg_viewbox(text)
                if view_box and view_box[2] > 0 and view_box[3] > 0:
                    info["native_width"] = view_box[2]
                    info["native_height"] = view_box[3]
                    info["native_aspect"] = view_box[2] / view_box[3]
        return info

    try:
        from PIL import Image

        old_max_pixels = Image.MAX_IMAGE_PIXELS
        if max_pixels is not None:
            Image.MAX_IMAGE_PIXELS = int(max_pixels)

        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                dpi = image.info.get("dpi") or (None, None)
                info.update(
                    {
                        "kind": "raster",
                        "width_px": int(image.width),
                        "height_px": int(image.height),
                        "dpi_x": _round(dpi[0]) if dpi[0] else None,
                        "dpi_y": _round(dpi[1]) if dpi[1] else None,
                        "native_aspect": image.width / image.height if image.height else None,
                    }
                )
        finally:
            if max_pixels is not None:
                Image.MAX_IMAGE_PIXELS = old_max_pixels
    except Exception as exc:  # pragma: no cover - covered by integration runs.
        info["kind"] = "raster"
        info["read_error"] = str(exc)
    return info


def reference_image_decode_issues(record: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    path = record.get("path")
    extension = str(record.get("extension") or "").lower()
    if extension not in RASTER_EXTENSIONS:
        add_issue(
            issues,
            "reference-image-unsupported-format",
            "critical",
            "reference_image must be a decodable raster image.",
            path=path,
            extension=extension,
        )
        return issues
    if record.get("read_error"):
        add_issue(
            issues,
            "reference-image-read-error",
            "critical",
            "reference_image could not be decoded within the bounded trusted image policy.",
            path=path,
            read_error=record.get("read_error"),
            max_pixels=REFERENCE_IMAGE_MAX_PIXELS,
        )
    width = record.get("width_px")
    height = record.get("height_px")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        add_issue(
            issues,
            "reference-image-dimensions",
            "critical",
            "reference_image must decode to positive pixel dimensions.",
            path=path,
            width_px=width,
            height_px=height,
        )
    return issues


def _extract_svg_number(text: str, attr: str) -> float | None:

    match = re.search(rf'{attr}\s*=\s*["\']([0-9.]+)', text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _extract_svg_viewbox(text: str) -> tuple[float, float, float, float] | None:

    match = re.search(r'viewBox\s*=\s*["\']([0-9.\s,-]+)["\']', text)
    if not match:
        return None
    parts = [float(part) for part in re.split(r"[\s,]+", match.group(1).strip()) if part]
    if len(parts) != 4:
        return None
    return (parts[0], parts[1], parts[2], parts[3])


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(float(value), digits)


def add_issue(issues: list[dict[str, Any]], code: str, severity: str, message: str, **extra: Any) -> None:
    issue = {"code": code, "severity": severity, "message": message}
    issue.update(extra)
    issues.append(issue)
