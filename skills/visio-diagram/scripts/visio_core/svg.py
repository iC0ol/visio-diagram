"""Read saved geometry and normalize SVG projections, connectors and markers."""

from __future__ import annotations

import copy
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .common import SpecError, number, sha256_file, write_json
from .components import _sheet_3d_projection_basis
from .routing import _dedupe_route_points, _normalize_rendered_polyline


def extract_svg_connector_geometry(
    svg_path: Path,
    compiled_spec: dict[str, Any],
) -> dict[str, list[tuple[float, float]]]:
    root = ET.parse(svg_path).getroot()
    view_box_raw = root.attrib.get("viewBox")
    if not view_box_raw:
        raise SpecError("SVG viewBox is missing.")
    view_box = [float(value) for value in view_box_raw.replace(",", " ").split()]
    if len(view_box) != 4 or view_box[2] <= 0 or view_box[3] <= 0:
        raise SpecError("SVG viewBox is invalid.")
    page = compiled_spec.get("page") or {}
    page_width = number(page.get("width"), 0)
    page_height = number(page.get("height"), 0)
    if page_width <= 0 or page_height <= 0:
        raise SpecError("Compiled page dimensions are unavailable.")
    expected = {
        "connector_" + re.sub(r"[^A-Za-z0-9_]", "_", str(connector.get("id") or "")): str(
            connector.get("id") or ""
        )
        for connector in compiled_spec.get("connectors") or []
    }
    routes: dict[str, list[tuple[float, float]]] = {}

    def walk(element: ET.Element, parent_matrix: tuple[float, float, float, float, float, float]) -> None:
        local_matrix = _svg_transform_matrix(element.attrib.get("transform", ""))
        matrix = _svg_matrix_multiply(parent_matrix, local_matrix)
        children = list(element)
        title = next(
            ((child.text or "").strip() for child in children if _xml_local_name(child.tag) == "title"),
            "",
        )
        if title in expected:
            path_element = next((child for child in children if _xml_local_name(child.tag) == "path"), None)
            if path_element is None or not path_element.attrib.get("d"):
                return
            raw_points = _parse_svg_polyline_path(path_element.attrib["d"])
            matrix = _svg_matrix_multiply(
                matrix, _svg_transform_matrix(path_element.attrib.get("transform", ""))
            )
            scale_x = page_width / view_box[2]
            scale_y = page_height / view_box[3]
            converted = [
                (
                    (_svg_apply_matrix(matrix, point)[0] - view_box[0]) * scale_x,
                    page_height - (_svg_apply_matrix(matrix, point)[1] - view_box[1]) * scale_y,
                )
                for point in raw_points
            ]
            routes[expected[title]] = _normalize_rendered_polyline(converted)
            return
        for child in children:
            walk(child, matrix)

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return routes


