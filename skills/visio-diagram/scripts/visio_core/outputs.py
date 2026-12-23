"""Plan v2 paths before writing any compiled plan, evidence or deliverable."""

from pathlib import Path
from typing import Any

from .common import SpecError, as_list, resolve_path


def plan_outputs(
    spec_path: Path, spec: dict[str, Any], compiled_path: Path | None, *, publication_pdf: bool = False
) -> dict[str, Path]:
    base = spec_path.parent
    if not spec.get("output"):
        raise SpecError("output is required.")
    target = resolve_path(base, spec["output"])
    if target.suffix.lower() != ".vsdx":
        raise SpecError("output must have a .vsdx extension.")
    for field in ("overwrite", "clear_page", "keep_open", "visible"):
        if field in spec and not isinstance(spec[field], bool):
            raise SpecError(f"{field} must be a JSON boolean.")
    replace = spec.get("overwrite", False)
    protected = {spec_path}
    for field in ("template", "reference_image", "reference_structure", "input"):
        if isinstance(spec.get(field), str) and spec[field]:
            path = resolve_path(base, spec[field])
            if field != "input" or path != target or not replace:
                protected.add(path)
    for asset in (spec.get("assets") or {}).values():
        if isinstance(asset, dict) and asset.get("path"):
            protected.add(resolve_path(base, asset["path"]))

    exports = [resolve_path(base, value) for value in as_list(spec.get("exports"))]
    deliverables = [target, *exports]
    quality = spec.get("quality") or {}
    if quality.get("enabled"):
        report = quality.get("report")
        deliverables.append(resolve_path(base, report) if report else target.with_suffix(".quality.json"))
    if publication_pdf:
        for ext in (".svg", ".pdf"):
            if sum(path.suffix.lower() == ext for path in exports) != 1:
                raise SpecError("PublicationPdf requires exactly one SVG and one native PDF export.")
        candidate = target.with_name(target.stem + "-publication.pdf")
        deliverables.extend(
            [
                candidate,
                candidate.with_suffix(".export.json"),
                candidate.with_name(candidate.stem + "-poppler-600dpi.png"),
            ]
        )

    # Keep all output names in one place. Validation may refresh intermediate
    # files, but a refused render must leave an existing delivery untouched.
    paths = {
        key: target.with_name(f"{target.stem}-{key}.json")
        for key in (
            "asset-manifest",
            "asset-audit",
            "resolved-routes",
            "formula-audit",
            "hard-constraints-audit",
            "render-audit",
            "render-audit.interim",
            "connector-visibility",
            "connector-routing",
            "reference-audit",
            "runtime-manifest",
            "visual-review",
            "compiled-v1",
        )
    }
    if compiled_path is not None:
        paths["compiled-v1"] = compiled_path.resolve()
    paths["output"] = target
    names = [*paths.values(), *deliverables[1:]]
    svg = next((p for p in exports if p.suffix.lower() == ".svg"), None)
    if svg:
        names.extend([svg.with_suffix(".native-3d-state.json"), svg.with_suffix(".native-3d-svg-audit.json")])
    if spec.get("reference_image"):
        names.extend(
            target.with_name(f"{target.stem}-reference-{role}.png") for role in ("overlay", "difference")
        )
    seen = set()
    for path in names:
        if path in protected:
            raise SpecError(f"Output would overwrite an input: {path}")
        if path in seen:
            raise SpecError(f"Duplicate output or reserved evidence path: {path}")
        seen.add(path)
    if not replace:
        for path in deliverables:
            if path.exists():
                raise SpecError(f"Output already exists; choose another path or set overwrite to true: {path}")
    return paths
