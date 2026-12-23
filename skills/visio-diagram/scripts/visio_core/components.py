"""Expand native components, normalize ports and validate group ownership."""

from __future__ import annotations

import math
from typing import Any

from .common import SpecError, _round, add_issue, as_list, number
from .geometry import _point_record, _shape_box


def apply_shape_transform_metadata(shape: dict[str, Any]) -> dict[str, Any]:
    item = dict(shape)
    transform_keys = {
        "angle",
        "rotation",
        "flip_x",
        "flip_y",
        "keep_text_upright",
        "text_upright",
        "rotation_3d",
    }
    if not any(key in item for key in transform_keys):
        return item
    angle = number(item.get("angle", item.get("rotation", 0)), 0)
    if not math.isfinite(angle):
        raise SpecError(f"Shape '{item.get('id')}' angle must be finite.")
    flip_x = bool(item.get("flip_x", False))
    flip_y = bool(item.get("flip_y", False))
    text_upright = bool(item.get("keep_text_upright", item.get("text_upright", True)))
    single_axis_flip = (flip_x and not flip_y) or (flip_y and not flip_x)
    relative_text_angle = angle if single_axis_flip else -angle
    item["angle"] = _round(angle, 6)
    item["flip_x"] = flip_x
    item["flip_y"] = flip_y
    item["keep_text_upright"] = text_upright
    item["transform"] = {
        "angle": _round(angle, 6),
        "flip_x": flip_x,
        "flip_y": flip_y,
        "text_upright": text_upright,
        "text_angle": 0.0 if text_upright else _round(angle, 6),
        "text_relative_angle": _round(relative_text_angle if text_upright else angle, 6),
        "text_flip_x": False if text_upright else flip_x,
        "text_flip_y": False if text_upright else flip_y,
    }
    rotation_3d = item.get("rotation_3d")
    if rotation_3d is not None:
        if not isinstance(rotation_3d, dict):
            raise SpecError(f"Shape '{item.get('id')}' rotation_3d must be an object.")
        normalized_3d: dict[str, Any] = {}
        for key in ("x_deg", "y_deg", "z_deg", "perspective_deg"):
            if key not in rotation_3d:
                continue
            value = number(rotation_3d[key])
            if not math.isfinite(value):
                raise SpecError(f"Shape '{item.get('id')}' rotation_3d.{key} must be finite.")
            normalized_3d[key] = _round(value % 360.0, 6)
        rotation_type = int(rotation_3d.get("type", 1))
        if rotation_type < 0 or rotation_type > 6:
            raise SpecError(f"Shape '{item.get('id')}' rotation_3d.type must be between 0 and 6.")
        normalized_3d["type"] = rotation_type
        normalized_3d["keep_text_flat"] = bool(rotation_3d.get("keep_text_flat", True))
        item["rotation_3d"] = normalized_3d
        if str(item.get("kind") or "rectangle").lower() in {"rectangle", "parallelogram"}:
            item.setdefault("ports", _sheet_3d_projected_ports(item))
            item["projection_3d"] = _sheet_3d_projection_record(item)
    return item