def read_final_native_3d_state(state: dict[str, Any]) -> dict[str, Any]:
    """Replace transient COM values with values stored in the saved VSDX."""
    source = state.get("source_vsdx")
    if not source:
        return state
    vsdx = Path(str(source)).resolve()
    if not vsdx.is_file():
        raise SpecError(f"Final VSDX is missing: {vsdx}")
    with zipfile.ZipFile(vsdx) as archive:
        page_names = sorted(
            name for name in archive.namelist() if re.fullmatch(r"visio/pages/page\d+\.xml", name)
        )
        if not page_names:
            raise SpecError(f"No saved page XML in {vsdx}")
        roots = [ET.fromstring(archive.read(name)) for name in page_names]
    shapes: dict[str, ET.Element] = {}
    for root in roots:
        for element in root.iter():
            if _xml_local_name(element.tag) == "Shape" and element.attrib.get("NameU"):
                shapes[element.attrib["NameU"]] = element
    refreshed = json.loads(json.dumps(state))
    refreshed["source"] = "saved-vsdx-xml-readback"
    refreshed["source_vsdx_sha256"] = sha256_file(vsdx)
    for record in refreshed.get("shapes") or []:
        shape_id = str(record.get("id") or "")
        element = shapes.get("node_" + shape_id)
        if element is None:
            raise SpecError(f"Saved VSDX lacks projected shape '{shape_id}'.")
        cells = {child.attrib.get("N"): child for child in element if _xml_local_name(child.tag) == "Cell"}

        def value(name: str, default: float | None = None) -> float:
            cell = cells.get(name)
            if cell is None or "V" not in cell.attrib:
                if default is not None:
                    return default
                raise SpecError(f"Saved VSDX shape '{shape_id}' lacks {name} result.")
            return float(cell.attrib["V"])

        record["pin_x"] = value("PinX")
        record["pin_y"] = value("PinY")
        record["width"] = value("Width")
        record["height"] = value("Height")
        record["loc_pin_x"] = value("LocPinX")
        record["loc_pin_y"] = value("LocPinY")
        record["line_weight_in"] = value("LineWeight")
        record["angle_deg"] = math.degrees(value("Angle"))
        record["rotation_3d"] = {
            "x_deg": math.degrees(value("RotationXAngle")),
            "y_deg": math.degrees(value("RotationYAngle")),
            "z_deg": math.degrees(value("RotationZAngle")),
            "perspective_deg": math.degrees(value("Perspective", 0.0)),
            "type": int(round(value("RotationType"))),
            "keep_text_flat": bool(round(value("KeepTextFlat"))),
        }
        ports = {}
        for section in element:
            if _xml_local_name(section.tag) != "Section" or section.attrib.get("N") != "Connection":
                continue
            for row in section:
                if _xml_local_name(row.tag) != "Row" or not row.attrib.get("N"):
                    continue
                values = {
                    cell.attrib.get("N"): cell.attrib for cell in row if _xml_local_name(cell.tag) == "Cell"
                }
                if "X" in values and "Y" in values:
                    ports[row.attrib["N"]] = {
                        "x": float(values["X"]["V"]),
                        "y": float(values["Y"]["V"]),
                        "x_formula": values["X"].get("F", ""),
                        "y_formula": values["Y"].get("F", ""),
                    }
        record["ports"] = ports
    for connector in refreshed.get("connectors") or []:
        connector_id = str(connector.get("id") or "")
        element = shapes.get("connector_" + connector_id)
        if element is None:
            raise SpecError(f"Saved VSDX lacks connector '{connector_id}'.")
        cells = {child.attrib.get("N"): child for child in element if _xml_local_name(child.tag) == "Cell"}
        for axis in ("X", "Y"):
            cell = cells.get("End" + axis)
            if cell is None or "V" not in cell.attrib:
                raise SpecError(f"Saved VSDX connector '{connector_id}' lacks End{axis} result.")
            connector["end_" + axis.lower()] = float(cell.attrib["V"])
    return refreshed


