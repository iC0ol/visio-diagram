"""Shape bounds, ports and segment operations in Visio page coordinates."""

from __future__ import annotations

import math
from typing import Any

from .common import number


def _point_record(point: tuple[float, float]) -> dict[str, float]:
    return {"x": round(float(point[0]), 6), "y": round(float(point[1]), 6)}


def _shape_box(shape: dict[str, Any]) -> tuple[float, float, float, float]:
    x = number(shape.get("x"))
    y = number(shape.get("y"))
    width, height = _shape_axis_aligned_dimensions(shape)
    return (x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def _shape_axis_aligned_dimensions(shape: dict[str, Any]) -> tuple[float, float]:
    width = number(shape.get("width"))
    height = number(shape.get("height"))
    angle = math.radians(number(shape.get("angle", shape.get("rotation", 0)), 0))
    cosine = abs(math.cos(angle))
    sine = abs(math.sin(angle))
    return (width * cosine + height * sine, width * sine + height * cosine)


def _connector_segments(
    connector: dict[str, Any],
    shapes: dict[str, dict[str, Any]],
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    from_shape = shapes.get(str(connector.get("from")))
    to_shape = shapes.get(str(connector.get("to")))
    if not from_shape or not to_shape:
        return []
    resolved_points = connector.get("resolved_points")
    if resolved_points:
        points = [(number(point.get("x")), number(point.get("y"))) for point in resolved_points]
    else:
        waypoints = connector.get("waypoints") or []
        if str(connector.get("route") or "auto").lower() == "orthogonal" and not waypoints:
            return []
        points = [
            _connector_endpoint(from_shape, connector.get("from_anchor"), connector.get("from_side")),
            *[(number(point.get("x")), number(point.get("y"))) for point in waypoints],
            _connector_endpoint(to_shape, connector.get("to_anchor"), connector.get("to_side")),
        ]
    return list(zip(points, points[1:]))


def _connector_endpoint(shape: dict[str, Any], anchor: Any, side: Any) -> tuple[float, float]:
    x = number(shape.get("x"))
    y = number(shape.get("y"))
    width = number(shape.get("width"))
    height = number(shape.get("height"))
    if anchor:
        anchor_x = number(anchor.get("x"))
        anchor_y = number(anchor.get("y"))
    else:
        anchor_x, anchor_y = {
            "left": (0.0, 0.5),
            "right": (1.0, 0.5),
            "top": (0.5, 1.0),
            "bottom": (0.5, 0.0),
        }.get(str(side or "auto").lower(), (0.5, 0.5))
    local_x = (anchor_x - 0.5) * width
    local_y = (anchor_y - 0.5) * height
    if bool(shape.get("flip_x", False)):
        local_x *= -1
    if bool(shape.get("flip_y", False)):
        local_y *= -1
    angle = math.radians(number(shape.get("angle", shape.get("rotation", 0)), 0))
    cosine = math.cos(angle)
    sine = math.sin(angle)
    return (
        x + local_x * cosine - local_y * sine,
        y + local_x * sine + local_y * cosine,
    )


def _segment_intersects_box(
    a: tuple[float, float],
    b: tuple[float, float],
    box: tuple[float, float, float, float],
) -> bool:
    left, bottom, right, top = box
    if left < a[0] < right and bottom < a[1] < top:
        return True
    if left < b[0] < right and bottom < b[1] < top:
        return True
    edges = [
        ((left, bottom), (right, bottom)),
        ((right, bottom), (right, top)),
        ((right, top), (left, top)),
        ((left, top), (left, bottom)),
    ]
    return any(_segments_intersect(a, b, edge[0], edge[1]) for edge in edges)


def _segments_intersect(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    def orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on_segment(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> bool:
        return min(p[0], r[0]) <= q[0] <= max(p[0], r[0]) and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])

    o1 = orient(a, b, c)
    o2 = orient(a, b, d)
    o3 = orient(c, d, a)
    o4 = orient(c, d, b)
    eps = 1e-9
    if abs(o1) < eps and on_segment(a, c, b):
        return True
    if abs(o2) < eps and on_segment(a, d, b):
        return True
    if abs(o3) < eps and on_segment(c, a, d):
        return True
    if abs(o4) < eps and on_segment(c, b, d):
        return True
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)