def _compile_shapes(shapes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compiled = []
    for shape in shapes:
        item = dict(shape)
        if item.get("kind") == "asset":
            continue
        compiled.append(item)
    return compiled


DRAW_LAYER_ORDER = {"background": 0, "content": 1, "foreground": 2}


def _shape_draw_layer(shape: dict[str, Any]) -> str:
    explicit = shape.get("draw_layer", shape.get("layer"))
    if explicit is None:
        return "background" if bool(shape.get("allows_children")) else "content"
    layer = str(explicit).strip().lower()
    if layer not in DRAW_LAYER_ORDER:
        raise SpecError(
            f"shape '{shape.get('id', '<unknown>')}' layer must be background, content, or foreground."
        )
    return layer


def _shape_z_index(shape: dict[str, Any]) -> int:
    raw = shape.get("z_index", 0)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(float(raw)):
        raise SpecError(f"shape '{shape.get('id', '<unknown>')}' z_index must be a finite number.")
    return int(raw)


def _order_shapes_for_render(shapes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    decorated: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for source_order, raw_shape in enumerate(shapes):
        shape = dict(raw_shape)
        layer = _shape_draw_layer(shape)
        z_index = _shape_z_index(shape)
        area = max(0.0, number(shape.get("width"), 0.0) * number(shape.get("height"), 0.0))
        area_key = -area if layer == "background" else 0.0
        key = (DRAW_LAYER_ORDER[layer], z_index, area_key, source_order)
        shape["layer"] = layer
        shape["z_index"] = z_index
        shape["_draw_order"] = {
            "layer": layer,
            "layer_rank": DRAW_LAYER_ORDER[layer],
            "z_index": z_index,
            "source_order": source_order,
        }
        decorated.append((key, shape))

    decorated.sort(key=lambda entry: entry[0])
    ordered = [shape for _, shape in decorated]
    for ordinal, shape in enumerate(ordered):
        shape["_draw_order"]["ordinal"] = ordinal
    return ordered


def _compile_connectors(connectors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(connector) for connector in connectors]


def _normalized_ports(shape: dict[str, Any]) -> dict[str, dict[str, float]]:
    raw_ports = shape.get("ports") or {}
    records: list[tuple[str, Any]] = []
    if isinstance(raw_ports, dict):
        records = [(str(name), value) for name, value in raw_ports.items()]
    elif isinstance(raw_ports, list):
        records = [
            (str(value.get("name") or value.get("id") or ""), value)
            for value in raw_ports
            if isinstance(value, dict)
        ]
    result: dict[str, dict[str, float]] = {}
    for name, raw in records:
        if not name or not isinstance(raw, dict):
            continue
        x = number(raw.get("x"))
        y = number(raw.get("y"))
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise SpecError(f"Shape '{shape.get('id')}' port '{name}' must use normalized x/y in [0,1].")
        port = {"x": _round(x, 6), "y": _round(y, 6)}
        for formula_key in ("x_formula", "y_formula"):
            formula = raw.get(formula_key)
            if formula is not None:
                formula = str(formula).strip()
                if not formula:
                    raise SpecError(f"Shape '{shape.get('id')}' port '{name}' {formula_key} must not be empty.")
                port[formula_key] = formula
        result[name] = port
    return result


def _resolve_named_ports(
    connectors: list[dict[str, Any]],
    shapes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    shape_by_id = {str(shape.get("id")): shape for shape in shapes if shape.get("id")}
    resolved: list[dict[str, Any]] = []
    for raw in connectors:
        connector = dict(raw)
        for endpoint in ("from", "to"):
            port_key = f"{endpoint}_port"
            anchor_key = f"{endpoint}_anchor"
            if not connector.get(port_key):
                continue
            shape_id = str(connector.get(endpoint) or "")
            shape = shape_by_id.get(shape_id)
            if not shape:
                raise SpecError(
                    f"Connector '{connector.get('id')}' references unknown {endpoint} shape '{shape_id}'."
                )
            ports = _normalized_ports(shape)
            port_name = str(connector[port_key])
            if port_name not in ports:
                raise SpecError(
                    f"Connector '{connector.get('id')}' references unknown port '{port_name}' on shape '{shape_id}'."
                )
            if anchor_key in connector:
                raise SpecError(
                    f"Connector '{connector.get('id')}' cannot combine {port_key} with {anchor_key}."
                )
            connector[anchor_key] = {key: ports[port_name][key] for key in ("x", "y")}
        resolved.append(connector)
    return resolved


def _resolve_projected_side_anchors(
    connectors: list[dict[str, Any]],
    shapes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    shape_by_id = {str(shape.get("id")): shape for shape in shapes if shape.get("id")}
    resolved: list[dict[str, Any]] = []
    for raw in connectors:
        connector = dict(raw)
        for endpoint in ("from", "to"):
            anchor_key = f"{endpoint}_anchor"
            side_key = f"{endpoint}_side"
            if anchor_key in connector:
                continue
            side_name = str(connector.get(side_key) or "auto").lower()
            if side_name not in {"left", "right", "top", "bottom"}:
                continue
            shape = shape_by_id.get(str(connector.get(endpoint) or ""))
            if not shape or not shape.get("rotation_3d"):
                continue
            ports = _normalized_ports(shape)
            if side_name in ports:
                connector[anchor_key] = {key: ports[side_name][key] for key in ("x", "y")}
        resolved.append(connector)
    return resolved


def _compile_components(components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    shapes: list[dict[str, Any]] = []
    for component in components:
        ctype = str(component.get("type", "panel")).replace("-", "_")
        if ctype in {"panel", "container", "group", "inset"}:
            shapes.append(_panel_shape(component))
            title = component.get("title")
            if title:
                shapes.append(
                    {
                        "id": f"{component['id']}_title",
                        "kind": "rectangle",
                        "text": title,
                        "x": number(component["x"]),
                        "y": number(component["y"]) + number(component["height"]) / 2 - 0.18,
                        "width": max(0.2, number(component["width"]) - 0.25),
                        "height": 0.22,
                        "fill": component.get("fill", "#FFFFFF"),
                        "line": component.get("fill", "#FFFFFF"),
                        "font_style": "bold",
                        "font_size": component.get("title_font_size", 8.5),
                        "intentional_overlap": True,
                    }
                )
        elif ctype in {"row", "column", "stack", "grid"}:
            shapes.extend(_collection_shapes(component, ctype))
        elif ctype == "legend":
            shapes.extend(_legend_shapes(component))
        elif ctype == "token_stream":
            shapes.extend(_token_stream_shapes(component))
        elif ctype == "tensor":
            shapes.extend(_tensor_component_shapes(component))
        elif ctype == "junction":
            shapes.append(_junction_component_shape(component))
        elif ctype == "sheet_3d":
            shapes.append(_sheet_3d_component_shape(component))
        else:
            raise SpecError(f"Unsupported component type: {ctype}")
    return shapes


def _component_style(component: dict[str, Any], fill: str) -> dict[str, Any]:
    return {
        "fill": fill,
        "line": component.get("line", "#1F2937"),
        "line_width": component.get("line_width", 0.7),
        "line_pattern": component.get("line_pattern", "solid"),
        "connector_obstacle": bool(component.get("connector_obstacle", False)),
    }


def _polygon_shape(
    shape_id: str,
    points: list[tuple[float, float]],
    component: dict[str, Any],
    fill: str,
    group_id: str,
    **extra: Any,
) -> dict[str, Any]:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    item = {
        "id": shape_id,
        "kind": "polygon",
        "points": [{"x": _round(x, 6), "y": _round(y, 6)} for x, y in points],
        "x": _round((min(xs) + max(xs)) / 2.0, 6),
        "y": _round((min(ys) + max(ys)) / 2.0, 6),
        "width": _round(max(xs) - min(xs), 6),
        "height": _round(max(ys) - min(ys), 6),
        "group_id": group_id,
        **_component_style(component, fill),
    }
    item.update(extra)
    return item


def _tensor_component_shapes(component: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand a tensor from one projection model into one native Visio group."""
    component_id = str(component.get("id") or "").strip()
    if not component_id:
        raise SpecError("tensor component requires id.")
    native_group_id = f"{component_id}__group"
    x = number(component.get("x"))
    y = number(component.get("y"))
    width = number(component.get("width"))
    height = number(component.get("height"))
    if width <= 0 or height <= 0:
        raise SpecError(f"Tensor component '{component_id}' width and height must be positive.")
    rows = max(1, int(component.get("rows", 4)))
    cols = max(1, int(component.get("cols", 4)))
    depth_layers = max(1, int(component.get("depth_layers", component.get("channels", 1))))
    depth_dx = number(component.get("depth_dx", min(width * 0.22, height * 0.28)))
    depth_dy = number(component.get("depth_dy", min(height * 0.16, width * 0.14)))
    front_fill = str(component.get("front_fill", component.get("fill", "#E5EEF8")))
    top_fill = str(component.get("top_fill", "#D7E8F8"))
    side_fill = str(component.get("side_fill", "#B8D4ED"))
    highlight_fill = str(component.get("highlight_fill", "#F59E9E"))
    highlights = {
        (int(item.get("row", -1)), int(item.get("col", -1)))
        for item in as_list(component.get("highlights"))
        if isinstance(item, dict)
    }
    top_highlights = {
        int(item.get("col", item)) if isinstance(item, dict) else int(item)
        for item in as_list(component.get("top_highlights"))
    }
    side_highlights = {
        int(item.get("row", item)) if isinstance(item, dict) else int(item)
        for item in as_list(component.get("side_highlights"))
    }
    depth_cells = int(component.get("depth_cells", 1))
    if depth_cells < 1:
        raise SpecError(f"Tensor component '{component_id}' depth_cells must be positive.")
    top_cell_mask = component.get("top_highlight_cells")
    side_cell_mask = component.get("side_highlight_cells")
    top_cells = {
        (int(item.get("depth", -1)), int(item.get("col", -1)))
        for item in as_list(top_cell_mask)
        if isinstance(item, dict)
    }
    side_cells = {
        (int(item.get("row", -1)), int(item.get("depth", -1)))
        for item in as_list(side_cell_mask)
        if isinstance(item, dict)
    }
    if top_cell_mask is not None and len(top_cells) != len(as_list(top_cell_mask)):
        raise SpecError(f"Tensor component '{component_id}' top_highlight_cells requires depth/col objects.")
    if side_cell_mask is not None and len(side_cells) != len(as_list(side_cell_mask)):
        raise SpecError(f"Tensor component '{component_id}' side_highlight_cells requires row/depth objects.")
    if any(depth < 0 or depth >= depth_cells or col < 0 or col >= cols for depth, col in top_cells):
        raise SpecError(f"Tensor component '{component_id}' top_highlight_cells is out of range.")
    if any(row < 0 or row >= rows or depth < 0 or depth >= depth_cells for row, depth in side_cells):
        raise SpecError(f"Tensor component '{component_id}' side_highlight_cells is out of range.")
    if any(col < 0 or col >= cols for col in top_highlights):
        raise SpecError(f"Tensor component '{component_id}' top_highlights contains an out-of-range column.")
    if any(row < 0 or row >= rows for row in side_highlights):
        raise SpecError(f"Tensor component '{component_id}' side_highlights contains an out-of-range row.")
    channel_fills = [str(value) for value in as_list(component.get("channel_fills"))]
    channel_layout = str(component.get("channel_layout", "offset")).strip().lower()
    if channel_layout not in {"offset", "adjacent"}:
        raise SpecError(f"Tensor component '{component_id}' channel_layout must be 'offset' or 'adjacent'.")
    left = x - width / 2.0
    bottom = y - height / 2.0
    right = x + width / 2.0
    top = y + height / 2.0
    dx = depth_dx
    dy = depth_dy
    shapes: list[dict[str, Any]] = []
    host = {
        "id": component_id,
        "kind": "rectangle",
        "x": _round(x + dx / 2.0, 6),
        "y": _round(y + dy / 2.0, 6),
        "width": _round(width + abs(dx), 6),
        "height": _round(height + abs(dy), 6),
        "fill": "none",
        "line": "#FFFFFF",
        "line_pattern": 0,
        "group_id": native_group_id,
        "semantic_type": component.get("semantic_type", "tensor"),
        "reference_id": component.get("reference_id"),
        "ports": component.get(
            "ports",
            {
                "left": {"x": 0.0, "y": 0.5},
                "right": {"x": 1.0, "y": 0.5},
                "top": {"x": 0.5, "y": 1.0},
                "bottom": {"x": 0.5, "y": 0.0},
            },
        ),
        "connector_obstacle": True,
        "allows_children": True,
    }
    shapes.append(host)
    if depth_layers > 1 and channel_layout == "offset":
        for layer in range(depth_layers - 1, 0, -1):
            fraction = layer / max(depth_layers - 1, 1)
            ox = dx * fraction
            oy = dy * fraction
            layer_fill = channel_fills[layer % len(channel_fills)] if channel_fills else front_fill
            shapes.append(
                _polygon_shape(
                    f"{component_id}_layer_{layer}",
                    [
                        (left + ox, bottom + oy),
                        (right + ox, bottom + oy),
                        (right + ox, top + oy),
                        (left + ox, top + oy),
                    ],
                    component,
                    layer_fill,
                    native_group_id,
                    connector_obstacle=False,
                )
            )
    cell_w = width / cols
    cell_h = height / rows
    if depth_layers > 1 and channel_layout == "adjacent":
        channel_w = width / depth_layers
        for layer in range(depth_layers):
            layer_left = left + layer * channel_w
            layer_fill = channel_fills[layer % len(channel_fills)] if channel_fills else front_fill
            shapes.append(
                _polygon_shape(
                    f"{component_id}_channel_{layer}",
                    [
                        (layer_left, bottom),
                        (layer_left + channel_w, bottom),
                        (layer_left + channel_w, top),
                        (layer_left, top),
                    ],
                    component,
                    layer_fill,
                    native_group_id,
                    connector_obstacle=False,
                )
            )
            if bool(component.get("show_faces", True)):
                shapes.append(
                    _polygon_shape(
                        f"{component_id}_channel_top_{layer}",
                        [
                            (layer_left, top),
                            (layer_left + channel_w, top),
                            (layer_left + channel_w + dx, top + dy),
                            (layer_left + dx, top + dy),
                        ],
                        component,
                        layer_fill,
                        native_group_id,
                        connector_obstacle=False,
                    )
                )
        if bool(component.get("show_faces", True)):
            side_fill_value = channel_fills[-1] if channel_fills else side_fill
            shapes.append(
                _polygon_shape(
                    f"{component_id}_channel_side",
                    [(right, bottom), (right + dx, bottom + dy), (right + dx, top + dy), (right, top)],
                    component,
                    side_fill_value,
                    native_group_id,
                    connector_obstacle=False,
                )
            )
    else:
        for row in range(rows):
            for col in range(cols):
                cell_left = left + col * cell_w
                cell_bottom = bottom + (rows - 1 - row) * cell_h
                fill = highlight_fill if (row, col) in highlights else front_fill
                shapes.append(
                    _polygon_shape(
                        f"{component_id}_front_r{row}_c{col}",
                        [
                            (cell_left, cell_bottom),
                            (cell_left + cell_w, cell_bottom),
                            (cell_left + cell_w, cell_bottom + cell_h),
                            (cell_left, cell_bottom + cell_h),
                        ],
                        component,
                        fill,
                        native_group_id,
                        connector_obstacle=False,
                    )
                )
    if bool(component.get("show_faces", True)) and not (depth_layers > 1 and channel_layout == "adjacent"):
        for depth in range(depth_cells):
            a, b = depth / depth_cells, (depth + 1) / depth_cells
            for col in range(cols):
                face_left = left + col * cell_w
                face_right = face_left + cell_w
                highlighted = (
                    (depth, col) in top_cells
                    if top_cell_mask is not None
                    else (col in top_highlights or (0, col) in highlights)
                )
                fill = highlight_fill if highlighted else top_fill
                shape_id = (
                    f"{component_id}_top_d{depth}_c{col}" if depth_cells > 1 else f"{component_id}_top_c{col}"
                )
                shapes.append(
                    _polygon_shape(
                        shape_id,
                        [
                            (face_left + dx * a, top + dy * a),
                            (face_right + dx * a, top + dy * a),
                            (face_right + dx * b, top + dy * b),
                            (face_left + dx * b, top + dy * b),
                        ],
                        component,
                        fill,
                        native_group_id,
                        connector_obstacle=False,
                    )
                )
            for row in range(rows):
                face_bottom = bottom + (rows - 1 - row) * cell_h
                highlighted = (
                    (row, depth) in side_cells
                    if side_cell_mask is not None
                    else (row in side_highlights or (row, cols - 1) in highlights)
                )
                fill = highlight_fill if highlighted else side_fill
                shape_id = (
                    f"{component_id}_side_r{row}_d{depth}" if depth_cells > 1 else f"{component_id}_side_r{row}"
                )
                shapes.append(
                    _polygon_shape(
                        shape_id,
                        [
                            (right + dx * a, face_bottom + dy * a),
                            (right + dx * b, face_bottom + dy * b),
                            (right + dx * b, face_bottom + cell_h + dy * b),
                            (right + dx * a, face_bottom + cell_h + dy * a),
                        ],
                        component,
                        fill,
                        native_group_id,
                        connector_obstacle=False,
                    )
                )
    if component.get("text"):
        label_inside = bool(component.get("label_inside", False))
        shapes.append(
            {
                "id": f"{component_id}_label",
                "kind": "rectangle",
                "text": component.get("text"),
                "x": _round(
                    x + number(component.get("label_x_offset", 0.0)) if label_inside else x + dx / 2.0, 6
                ),
                "y": _round(
                    y + number(component.get("label_y_offset", 0.0))
                    if label_inside
                    else bottom - number(component.get("label_offset", 0.16)),
                    6,
                ),
                "width": _round(
                    number(component.get("label_width", width)) if label_inside else width + abs(dx), 6
                ),
                "height": number(component.get("label_height", height if label_inside else 0.26)),
                "fill": component.get("label_fill", "none"),
                "line": "#FFFFFF",
                "line_pattern": 0,
                "group_id": native_group_id,
                "font_size": component.get("font_size", 8.0),
                "font_family": component.get("font_family", "Times New Roman"),
                "connector_obstacle": False,
            }
        )
    # Compound tensor faces intentionally overlap in projection. Declare only
    # the exact member pairs whose axis-aligned boxes have positive-area
    # overlap; this keeps the global overlap gate enabled.
    projected = [shape for shape in shapes if shape.get("kind") == "polygon"]
    for child in projected:
        reason = "The transparent semantic host owns this exact tensor face."
        host.setdefault("overlap_exceptions", []).append({"target_id": child["id"], "reason": reason})
        child.setdefault("overlap_exceptions", []).append({"target_id": host["id"], "reason": reason})
    for index, first in enumerate(projected):
        first_box = _shape_box(first)
        for second in projected[index + 1 :]:
            second_box = _shape_box(second)
            overlap_w = min(first_box[2], second_box[2]) - max(first_box[0], second_box[0])
            overlap_h = min(first_box[3], second_box[3]) - max(first_box[1], second_box[1])
            if overlap_w <= 1e-9 or overlap_h <= 1e-9:
                continue
            reason = "Projected faces are members of one parameterized tensor component."
            first.setdefault("overlap_exceptions", []).append({"target_id": second["id"], "reason": reason})
            second.setdefault("overlap_exceptions", []).append({"target_id": first["id"], "reason": reason})
    if bool(component.get("label_inside", False)):
        label = next((shape for shape in shapes if shape.get("id") == f"{component_id}_label"), None)
        if label is not None:
            for face in projected:
                reason = "The editable label is intentionally overlaid inside this tensor face."
                label.setdefault("overlap_exceptions", []).append({"target_id": face["id"], "reason": reason})
                face.setdefault("overlap_exceptions", []).append({"target_id": label["id"], "reason": reason})
    return shapes


def _junction_component_shape(component: dict[str, Any]) -> dict[str, Any]:
    component_id = str(component.get("id") or "").strip()
    if not component_id:
        raise SpecError("junction component requires id.")
    size = number(component.get("size", 0.02), 0.02)
    item = {
        "id": component_id,
        "kind": "ellipse",
        "x": number(component.get("x")),
        "y": number(component.get("y")),
        "width": number(component.get("width", size), size),
        "height": number(component.get("height", size), size),
        "fill": component.get("fill", "none"),
        "line": component.get("line", "#FFFFFF"),
        "line_pattern": component.get("line_pattern", 0),
        "semantic_type": component.get("semantic_type", "junction"),
        "junction": True,
        "ports": component.get("ports", {"common": {"x": 0.5, "y": 0.5}}),
        "connector_obstacle": False,
    }
    for key in ("reference_id", "reference_bbox", "reference_crop", "role", "label"):
        if key in component:
            item[key] = component[key]
    return item


def _sheet_3d_component_shape(component: dict[str, Any]) -> dict[str, Any]:
    component_id = str(component.get("id") or "").strip()
    if not component_id:
        raise SpecError("sheet_3d component requires id.")
    item = dict(component)
    item["id"] = component_id
    item["kind"] = component.get("kind", "rectangle")
    item["semantic_type"] = component.get("semantic_type", "projected_sheet")
    if "ports" not in item:
        item["ports"] = _sheet_3d_projected_ports(item)
    item["projection_3d"] = _sheet_3d_projection_record(item)
    return item


def _signed_degrees(value: Any) -> float:
    degrees = number(value, 0.0) % 360.0
    return degrees - 360.0 if degrees > 180.0 else degrees


def _sheet_3d_projection_basis(shape: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return the type-1 parallel planar basis in Visio page coordinates.

    In Visio's observed axis convention the local horizontal vector becomes
    (cos X, -sin X sin Y); the local vertical vector becomes (0, cos Y).
    This basis is the measured affine approximation. Visio 16 also shows a
    small contour change when Perspective changes under RotationType 1;
    nonzero Perspective is therefore subject to the independent native error
    audit and is not certified as exact by this formula.
    Rectangle and parallelogram masters share this transform but have different
    base geometry, handled by _sheet_3d_base_corners.
    """
    rotation = shape.get("rotation_3d") or {}
    rotation_type = int(rotation.get("type", 1))
    x_deg = _signed_degrees(rotation.get("x_deg", 0.0))
    y_deg = _signed_degrees(rotation.get("y_deg", 0.0))
    z_deg = _signed_degrees(rotation.get("z_deg", 0.0))
    kind = str(shape.get("kind") or "rectangle")
    if (
        kind not in {"rectangle", "parallelogram"}
        or rotation_type != 1
        or abs(z_deg) > 1e-6
        or not (-65.0 <= x_deg <= 0.0)
        or not (0.0 <= y_deg <= 80.0)
    ):
        raise SpecError(
            f"Shape '{shape.get('id')}' uses unsupported native 3-D projection "
            f"(kind={kind}, type={rotation_type}, x={x_deg}, y={y_deg}, z={z_deg})."
        )
    x = math.radians(x_deg)
    y = math.radians(y_deg)
    return ((math.cos(x), -math.sin(x) * math.sin(y)), (0.0, math.cos(y)))


def _sheet_3d_base_corners(shape: dict[str, Any]) -> list[tuple[float, float]]:
    """Unrotated local face relative to Pin, with native master shear."""
    width = number(shape.get("width"))
    height = number(shape.get("height"))
    if width <= 0 or height <= 0:
        raise SpecError(f"Shape '{shape.get('id')}' has a nonpositive projected-sheet size.")
    shear = 0.18 if str(shape.get("kind") or "rectangle") == "parallelogram" else 0.0
    # bottom-left, bottom-right, top-right, top-left
    return [
        (-0.5 * width, -0.5 * height),
        ((0.5 - shear) * width, -0.5 * height),
        (0.5 * width, 0.5 * height),
        ((-0.5 + shear) * width, 0.5 * height),
    ]


def _sheet_3d_local_corners(shape: dict[str, Any]) -> list[tuple[float, float]]:
    (ux, uy), (vx, vy) = _sheet_3d_projection_basis(shape)
    return [(ux * x + vx * y, uy * x + vy * y) for x, y in _sheet_3d_base_corners(shape)]


def _sheet_3d_projection_record(shape: dict[str, Any]) -> dict[str, Any]:
    (ux, uy), (vx, vy) = _sheet_3d_projection_basis(shape)
    x = number(shape.get("x"))
    y = number(shape.get("y"))
    corners = [(x + px, y + py) for px, py in _sheet_3d_local_corners(shape)]
    return {
        "model": "visio16-parallel-type1-analytic-base-geometry-r4",
        "basis_u": {"x": _round(ux, 6), "y": _round(uy, 6)},
        "basis_v": {"x": _round(vx, 6), "y": _round(vy, 6)},
        "corners": [_point_record(point) for point in corners],
        "support": {
            "rotation_type": 1,
            "kinds": ["rectangle", "parallelogram"],
            "x_deg": [-65, 0],
            "y_deg": [0, 80],
            "z_deg": 0,
            "perspective_deg": "empirically_changes_native_contour; not modeled by affine basis",
        },
    }


def _sheet_3d_projected_ports(shape: dict[str, Any]) -> dict[str, dict[str, float]]:
    ports: dict[str, dict[str, Any]] = _sheet_3d_projected_ports_numeric(shape)
    kind = str(shape.get("kind") or "rectangle")
    half_horizontal = 0.41 if kind == "parallelogram" else 0.5
    top_shift = 0.09 if kind == "parallelogram" else 0.0
    c = "COS(RotationXAngle)"
    s = "SIN(RotationXAngle)*SIN(RotationYAngle)"
    cy = "COS(RotationYAngle)"
    formulas = {
        "left": (f"Width*(0.5-{half_horizontal}*{c})+LineWeight/2", f"Height/2+{half_horizontal}*Width*{s}"),
        "right": (f"Width*(0.5+{half_horizontal}*{c})-LineWeight/2", f"Height/2-{half_horizontal}*Width*{s}"),
        "top": (f"Width*(0.5+{top_shift}*{c})", f"Height/2+Height*{cy}/2-{top_shift}*Width*{s}-LineWeight/2"),
        "bottom": (
            f"Width*(0.5-{top_shift}*{c})",
            f"Height/2-Height*{cy}/2+{top_shift}*Width*{s}+LineWeight/2",
        ),
    }
    for side, (x_formula, y_formula) in formulas.items():
        ports[side]["x_formula"] = x_formula
        ports[side]["y_formula"] = y_formula
    return ports


def _sheet_3d_projected_ports_numeric(shape: dict[str, Any]) -> dict[str, dict[str, float]]:
    corners = _sheet_3d_local_corners(shape)
    width = number(shape.get("width"))
    height = number(shape.get("height"))
    mids = {
        "left": ((corners[0][0] + corners[3][0]) / 2, (corners[0][1] + corners[3][1]) / 2),
        "right": ((corners[1][0] + corners[2][0]) / 2, (corners[1][1] + corners[2][1]) / 2),
        "top": ((corners[2][0] + corners[3][0]) / 2, (corners[2][1] + corners[3][1]) / 2),
        "bottom": ((corners[0][0] + corners[1][0]) / 2, (corners[0][1] + corners[1][1]) / 2),
    }
    inset_in = number(shape.get("line_width", 0.7), 0.7) / 144.0
    mids["left"] = (mids["left"][0] + inset_in, mids["left"][1])
    mids["right"] = (mids["right"][0] - inset_in, mids["right"][1])
    mids["top"] = (mids["top"][0], mids["top"][1] - inset_in)
    mids["bottom"] = (mids["bottom"][0], mids["bottom"][1] + inset_in)
    return {
        side: {"x": _round(0.5 + point[0] / width, 9), "y": _round(0.5 + point[1] / height, 9)}
        for side, point in mids.items()
    }


def _panel_shape(component: dict[str, Any]) -> dict[str, Any]:
    item = {
        "id": component["id"],
        "kind": component.get("kind", "rounded_rectangle"),
        "role": component.get("role", "process"),
        "x": number(component["x"]),
        "y": number(component["y"]),
        "width": number(component["width"]),
        "height": number(component["height"]),
        "fill": component.get("fill", "#FFFFFF"),
        "line": component.get("line", "#6B7280"),
        "line_width": component.get("line_width", 0.7),
        "rounding": component.get("rounding", 0.05),
        "allows_children": True,
    }
    for field in ("reference_id", "group_id", "container_id"):
        if component.get(field):
            item[field] = component[field]
    return item


def _collection_shapes(component: dict[str, Any], ctype: str) -> list[dict[str, Any]]:
    items = as_list(component.get("items"))
    if not items:
        return []
    x = number(component["x"])
    y = number(component["y"])
    width = number(component["width"])
    height = number(component["height"])
    gap = number(component.get("gap", 0.08), 0.08)
    cols = int(component.get("columns", len(items) if ctype == "row" else 1))
    if ctype in {"column", "stack"}:
        cols = 1
    if ctype == "grid":
        cols = max(1, cols)
    rows = math.ceil(len(items) / cols)
    cell_width = (width - gap * (cols - 1)) / cols
    cell_height = (height - gap * (rows - 1)) / rows
    shapes = []
    left = x - width / 2
    top = y + height / 2
    for index, item in enumerate(items):
        item = item if isinstance(item, dict) else {"text": str(item)}
        row = index // cols
        col = index % cols
        cx = left + cell_width / 2 + col * (cell_width + gap)
        cy = top - cell_height / 2 - row * (cell_height + gap)
        shape = {
            "id": item.get("id", f"{component['id']}_{index + 1}"),
            "kind": item.get("kind", "rounded_rectangle"),
            "role": item.get("role", component.get("role", "process")),
            "text": item.get("text", ""),
            "x": _round(cx, 4),
            "y": _round(cy, 4),
            "width": _round(number(item.get("width"), cell_width), 4),
            "height": _round(number(item.get("height"), cell_height), 4),
            "fill": item.get("fill", component.get("item_fill", "#FFFFFF")),
            "line": item.get("line", component.get("item_line", "#6B7280")),
            "line_width": item.get("line_width", component.get("line_width", 0.65)),
            "font_size": item.get("font_size", component.get("font_size", 8.0)),
            "rounding": item.get("rounding", component.get("rounding", 0.04)),
        }
        # Repeated components must not erase the identity and rich-text
        # semantics of their children.  In particular, token streams need
        # stable IDs and optional formula runs so connectors can target a real
        # token rather than a generic strip placeholder.
        for field in (
            "reference_id",
            "group_id",
            "container_id",
            "semantic_type",
            "formula",
            "font_color",
            "font_family",
            "asian_font_family",
            "complex_font_family",
            "font_style",
            "bold",
            "align",
            "vertical_align",
            "line_pattern",
            "text_margin",
            "connector_obstacle",
            "allows_children",
            "angle",
            "rotation",
            "flip_x",
            "flip_y",
            "keep_text_upright",
            "overlap_exceptions",
        ):
            if field in item:
                shape[field] = item[field]
        shapes.append(shape)
    return shapes


def _legend_shapes(component: dict[str, Any]) -> list[dict[str, Any]]:
    entries = as_list(component.get("items"))
    shapes: list[dict[str, Any]] = []
    x = number(component["x"])
    y = number(component["y"])
    row_h = number(component.get("row_height", 0.2), 0.2)
    for index, entry in enumerate(entries):
        entry = entry if isinstance(entry, dict) else {"label": str(entry)}
        cy = y - index * row_h
        shapes.append(
            {
                "id": entry.get("id", f"{component['id']}_swatch_{index + 1}"),
                "kind": "rectangle",
                "x": x,
                "y": cy,
                "width": 0.12,
                "height": 0.12,
                "fill": entry.get("color", "#888888"),
                "line": entry.get("color", "#888888"),
            }
        )
        shapes.append(
            {
                "id": f"{component['id']}_label_{index + 1}",
                "kind": "rectangle",
                "text": entry.get("label", ""),
                "x": x + number(component.get("label_offset", 0.45), 0.45),
                "y": cy,
                "width": number(component.get("label_width", 0.7), 0.7),
                "height": row_h,
                "fill": "none",
                "line": "none",
                "align": "left",
                "font_size": component.get("font_size", 7.5),
            }
        )
    return shapes


def _token_stream_shapes(component: dict[str, Any]) -> list[dict[str, Any]]:
    tokens = as_list(component.get("tokens") or component.get("items"))
    component = dict(component)
    background_shapes: list[dict[str, Any]] = []
    background_fill = component.get("background_fill")
    if background_fill:
        # Token strips often need pale semantic whitespace behind the chips.
        # Emit this first so the independently editable token shapes remain
        # on top; a later static container must not paint over them.
        background_shapes.append(
            {
                "id": component.get("background_id", f"{component['id']}_background"),
                "kind": component.get("background_kind", "rounded_rectangle"),
                "role": component.get("role", "data"),
                "x": number(component["x"]),
                "y": number(component["y"]),
                "width": number(component["width"]),
                "height": number(component["height"]),
                "fill": background_fill,
                "line": component.get("background_line", background_fill),
                "line_width": component.get("background_line_width", 0.5),
                "rounding": component.get("background_rounding", component.get("rounding", 0.04)),
                "connector_obstacle": False,
                # The pale strip is the editable semantic parent of its
                # token chips.  Marking that containment explicitly keeps
                # publication overlap checks from mistaking the intended
                # background relationship for a collision.
                "allows_children": True,
            }
        )
    normalized_tokens: list[dict[str, Any]] = []
    for index, token in enumerate(tokens, 1):
        item = dict(token) if isinstance(token, dict) else {"text": str(token)}
        item.setdefault("id", f"{component['id']}_token_{index}")
        item.setdefault("kind", "token")
        item.setdefault("text", "")
        item.setdefault("fill", component.get("item_fill", "#EEF2FF"))
        item.setdefault("line", component.get("item_line", "#64748B"))
        item.setdefault("role", component.get("role", "process"))
        item.setdefault("semantic_type", "token")
        normalized_tokens.append(item)
    component["items"] = normalized_tokens
    component.setdefault("gap", 0.04)
    return background_shapes + _collection_shapes(component, "row")


def _compile_groups(
    source: dict[str, Any], compiled: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    issues: list[dict[str, Any]] = []
    shape_ids = {str(shape.get("id")) for shape in compiled.get("shapes") or [] if shape.get("id")}
    # Imported assets are first-class group members: they become native picture
    # shapes on the page, so a semantic module that owns a photo must be able to
    # list it.  Without this the group silently omits its images and moving the
    # module leaves them behind.
    shape_ids |= {
        str(instance.get("id"))
        for instance in (source.get("asset_instances") or compiled.get("asset_instances") or [])
        if isinstance(instance, dict) and instance.get("id")
    }
    groups: dict[str, dict[str, Any]] = {}
    native_rank = {
        str(shape.get("id")): (
            int((shape.get("_draw_order") or {}).get("layer_rank", DRAW_LAYER_ORDER[_shape_draw_layer(shape)])),
            int((shape.get("_draw_order") or {}).get("z_index", _shape_z_index(shape))),
            int((shape.get("_draw_order") or {}).get("ordinal", index)),
        )
        for index, shape in enumerate(compiled.get("shapes") or [])
        if isinstance(shape, dict) and shape.get("id")
    }
    asset_rank: dict[str, tuple[int, int, int]] = {}
    for index, instance in enumerate(as_list(source.get("asset_instances"))):
        if not isinstance(instance, dict) or not instance.get("id"):
            continue
        layer = str(instance.get("layer", "content")).strip().lower()
        if layer not in DRAW_LAYER_ORDER:
            layer = "content"
        raw_z = instance.get("z_index", 0)
        z_index = int(raw_z) if isinstance(raw_z, (int, float)) and not isinstance(raw_z, bool) else 0
        asset_rank[str(instance["id"])] = (DRAW_LAYER_ORDER[layer], z_index, len(native_rank) + index)

    for raw_group in as_list(source.get("groups")):
        if not isinstance(raw_group, dict):
            add_issue(issues, "group-invalid", "critical", "Group declaration must be an object.")
            continue
        group_id = str(raw_group.get("id") or "").strip()
        if not group_id:
            add_issue(issues, "group-id-missing", "critical", "Group declaration requires id.")
            continue
        if group_id in groups:
            add_issue(issues, "group-duplicate", "critical", "Duplicate group declaration.", group_id=group_id)
            continue
        groups[group_id] = {
            "id": group_id,
            "members": [],
            "parent": raw_group.get("parent") or raw_group.get("parent_id"),
            "reference_id": raw_group.get("reference_id"),
            "kind": raw_group.get("kind", "group"),
            "source": "declared",
        }
        for member in as_list(raw_group.get("members")):
            member_id = str(member).strip()
            if member_id:
                groups[group_id]["members"].append(member_id)

    for shape in compiled.get("shapes") or []:
        shape_id = str(shape.get("id") or "")
        group_id = str(shape.get("group_id") or shape.get("container_id") or "").strip()
        if not shape_id or not group_id:
            continue
        groups.setdefault(
            group_id,
            {
                "id": group_id,
                "members": [],
                "parent": None,
                "reference_id": None,
                "kind": "group",
                "source": "implicit",
            },
        )
        if shape_id not in groups[group_id]["members"]:
            groups[group_id]["members"].append(shape_id)

    member_owner: dict[str, str] = {}
    for group_id, group in groups.items():
        parent = str(group.get("parent") or "").strip()
        if parent:
            if parent == group_id:
                add_issue(issues, "group-cycle", "critical", "Group cannot parent itself.", group_id=group_id)
            elif parent not in groups:
                add_issue(
                    issues,
                    "group-missing-parent",
                    "critical",
                    "Group parent does not exist.",
                    group_id=group_id,
                    parent=parent,
                )
        unique_members = []
        for member_id in list(dict.fromkeys(str(member) for member in group.get("members", []))):
            if member_id in groups:
                add_issue(
                    issues,
                    "group-illegal-nesting",
                    "critical",
                    "Nested groups must use parent, not members.",
                    group_id=group_id,
                    member=member_id,
                )
                continue
            if member_id not in shape_ids:
                add_issue(
                    issues,
                    "group-missing-member",
                    "critical",
                    "Group references nonexistent shape.",
                    group_id=group_id,
                    member=member_id,
                )
                continue
            owner = member_owner.get(member_id)
            if owner and owner != group_id:
                add_issue(
                    issues,
                    "group-duplicate-ownership",
                    "critical",
                    "Shape cannot be owned by multiple groups.",
                    shape_id=member_id,
                    groups=[owner, group_id],
                )
                continue
            member_owner[member_id] = group_id
            unique_members.append(member_id)
        group["members"] = unique_members

    for group_id in list(groups):
        seen = set()
        current = group_id
        while current:
            if current in seen:
                add_issue(issues, "group-cycle", "critical", "Group nesting is cyclic.", group_id=group_id)
                break
            seen.add(current)
            current = str(groups.get(current, {}).get("parent") or "")

    def depth(group_id: str) -> int:
        value = 0
        current = str(groups[group_id].get("parent") or "")
        while current in groups:
            value += 1
            current = str(groups[current].get("parent") or "")
        return value

    compiled_groups = []
    for group_id in sorted(groups, key=depth):
        group = groups[group_id]
        members = group.get("members", [])
        draw_members = sorted(
            members,
            key=lambda member_id: native_rank.get(
                member_id,
                asset_rank.get(member_id, (DRAW_LAYER_ORDER["content"], 0, len(native_rank) + len(asset_rank))),
            ),
        )
        compiled_groups.append(
            {
                "id": group_id,
                "members": members,
                "draw_members": draw_members,
                "parent": group.get("parent"),
                "reference_id": group.get("reference_id"),
                "kind": group.get("kind", "group"),
                "depth": depth(group_id),
            }
        )
    return compiled_groups, issues