def adapt_native_3d_svg(
    svg_path: Path,
    state: dict[str, Any],
    audit_path: Path | None = None,
) -> dict[str, Any]:
    """Project the native base face and its stroke from final saved VSDX state.

    Visio 16 preserves the native Rotation cells in VSDX and its PDF/PNG
    renderer, but exports the same front-facing rectangle to SVG.  The adapter
    consumes rotation/size values read back from the final VSDX object and
    transforms its original vector primitive.  Applying the affine projection
    to the primitive also projects its stroke; replacing only four vertices
    leaves the stroke at its unprojected SVG width.  Text and the surrounding
    Visio group remain native SVG elements.
    """
    svg_path = svg_path.resolve()
    tree = ET.parse(svg_path)
    root = tree.getroot()
    expected = {
        "node_" + re.sub(r"[^A-Za-z0-9_]", "_", str(record.get("id") or "")): record
        for record in state.get("shapes") or []
        if record.get("id")
    }
    records: list[dict[str, Any]] = []

    def walk(element: ET.Element) -> None:
        children = list(element)
        title = next(
            ((child.text or "").strip() for child in children if _xml_local_name(child.tag) == "title"),
            "",
        )
        record = expected.get(title)
        if record is not None:
            primitive = next(
                (
                    child
                    for child in children
                    if _xml_local_name(child.tag) in {"rect", "path", "polygon"}
                    and (
                        _xml_local_name(child.tag) == "rect"
                        or child.attrib.get("d")
                        or child.attrib.get("points")
                    )
                ),
                None,
            )
            if primitive is None:
                records.append({"id": record.get("id"), "status": "fail", "reason": "svg-vector-missing"})
                return
            adapter_version = primitive.attrib.get("data-visio-native-3d-adapter")
            if adapter_version == "analytic-r5-stroke-projected":
                records.append(
                    {
                        "id": record.get("id"),
                        "status": "native-vector-verified",
                        "rotation_3d": record.get("rotation_3d"),
                        "source": "prior-idempotent-adapter-pass",
                        "vector_element": _xml_local_name(primitive.tag),
                    }
                )
                return
            if adapter_version or primitive.attrib.get("vector-effect") == "non-scaling-stroke":
                records.append(
                    {"id": record.get("id"), "status": "fail", "reason": "svg-primitive-cannot-be-reprojected"}
                )
                return
            primitive_name = _xml_local_name(primitive.tag)
            if primitive_name == "rect":
                x = float(primitive.attrib.get("x", "0"))
                y = float(primitive.attrib.get("y", "0"))
                width = float(primitive.attrib.get("width", "0"))
                height = float(primitive.attrib.get("height", "0"))
                base_points = [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]
            elif primitive_name == "polygon":
                values = [
                    float(value)
                    for value in re.findall(
                        r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", primitive.attrib.get("points", "")
                    )
                ]
                if len(values) < 8 or len(values) % 2:
                    records.append({"id": record.get("id"), "status": "fail", "reason": "svg-polygon-invalid"})
                    return
                base_points = list(zip(values[0::2], values[1::2]))
            else:
                try:
                    base_points = _parse_svg_linear_path(primitive.attrib.get("d", ""), allow_close=True)
                except SpecError as error:
                    records.append(
                        {
                            "id": record.get("id"),
                            "status": "fail",
                            "reason": "svg-path-unsupported",
                            "detail": str(error),
                        }
                    )
                    return
                while len(base_points) > 1 and math.dist(base_points[0], base_points[-1]) <= 1e-7:
                    base_points = base_points[:-1]
            if len(base_points) != 4:
                records.append(
                    {
                        "id": record.get("id"),
                        "status": "fail",
                        "reason": "unsupported-planar-outline",
                        "point_count": len(base_points),
                    }
                )
                return
            xs = [point[0] for point in base_points]
            ys = [point[1] for point in base_points]
            x, y = min(xs), min(ys)
            width, height = max(xs) - x, max(ys) - y
            if width <= 0 or height <= 0:
                records.append({"id": record.get("id"), "status": "fail", "reason": "svg-outline-degenerate"})
                return
            projection_shape = {
                "id": record.get("id"),
                "kind": record.get("kind", "rectangle"),
                "width": number(record.get("width"), width / 72.0),
                "height": number(record.get("height"), height / 72.0),
                "rotation_3d": record.get("rotation_3d") or {},
            }
            (ux, uy), (vx, vy) = _sheet_3d_projection_basis(projection_shape)
            cx = x + width / 2.0
            cy = y + height / 2.0
            # The SVG contains the unprojected master geometry.  A
            # parallelogram's native shear is real base geometry; replacing it
            # with its bounding rectangle loses that distinction.  Project
            # all four actual vertices with the same basis used for ports.
            points = [
                (
                    cx + ux * (px - cx) - vx * (py - cy),
                    cy - uy * (px - cx) + vy * (py - cy),
                )
                for px, py in base_points
            ]
            max_delta = max(math.dist(before, after) for before, after in zip(base_points, points))
            if max_delta <= 0.01:
                records.append(
                    {
                        "id": record.get("id"),
                        "status": "native-vector-verified",
                        "rotation_3d": record.get("rotation_3d"),
                        "source": "contour-comparison",
                        "max_projection_delta_svg_units": round(max_delta, 6),
                        "vector_element": primitive_name,
                    }
                )
                return
            # SVG's affine matrix acts on the contour and the stroke together.
            # Keep the exported rect/path/polygon so a parallelogram's actual
            # master geometry and all native styling survive.  Compose a
            # primitive-local transform, if present, after the projection.
            projection_matrix = (
                ux,
                -uy,
                -vx,
                vy,
                cx - ux * cx + vx * cy,
                cy + uy * cx - vy * cy,
            )
            original_transform = primitive.attrib.get("transform", "")
            try:
                original_matrix = _svg_transform_matrix(original_transform)
            except SpecError as error:
                records.append(
                    {
                        "id": record.get("id"),
                        "status": "fail",
                        "reason": "svg-primitive-transform-unsupported",
                        "detail": str(error),
                    }
                )
                return
            combined_matrix = _svg_matrix_multiply(original_matrix, projection_matrix)
            primitive.set("transform", "matrix(" + " ".join(f"{value:.12g}" for value in combined_matrix) + ")")
            primitive.set("data-visio-native-3d-adapter", "analytic-r5-stroke-projected")
            records.append(
                {
                    "id": record.get("id"),
                    "status": "adapted",
                    "rotation_3d": record.get("rotation_3d"),
                    "source": "final-vsdx-readback",
                    "svg_points": [[round(px, 6), round(py, 6)] for px, py in points],
                    "source_vector_element": primitive_name,
                    "vector_element": primitive_name,
                    "stroke_projection": "primitive-affine-transform",
                    "projection_matrix": [round(value, 10) for value in projection_matrix],
                    "combined_matrix": [round(value, 10) for value in combined_matrix],
                    "max_projection_delta_svg_units": round(max_delta, 6),
                }
            )
            return
        for child in children:
            walk(child)

    walk(root)
    connector_audit = _normalize_svg_connector_paths_tree(
        root,
        [item for item in state.get("connectors") or [] if item.get("id")],
    )
    missing = sorted(
        str(record.get("id"))
        for title, record in expected.items()
        if not any(item.get("id") == record.get("id") for item in records)
    )
    for shape_id in missing:
        records.append({"id": shape_id, "status": "fail", "reason": "svg-shape-group-missing"})
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    audit = {
        "status": "pass"
        if all(record.get("status") in {"adapted", "native-vector-verified"} for record in records)
        and connector_audit.get("status") == "pass"
        else "fail",
        "svg_path": str(svg_path),
        "adapter": "visio16-parallel-type1-analytic-base-and-stroke-r5",
        "shape_count_expected": len(expected),
        "shape_count_adapted": sum(record.get("status") == "adapted" for record in records),
        "shape_count_native_vector_verified": sum(
            record.get("status") == "native-vector-verified" for record in records
        ),
        "shapes": records,
        "connectors": connector_audit,
    }
    if audit_path is not None:
        write_json(audit_path, audit)
    return audit


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _svg_transform_matrix(transform: str) -> tuple[float, float, float, float, float, float]:
    matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, arguments in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", transform or ""):
        values = [
            float(value) for value in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", arguments)
        ]
        transform_name = name.lower()
        if transform_name == "translate" and values:
            operation = (1.0, 0.0, 0.0, 1.0, values[0], values[1] if len(values) > 1 else 0.0)
        elif transform_name == "scale" and values:
            operation = (values[0], 0.0, 0.0, values[1] if len(values) > 1 else values[0], 0.0, 0.0)
        elif transform_name == "rotate" and values:
            angle = math.radians(values[0])
            rotation = (math.cos(angle), math.sin(angle), -math.sin(angle), math.cos(angle), 0.0, 0.0)
            if len(values) >= 3:
                to_center = (1.0, 0.0, 0.0, 1.0, values[1], values[2])
                from_center = (1.0, 0.0, 0.0, 1.0, -values[1], -values[2])
                operation = _svg_matrix_multiply(_svg_matrix_multiply(to_center, rotation), from_center)
            else:
                operation = rotation
        elif transform_name == "matrix" and len(values) == 6:
            operation = tuple(values)  # type: ignore[assignment]
        elif transform_name == "skewx" and values:
            operation = (1.0, 0.0, math.tan(math.radians(values[0])), 1.0, 0.0, 0.0)
        elif transform_name == "skewy" and values:
            operation = (1.0, math.tan(math.radians(values[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            raise SpecError(f"Unsupported SVG connector transform '{name}'.")
        matrix = _svg_matrix_multiply(matrix, operation)
    return matrix


def _svg_matrix_multiply(
    first: tuple[float, float, float, float, float, float],
    second: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float, float, float]:
    a1, b1, c1, d1, e1, f1 = first
    a2, b2, c2, d2, e2, f2 = second
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _svg_apply_matrix(
    matrix: tuple[float, float, float, float, float, float],
    point: tuple[float, float],
) -> tuple[float, float]:
    a, b, c, d, e, f = matrix
    return (a * point[0] + c * point[1] + e, b * point[0] + d * point[1] + f)


def _parse_svg_linear_path(path_data: str, *, allow_close: bool = False) -> list[tuple[float, float]]:
    tokens = re.findall(r"[A-Za-z]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", path_data)
    points: list[tuple[float, float]] = []
    index = 0
    command = ""
    current = (0.0, 0.0)
    while index < len(tokens):
        token = tokens[index]
        if token.isalpha():
            command = token
            index += 1
            if command in {"Z", "z"}:
                if not allow_close or not points:
                    raise SpecError("Closed SVG paths are not valid connector polylines.")
                points.append(points[0])
                command = ""
                continue
            if command not in {"M", "m", "L", "l", "H", "h", "V", "v"}:
                raise SpecError(f"Unsupported SVG connector path command '{command}'.")
            continue
        if not command:
            raise SpecError("SVG connector path begins without a command.")
        if command in {"M", "m", "L", "l"}:
            if index + 1 >= len(tokens) or tokens[index + 1].isalpha():
                raise SpecError("SVG connector path coordinate pair is incomplete.")
            x = float(tokens[index])
            y = float(tokens[index + 1])
            index += 2
            if command.islower():
                x += current[0]
                y += current[1]
            current = (x, y)
            points.append(current)
            if command == "M":
                command = "L"
            elif command == "m":
                command = "l"
        elif command in {"H", "h"}:
            x = float(tokens[index]) + (current[0] if command == "h" else 0.0)
            index += 1
            current = (x, current[1])
            points.append(current)
        elif command in {"V", "v"}:
            y = float(tokens[index]) + (current[1] if command == "v" else 0.0)
            index += 1
            current = (current[0], y)
            points.append(current)
    if len(points) < 2:
        raise SpecError("SVG connector path has fewer than two points.")
    return points


def _parse_svg_polyline_path(path_data: str) -> list[tuple[float, float]]:
    points = _parse_svg_linear_path(path_data, allow_close=False)
    return _dedupe_route_points(points, 1e-7)


def _format_svg_number(value: float) -> str:
    rendered = f"{value:.9f}".rstrip("0").rstrip(".")
    return "0" if rendered in {"", "-0"} else rendered


def _normalize_svg_connector_paths_tree(
    root: ET.Element, connectors: list[str | dict[str, Any]]
) -> dict[str, Any]:
    # Visio exports two distinct arrow path geometries: some end at the saved
    # EndX/EndY port, while others stop one marker setback short. Clone a
    # marker only for the former. An enforced entry direction says nothing
    # about marker setback: the latter need the original negative refX so the
    # rendered arrowhead advances from the raw path end to the glued port.
    marker_tip_corrections: list[dict[str, Any]] = []
    parents = {child: parent for parent in root.iter() for child in parent}
    markers = {
        item.attrib["id"]: item
        for item in root.iter()
        if _xml_local_name(item.tag) == "marker" and item.attrib.get("id")
    }
    css = "\n".join((item.text or "") for item in root.iter() if _xml_local_name(item.tag) == "style")
    view_box = [float(value) for value in root.attrib.get("viewBox", "").replace(",", " ").split()]
    width_match = re.fullmatch(r"\s*([0-9.]+)in\s*", root.attrib.get("width", ""))
    height_match = re.fullmatch(r"\s*([0-9.]+)in\s*", root.attrib.get("height", ""))
    page_extent = (
        (float(width_match.group(1)), float(height_match.group(1)))
        if width_match and height_match and len(view_box) == 4
        else None
    )

    def marker_id_for(path: ET.Element) -> str | None:
        for value in (path.attrib.get("style", ""), path.attrib.get("marker-end", "")):
            found = re.search(r"marker-end\s*:\s*url\(#([^)]+)\)|url\(#([^)]+)\)", value)
            if found:
                return found.group(1) or found.group(2)
        for css_class in path.attrib.get("class", "").split():
            rule = re.search(r"\." + re.escape(css_class) + r"\s*\{([^}]*)\}", css, re.S)
            if rule:
                found = re.search(r"marker-end\s*:\s*url\(#([^)]+)\)", rule.group(1))
                if found:
                    return found.group(1)
        return None

    def anchor_reviewed_marker(path: ET.Element, connector_id: str) -> None:
        marker_id = marker_id_for(path)
        if not marker_id or marker_id.endswith("-port-tip"):
            return
        marker = markers.get(marker_id)
        if marker is None:
            return
        arrow_type = next(
            (value for key, value in marker.attrib.items() if _xml_local_name(key) == "arrowType"), None
        )
        uses_lend4 = any(
            _xml_local_name(child.tag) == "use"
            and any(_xml_local_name(key) == "href" and value == "#lend4" for key, value in child.attrib.items())
            for child in marker
        )
        if arrow_type != "4" or not uses_lend4 or float(marker.attrib.get("refX", "0")) >= 0:
            return
        clone_id = marker_id + "-port-tip"
        if clone_id not in markers:
            clone = copy.deepcopy(marker)
            clone.set("id", clone_id)
            clone.set("refX", "0")
            parents[marker].append(clone)
            markers[clone_id] = clone
        style = path.attrib.get("style", "").rstrip("; ")
        path.set("style", (style + ";" if style else "") + f"marker-end:url(#{clone_id})")
        marker_tip_corrections.append(
            {
                "connector_id": connector_id,
                "source_marker": marker_id,
                "cloned_marker": clone_id,
                "source_refX": marker.attrib["refX"],
                "clone_refX": "0",
            }
        )

    definitions = {
        str(item.get("id") if isinstance(item, dict) else item): item
        if isinstance(item, dict)
        else {"id": str(item)}
        for item in connectors
        if (item.get("id") if isinstance(item, dict) else item)
    }
    expected = {
        "connector_" + re.sub(r"[^A-Za-z0-9_]", "_", connector_id): connector_id for connector_id in definitions
    }
    records: list[dict[str, Any]] = []

    def walk(element: ET.Element, parent_matrix: tuple[float, float, float, float, float, float]) -> None:
        local_matrix = _svg_transform_matrix(element.attrib.get("transform", ""))
        matrix = _svg_matrix_multiply(parent_matrix, local_matrix)
        children = list(element)
        title = next(
            ((child.text or "").strip() for child in children if _xml_local_name(child.tag) == "title"),
            "",
        )
        connector_id = expected.get(title)
        if connector_id is not None:
            path = next(
                (child for child in children if _xml_local_name(child.tag) == "path" and child.attrib.get("d")),
                None,
            )
            if path is None:
                records.append({"id": connector_id, "status": "fail", "reason": "svg-path-missing"})
                return
            try:
                raw_points = _parse_svg_linear_path(path.attrib["d"], allow_close=False)
            except SpecError as error:
                records.append(
                    {"id": connector_id, "status": "fail", "reason": "unsupported-path", "detail": str(error)}
                )
                return
            points: list[tuple[float, float]] = []
            removed_indices: list[int] = []
            for index, point in enumerate(raw_points):
                if points and math.dist(points[-1], point) <= 1e-7:
                    removed_indices.append(index)
                    continue
                points.append(point)
            if len(points) < 2:
                records.append(
                    {"id": connector_id, "status": "fail", "reason": "degenerate-after-normalization"}
                )
                return
            if removed_indices:
                path.set(
                    "d",
                    "M "
                    + " ".join(
                        f"{_format_svg_number(point[0])} {_format_svg_number(point[1])}"
                        if index == 0
                        else f"L {_format_svg_number(point[0])} {_format_svg_number(point[1])}"
                        for index, point in enumerate(points)
                    ),
                )
            # A path can have its own transform inside a transformed connector
            # group.  The marker follows this complete geometry, not merely
            # the group's transform.
            path_matrix = _svg_matrix_multiply(matrix, _svg_transform_matrix(path.attrib.get("transform", "")))
            terminal_before = _svg_apply_matrix(path_matrix, raw_points[-1])
            tangent_start = _svg_apply_matrix(path_matrix, points[-2])
            terminal_after = _svg_apply_matrix(path_matrix, points[-1])
            tangent = (terminal_after[0] - tangent_start[0], terminal_after[1] - tangent_start[1])
            definition = definitions[connector_id]
            saved_endpoint_delta_mm = None
            if page_extent and definition.get("end_x") is not None and definition.get("end_y") is not None:
                svg_end_page = (
                    (terminal_after[0] - view_box[0]) * page_extent[0] / view_box[2],
                    page_extent[1] - (terminal_after[1] - view_box[1]) * page_extent[1] / view_box[3],
                )
                saved_endpoint_delta_mm = (
                    math.dist(svg_end_page, (float(definition["end_x"]), float(definition["end_y"]))) * 25.4
                )
            if saved_endpoint_delta_mm is not None and saved_endpoint_delta_mm <= 0.05:
                anchor_reviewed_marker(path, connector_id)
            record = {
                "id": connector_id,
                "status": "normalized" if removed_indices else "unchanged",
                "removed_duplicate_indices": removed_indices,
                "terminal_duplicate_removed": bool(
                    removed_indices and removed_indices[-1] == len(raw_points) - 1
                ),
                "terminal_before": [round(value, 6) for value in terminal_before],
                "terminal_after": [round(value, 6) for value in terminal_after],
                "final_tangent": [round(value, 6) for value in tangent],
                "transform": element.attrib.get("transform", ""),
                "path_transform": path.attrib.get("transform", ""),
                "marker_end": path.attrib.get("marker-end") or path.attrib.get("style", ""),
                "saved_vsdx_end_delta_mm": round(saved_endpoint_delta_mm, 6)
                if saved_endpoint_delta_mm is not None
                else None,
            }
            if definition.get("enforce_port_entry_direction"):
                side = str(definition.get("to_side") or "").lower()
                expected_angle = {"left": 0.0, "right": 180.0, "top": 90.0, "bottom": -90.0}.get(side)
                if expected_angle is None:
                    record.update(status="fail", reason="target-port-side-missing")
                else:
                    actual_angle = math.degrees(math.atan2(tangent[1], tangent[0]))
                    error = abs((actual_angle - expected_angle + 180.0) % 360.0 - 180.0)
                    record.update(
                        target_port_side=side,
                        expected_tangent_degrees_y_down=expected_angle,
                        actual_tangent_degrees_y_down=round(actual_angle, 6),
                        terminal_direction_error_degrees=round(error, 6),
                        terminal_length_svg_units=round(math.hypot(*tangent), 6),
                    )
                    if math.hypot(*tangent) <= 1e-7 or error > 2.0:
                        record.update(status="fail", reason="target-port-entry-direction")
            records.append(record)
            return
        for child in children:
            walk(child, matrix)

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    found = {record["id"] for record in records}
    for connector_id in definitions:
        if connector_id not in found:
            records.append({"id": connector_id, "status": "fail", "reason": "svg-group-missing"})
    failed = [record for record in records if record.get("status") == "fail"]
    return {
        "status": "fail" if failed else "pass",
        "marker_tip_corrections": marker_tip_corrections,
        "connector_count_expected": len(definitions),
        "connector_count_inspected": len(records) - len(failed),
        "modified_count": sum(record.get("status") == "normalized" for record in records),
        "terminal_duplicate_count_removed": sum(
            bool(record.get("terminal_duplicate_removed")) for record in records
        ),
        "records": records,
    }


def normalize_svg_connector_paths(
    svg_path: Path,
    connector_ids: list[str | dict[str, Any]],
    audit_path: Path | None = None,
) -> dict[str, Any]:
    tree = ET.parse(svg_path)
    audit = _normalize_svg_connector_paths_tree(tree.getroot(), connector_ids)
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    audit["svg_path"] = str(svg_path.resolve())
    if audit_path is not None:
        write_json(audit_path, audit)
    return audit
