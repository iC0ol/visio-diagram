"""Compare rendered connector geometry against compiled routes and visible arrows."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from .common import add_issue, as_list, number
from .geometry import (
    _connector_endpoint,
    _connector_segments,
    _point_record,
    _segment_intersects_box,
    _shape_box,
)
from .policy import ROUTING_PUBLICATION_FLOORS
from .routing import (
    _boxes_intersect,
    _collinear_overlap_length,
    _collinear_overlap_segment,
    _direction_axis,
    _manhattan,
    _normalize_rendered_polyline,
    _route_backtracking_points,
    _route_orthogonal_connector,
    _route_self_intersections,
    _routing_obstacles,
    _segment_inside_box,
    _segment_is_axis_aligned,
)
from .svg import extract_svg_connector_geometry


def connector_geometry_issues(compiled_spec: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    shapes = {str(shape.get("id")): shape for shape in compiled_spec.get("shapes") or [] if shape.get("id")}
    boxes = {shape_id: _shape_box(shape) for shape_id, shape in shapes.items()}
    connector_paths: list[tuple[dict[str, Any], list[tuple[tuple[float, float], tuple[float, float]]]]] = []
    for connector in compiled_spec.get("connectors") or []:
        path = _connector_segments(connector, shapes)
        connector_paths.append((connector, path))
        from_id = str(connector.get("from"))
        to_id = str(connector.get("to"))
        if not path and str(connector.get("route") or "auto").lower() == "orthogonal":
            add_issue(
                issues,
                "connector-route-unresolved",
                "critical",
                "Dynamic orthogonal route has no deterministic resolved polyline for static certification.",
                connector_id=connector.get("id"),
            )
            continue
        for shape_id, box in boxes.items():
            if shape_id in {from_id, to_id}:
                continue
            if shapes[shape_id].get("allows_children") or shapes[shape_id].get("connector_obstacle") is False:
                continue
            for segment in path:
                if _segment_intersects_box(segment[0], segment[1], box):
                    if _routing_exception_applies(
                        connector,
                        "node_pass_through",
                        shape_id,
                        [segment],
                        target_box=box,
                    ):
                        break
                    add_issue(
                        issues,
                        "connector-through-node",
                        "critical",
                        f"Connector '{connector.get('id', from_id + '->' + to_id)}' crosses node '{shape_id}'.",
                        connector_id=connector.get("id"),
                        shape_id=shape_id,
                    )
                    break
    for first_index in range(len(connector_paths)):
        first_connector, first_path = connector_paths[first_index]
        for second_index in range(first_index + 1, len(connector_paths)):
            second_connector, second_path = connector_paths[second_index]
            first_id = str(first_connector.get("id") or "")
            second_id = str(second_connector.get("id") or "")
            overlaps = [
                (a, b, _collinear_overlap_length(a, b), _collinear_overlap_segment(a, b))
                for a in first_path
                for b in second_path
                if _collinear_overlap_length(a, b) > ROUTING_PUBLICATION_FLOORS["overlap_tolerance_in"]
            ]
            if overlaps:
                overlap_length = sum(item[2] for item in overlaps)
                affected = [item[3] for item in overlaps if item[3] is not None]
                allowed = _shared_trunk_exception_applies(
                    first_connector, second_id, affected, overlap_length
                ) or _shared_trunk_exception_applies(
                    second_connector,
                    first_id,
                    affected,
                    overlap_length,
                )
                if not allowed:
                    add_issue(
                        issues,
                        "connector-overlap",
                        "critical",
                        "Connectors share an undeclared collinear segment.",
                        connector_ids=[first_connector.get("id"), second_connector.get("id")],
                        overlap_length=round(overlap_length, 6),
                    )
                continue
            shared = {first_connector.get("from"), first_connector.get("to")} & {
                second_connector.get("from"),
                second_connector.get("to"),
            }
            if shared:
                continue
            crossings = _proper_segment_crossings(first_path, second_path)
            if crossings:
                crossing_points = [
                    (
                        (number(item["point"]["x"]), number(item["point"]["y"])),
                        (number(item["point"]["x"]), number(item["point"]["y"])),
                    )
                    for item in crossings
                ]
                if _routing_exception_applies(
                    first_connector, "crossing", second_id, crossing_points
                ) or _routing_exception_applies(
                    second_connector,
                    "crossing",
                    first_id,
                    crossing_points,
                ):
                    continue
                add_issue(
                    issues,
                    "connector-crossing",
                    "critical",
                    "Connectors cross without intentional_crossing.",
                    connector_ids=[first_connector.get("id"), second_connector.get("id")],
                )
    return issues


def rendered_connector_routing_audit(
    compiled_spec: dict[str, Any],
    export_paths: list[str],
    connector_visibility: dict[str, Any] | None,
) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    connectors = list(compiled_spec.get("connectors") or [])
    shapes = {str(shape.get("id")): shape for shape in compiled_spec.get("shapes") or [] if shape.get("id")}
    page = compiled_spec.get("page") or {}
    publication = (compiled_spec.get("_quality_policy") or {}).get("profile") == "publication"
    svg_paths = [Path(path) for path in export_paths if Path(path).suffix.lower() == ".svg"]
    svg_path = next((path for path in svg_paths if path.exists() and path.stat().st_size > 0), None)
    rendered: dict[str, list[tuple[float, float]]] = {}
    geometry_error = None
    if svg_path is None:
        geometry_error = "No nonempty SVG export is available for connector route inspection."
    else:
        try:
            rendered = extract_svg_connector_geometry(svg_path, compiled_spec)
        except Exception as exc:
            geometry_error = f"SVG connector geometry could not be inspected: {exc}"
    if geometry_error:
        add_issue(
            issues,
            "connector-rendered-geometry-missing",
            "critical",
            geometry_error,
            path=str(svg_path) if svg_path else None,
        )

    visibility_map = {
        str(record.get("id")): record
        for record in (connector_visibility or {}).get("connectors") or []
        if record.get("id")
    }
    records: list[dict[str, Any]] = []
    record_map: dict[str, dict[str, Any]] = {}
    route_segments: dict[str, list[tuple[tuple[float, float], tuple[float, float]]]] = {}
    page_width = number(page.get("width"), 0)
    page_height = number(page.get("height"), 0)
    for connector in connectors:
        connector_id = str(connector.get("id") or f"{connector.get('from')}->{connector.get('to')}")
        source_id = str(connector.get("from"))
        target_id = str(connector.get("to"))
        source_shape = shapes.get(source_id)
        target_shape = shapes.get(target_id)
        intended_source = (
            _connector_endpoint(source_shape, connector.get("from_anchor"), connector.get("from_side"))
            if source_shape
            else None
        )
        intended_target = (
            _connector_endpoint(target_shape, connector.get("to_anchor"), connector.get("to_side"))
            if target_shape
            else None
        )
        points = _normalize_rendered_polyline(rendered.get(connector_id, []))
        visibility = visibility_map.get(connector_id) or {}
        actual_source = _visibility_point(visibility, "begin") or (points[0] if points else None)
        actual_target = _visibility_point(visibility, "end") or (points[-1] if points else None)
        route_length = _polyline_length(points)
        baseline = _obstacle_aware_baseline_length(connector, shapes, page)
        detour_ratio = (
            route_length / baseline if route_length is not None and baseline and baseline > 0 else None
        )
        bend_count = _route_bend_count(points)
        backtracking = _route_backtracking_points(points)
        self_intersections = _route_self_intersections(points)
        segments = list(zip(points, points[1:]))
        route_segments[connector_id] = segments
        node_intersections: list[str] = []
        applied: list[dict[str, Any]] = []
        minimum_obstacle_clearance = math.inf
        for shape_id, shape in shapes.items():
            if (
                shape_id in {source_id, target_id}
                or shape.get("allows_children")
                or shape.get("connector_obstacle") is False
            ):
                continue
            box = _shape_box(shape)
            shape_clearance = min(
                (_segment_box_clearance(first, second, box) for first, second in segments), default=math.inf
            )
            minimum_obstacle_clearance = min(minimum_obstacle_clearance, shape_clearance)
            if shape_clearance <= 1e-9:
                node_intersections.append(shape_id)
                if not _routing_exception_applies(
                    connector,
                    "node_pass_through",
                    shape_id,
                    [segment for segment in segments if _segment_intersects_box(segment[0], segment[1], box)],
                    target_box=box,
                ):
                    add_issue(
                        issues,
                        "connector-through-node",
                        "critical",
                        "Rendered connector crosses an unrelated node.",
                        connector_id=connector_id,
                        shape_id=shape_id,
                        geometry_source="exported_svg",
                    )
                else:
                    applied.extend(_matching_route_exceptions(connector, "node_pass_through", shape_id))
        edge_clearance = min(
            (min(point[0], point[1], page_width - point[0], page_height - point[1]) for point in points),
            default=None,
        )
        if not points:
            add_issue(
                issues,
                "connector-rendered-geometry-missing",
                "critical",
                "Expected connector has no inspectable SVG path.",
                connector_id=connector_id,
                geometry_source="exported_svg",
            )
        is_orthogonal_route = str(connector.get("route") or "auto").lower() == "orthogonal"
        if (
            is_orthogonal_route
            and points
            and any(not _segment_is_axis_aligned(first, second, 1e-3) for first, second in segments)
        ):
            add_issue(
                issues,
                "connector-rendered-nonorthogonal",
                "critical",
                "Rendered orthogonal connector contains a diagonal segment.",
                connector_id=connector_id,
            )
        if backtracking:
            add_issue(
                issues,
                "connector-route-backtracking",
                "critical",
                "Rendered connector reverses direction immediately.",
                connector_id=connector_id,
                count=len(backtracking),
            )
        if self_intersections:
            add_issue(
                issues,
                "connector-route-self-intersection",
                "critical",
                "Rendered connector intersects itself.",
                connector_id=connector_id,
                count=len(self_intersections),
            )
        if publication and bend_count is not None and bend_count > ROUTING_PUBLICATION_FLOORS["max_bends"]:
            add_issue(
                issues,
                "connector-bend-count",
                "critical",
                "Rendered connector exceeds the publication bend-count floor.",
                connector_id=connector_id,
                actual=bend_count,
                maximum=ROUTING_PUBLICATION_FLOORS["max_bends"],
            )
        if (
            publication
            and detour_ratio is not None
            and detour_ratio > ROUTING_PUBLICATION_FLOORS["max_detour_ratio"] + 1e-9
        ):
            add_issue(
                issues,
                "connector-detour-ratio",
                "critical",
                "Rendered connector exceeds the publication detour-ratio floor.",
                connector_id=connector_id,
                actual=round(detour_ratio, 6),
                maximum=ROUTING_PUBLICATION_FLOORS["max_detour_ratio"],
            )
        if (
            publication
            and edge_clearance is not None
            and edge_clearance < ROUTING_PUBLICATION_FLOORS["protected_page_edge_in"] - 1e-9
        ):
            add_issue(
                issues,
                "connector-page-edge",
                "critical",
                "Rendered connector enters the protected page-edge corridor.",
                connector_id=connector_id,
                actual_in=round(edge_clearance, 6),
                minimum_in=ROUTING_PUBLICATION_FLOORS["protected_page_edge_in"],
            )
        begin_arrow = visibility.get("begin_arrow")
        end_arrow = visibility.get("end_arrow")
        arrow_at_target = _positive_number(end_arrow) and not _positive_number(begin_arrow)
        requires_target_arrow = (
            connector.get("directed") is not False and connector.get("bidirectional") is not True
        )
        if publication and requires_target_arrow and not arrow_at_target:
            add_issue(
                issues,
                "connector-arrow-direction",
                "critical",
                "Directed connector does not have its visible arrowhead only at the target end.",
                connector_id=connector_id,
                begin_arrow=begin_arrow,
                end_arrow=end_arrow,
            )
        source_error = math.dist(actual_source, intended_source) if actual_source and intended_source else None
        target_error = math.dist(actual_target, intended_target) if actual_target and intended_target else None
        if publication and (
            target_error is None or target_error > ROUTING_PUBLICATION_FLOORS["endpoint_tolerance_in"]
        ):
            add_issue(
                issues,
                "connector-target-port-miss",
                "critical",
                "Rendered connector endpoint misses the intended target port.",
                connector_id=connector_id,
                error_in=round(target_error, 6) if target_error is not None else None,
                tolerance_in=ROUTING_PUBLICATION_FLOORS["endpoint_tolerance_in"],
            )
        static_mismatch = _static_render_mismatch(connector, points, actual_source, actual_target)
        if (
            publication
            and static_mismatch is not None
            and static_mismatch > ROUTING_PUBLICATION_FLOORS["static_render_tolerance_in"] + 1e-9
        ):
            add_issue(
                issues,
                "connector-static-render-mismatch",
                "critical",
                "Rendered path differs materially from the deterministic intended route.",
                connector_id=connector_id,
                error_in=round(static_mismatch, 6),
                tolerance_in=ROUTING_PUBLICATION_FLOORS["static_render_tolerance_in"],
            )
        record = {
            "id": connector_id,
            "geometry_source": "exported_svg",
            "source_id": source_id,
            "target_id": target_id,
            "rendered_points": [_point_record(point) for point in points],
            "rendered_segments": [[_point_record(first), _point_record(second)] for first, second in segments],
            "intended_source_port": _point_record(intended_source) if intended_source else None,
            "intended_target_port": _point_record(intended_target) if intended_target else None,
            "rendered_start": _point_record(actual_source) if actual_source else None,
            "rendered_end": _point_record(actual_target) if actual_target else None,
            "arrowhead_at_target_end": arrow_at_target,
            "route_length_in": round(route_length, 6) if route_length is not None else None,
            "minimum_unobstructed_manhattan_length_in": round(baseline, 6) if baseline is not None else None,
            "detour_ratio": round(detour_ratio, 6) if detour_ratio is not None else None,
            "bend_count": bend_count,
            "backtracking_count": len(backtracking),
            "self_intersection_count": len(self_intersections),
            "unrelated_node_intersections": node_intersections,
            "connector_pair_crossings": [],
            "shared_collinear_overlap_length_in": 0.0,
            "minimum_page_edge_clearance_in": round(edge_clearance, 6) if edge_clearance is not None else None,
            "minimum_obstacle_clearance_in": round(minimum_obstacle_clearance, 6)
            if math.isfinite(minimum_obstacle_clearance)
            else None,
            "source_port_error_in": round(source_error, 6) if source_error is not None else None,
            "target_port_error_in": round(target_error, 6) if target_error is not None else None,
            "static_render_mismatch_in": round(static_mismatch, 6) if static_mismatch is not None else None,
            "applied_exceptions": applied,
        }
        records.append(record)
        record_map[connector_id] = record

    for first_index, first_connector in enumerate(connectors):
        first_id = str(first_connector.get("id") or "")
        for second_connector in connectors[first_index + 1 :]:
            second_id = str(second_connector.get("id") or "")
            first_segments = route_segments.get(first_id, [])
            second_segments = route_segments.get(second_id, [])
            overlaps = [
                (a, b, _collinear_overlap_length(a, b), _collinear_overlap_segment(a, b))
                for a in first_segments
                for b in second_segments
                if _collinear_overlap_length(a, b) > ROUTING_PUBLICATION_FLOORS["overlap_tolerance_in"]
            ]
            if overlaps:
                overlap_length = sum(item[2] for item in overlaps)
                record_map[first_id]["shared_collinear_overlap_length_in"] += round(overlap_length, 6)
                record_map[second_id]["shared_collinear_overlap_length_in"] += round(overlap_length, 6)
                affected = [item[3] for item in overlaps if item[3] is not None]
                allowed = _shared_trunk_exception_applies(
                    first_connector, second_id, affected, overlap_length
                ) or _shared_trunk_exception_applies(
                    second_connector,
                    first_id,
                    affected,
                    overlap_length,
                )
                if allowed:
                    _record_applied_pair_exception(
                        record_map, first_connector, second_connector, "shared_trunk"
                    )
                else:
                    add_issue(
                        issues,
                        "connector-overlap",
                        "critical",
                        "Rendered connectors share an undeclared collinear segment.",
                        connector_ids=[first_id, second_id],
                        overlap_length_in=round(overlap_length, 6),
                    )
                continue
            shared_nodes = {first_connector.get("from"), first_connector.get("to")} & {
                second_connector.get("from"),
                second_connector.get("to"),
            }
            crossings = _proper_segment_crossings(first_segments, second_segments)
            if shared_nodes:
                crossings = [
                    crossing
                    for crossing in crossings
                    if not _crossing_is_shared_endpoint(crossing, first_segments, second_segments)
                ]
            if not crossings:
                continue
            crossing_points = [
                (
                    (number(item["point"]["x"]), number(item["point"]["y"])),
                    (number(item["point"]["x"]), number(item["point"]["y"])),
                )
                for item in crossings
            ]
            allowed = _routing_exception_applies(
                first_connector, "crossing", second_id, crossing_points
            ) or _routing_exception_applies(
                second_connector,
                "crossing",
                first_id,
                crossing_points,
            )
            finding = {
                "connector_ids": [first_id, second_id],
                "intersections": [item["point"] for item in crossings],
            }
            record_map[first_id]["connector_pair_crossings"].append(finding)
            record_map[second_id]["connector_pair_crossings"].append(finding)
            if allowed:
                _record_applied_pair_exception(record_map, first_connector, second_connector, "crossing")
            else:
                add_issue(
                    issues,
                    "connector-crossing",
                    "critical",
                    "Rendered connectors cross without an exact declared pair exception.",
                    **finding,
                )
    from svg_marker_audit import audit as audit_visible_markers

    marker_audit = (
        audit_visible_markers(svg_path, compiled_spec) if svg_path else {"status": "fail", "issues": []}
    )
    issues.extend(marker_audit.get("issues", []))
    return {
        "status": "fail" if any(issue.get("severity") == "critical" for issue in issues) else "pass",
        "visible_markers": marker_audit,
        "geometry_source": "exported_svg",
        "svg_path": str(svg_path) if svg_path else None,
        "publication_floors": dict(ROUTING_PUBLICATION_FLOORS),
        "connector_count_expected": len(connectors),
        "connector_count_inspected": sum(1 for record in records if record["rendered_points"]),
        "connectors": records,
        "issues": issues,
        "issue_count": len(issues),
        "applied_exception_count": sum(len(record["applied_exceptions"]) for record in records),
    }


def _visibility_point(record: dict[str, Any], prefix: str) -> tuple[float, float] | None:
    x = record.get(f"{prefix}_x")
    y = record.get(f"{prefix}_y")
    if (
        isinstance(x, bool)
        or isinstance(y, bool)
        or not isinstance(x, (int, float))
        or not isinstance(y, (int, float))
    ):
        return None
    return (float(x), float(y))


def _positive_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and float(value) > 0


def _polyline_length(points: list[tuple[float, float]]) -> float | None:
    if len(points) < 2:
        return None
    return sum(math.dist(first, second) for first, second in zip(points, points[1:]))


def _route_bend_count(points: list[tuple[float, float]]) -> int | None:
    if len(points) < 2:
        return None
    directions = [_direction_axis(first, second) for first, second in zip(points, points[1:])]
    return sum(1 for first, second in zip(directions, directions[1:]) if first != second)


def _obstacle_aware_baseline_length(
    connector: dict[str, Any],
    shapes: dict[str, dict[str, Any]],
    page: dict[str, Any],
) -> float | None:
    source_shape = shapes.get(str(connector.get("from")))
    target_shape = shapes.get(str(connector.get("to")))
    if not source_shape or not target_shape:
        return None
    source = _connector_endpoint(source_shape, connector.get("from_anchor"), connector.get("from_side"))
    target = _connector_endpoint(target_shape, connector.get("to_anchor"), connector.get("to_side"))
    obstacles = _routing_obstacles(
        shapes,
        excluded_ids={str(connector.get("from")), str(connector.get("to"))},
        clearance=ROUTING_PUBLICATION_FLOORS["obstacle_clearance_in"],
    )
    baseline_route = _route_orthogonal_connector(connector, source, target, obstacles, page, [])
    if baseline_route:
        return _polyline_length(baseline_route)
    return _manhattan(source, target)


def _segment_box_clearance(
    first: tuple[float, float],
    second: tuple[float, float],
    box: tuple[float, float, float, float],
) -> float:
    if _segment_intersects_box(first, second, box):
        return 0.0
    segment_left = min(first[0], second[0])
    segment_right = max(first[0], second[0])
    segment_bottom = min(first[1], second[1])
    segment_top = max(first[1], second[1])
    dx = max(box[0] - segment_right, segment_left - box[2], 0.0)
    dy = max(box[1] - segment_top, segment_bottom - box[3], 0.0)
    return math.hypot(dx, dy)


def _point_segment_distance(
    point: tuple[float, float],
    segment: tuple[tuple[float, float], tuple[float, float]],
) -> float:
    first, second = segment
    dx = second[0] - first[0]
    dy = second[1] - first[1]
    denominator = dx * dx + dy * dy
    if denominator <= 1e-18:
        return math.dist(point, first)
    projection = max(0.0, min(1.0, ((point[0] - first[0]) * dx + (point[1] - first[1]) * dy) / denominator))
    closest = (first[0] + projection * dx, first[1] + projection * dy)
    return math.dist(point, closest)


def _static_render_mismatch(
    connector: dict[str, Any],
    rendered_points: list[tuple[float, float]],
    actual_source: tuple[float, float] | None,
    actual_target: tuple[float, float] | None,
) -> float | None:
    intended_raw = connector.get("resolved_points") or []
    if len(intended_raw) < 2 or len(rendered_points) < 2:
        return None
    intended = [(number(point.get("x")), number(point.get("y"))) for point in intended_raw]
    rendered = list(rendered_points)
    if actual_source:
        rendered[0] = actual_source
    if actual_target:
        rendered[-1] = actual_target
    intended_segments = list(zip(intended, intended[1:]))
    rendered_segments = list(zip(rendered, rendered[1:]))
    distances = [
        min(_point_segment_distance(point, segment) for segment in rendered_segments) for point in intended
    ] + [min(_point_segment_distance(point, segment) for segment in intended_segments) for point in rendered]
    return max(distances, default=0.0)


def _proper_segment_crossings(
    first_segments: list[tuple[tuple[float, float], tuple[float, float]]],
    second_segments: list[tuple[tuple[float, float], tuple[float, float]]],
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for first in first_segments:
        for second in second_segments:
            point = _orthogonal_crossing_point(first, second)
            if point is not None:
                findings.append(
                    {
                        "point": _point_record(point),
                        "first": first,
                        "second": second,
                    }
                )
    return findings


def _orthogonal_crossing_point(
    first: tuple[tuple[float, float], tuple[float, float]],
    second: tuple[tuple[float, float], tuple[float, float]],
    tolerance: float = 1e-9,
) -> tuple[float, float] | None:
    a, b = first
    c, d = second
    first_horizontal = abs(a[1] - b[1]) <= tolerance
    second_horizontal = abs(c[1] - d[1]) <= tolerance
    if first_horizontal == second_horizontal:
        return None
    horizontal = first if first_horizontal else second
    vertical = second if first_horizontal else first
    x = vertical[0][0]
    y = horizontal[0][1]
    if (
        min(horizontal[0][0], horizontal[1][0]) - tolerance
        <= x
        <= max(horizontal[0][0], horizontal[1][0]) + tolerance
        and min(vertical[0][1], vertical[1][1]) - tolerance
        <= y
        <= max(vertical[0][1], vertical[1][1]) + tolerance
    ):
        return (x, y)
    return None


def _crossing_is_shared_endpoint(
    crossing: dict[str, Any],
    first_segments: list[tuple[tuple[float, float], tuple[float, float]]],
    second_segments: list[tuple[tuple[float, float], tuple[float, float]]],
    tolerance: float = 1e-6,
) -> bool:
    point = (number(crossing["point"]["x"]), number(crossing["point"]["y"]))
    first_endpoints = {first_segments[0][0], first_segments[-1][1]} if first_segments else set()
    second_endpoints = {second_segments[0][0], second_segments[-1][1]} if second_segments else set()
    return any(math.dist(point, endpoint) <= tolerance for endpoint in first_endpoints & second_endpoints)


def _matching_route_exceptions(
    connector: dict[str, Any],
    exception_type: str,
    target_id: str,
) -> list[dict[str, Any]]:
    return [
        dict(exception)
        for exception in as_list(connector.get("routing_exceptions"))
        if isinstance(exception, dict)
        and str(exception.get("type") or "").strip().lower() == exception_type
        and str(exception.get("target_id") or "").strip() == target_id
        and bool(str(exception.get("reason") or "").strip())
    ]


def _record_applied_pair_exception(
    record_map: dict[str, dict[str, Any]],
    first_connector: dict[str, Any],
    second_connector: dict[str, Any],
    exception_type: str,
) -> None:
    first_id = str(first_connector.get("id") or "")
    second_id = str(second_connector.get("id") or "")
    for connector, target_id in ((first_connector, second_id), (second_connector, first_id)):
        connector_id = str(connector.get("id") or "")
        record_map[connector_id]["applied_exceptions"].extend(
            _matching_route_exceptions(connector, exception_type, target_id)
        )


def _routing_exception_applies(
    connector: dict[str, Any],
    exception_type: str,
    target_id: str,
    affected_segments: list[tuple[tuple[float, float], tuple[float, float]]],
    *,
    target_box: tuple[float, float, float, float] | None = None,
) -> bool:
    for exception in as_list(connector.get("routing_exceptions")):
        if not isinstance(exception, dict):
            continue
        if str(exception.get("type") or "").strip().lower() != exception_type:
            continue
        if str(exception.get("target_id") or "").strip() != target_id:
            continue
        if not str(exception.get("reason") or "").strip():
            continue
        region = exception.get("region")
        if region is None:
            return True
        if not isinstance(region, dict):
            continue
        try:
            region_box = (
                number(region["x"]),
                number(region["y"]),
                number(region["x"]) + number(region["width"]),
                number(region["y"]) + number(region["height"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
        region_hits_target = target_box is None or _boxes_intersect(region_box, target_box)
        if (
            region_hits_target
            and affected_segments
            and all(_segment_intersects_box(first, second, region_box) for first, second in affected_segments)
        ):
            return True
    return False


def _shared_trunk_exception_applies(
    connector: dict[str, Any],
    target_id: str,
    affected_segments: list[tuple[tuple[float, float], tuple[float, float]]],
    overlap_length: float,
) -> bool:
    for exception in as_list(connector.get("routing_exceptions")):
        if not isinstance(exception, dict):
            continue
        if str(exception.get("type") or "").strip().lower() != "shared_trunk":
            continue
        if str(exception.get("target_id") or "").strip() != target_id:
            continue
        if not str(exception.get("reason") or "").strip():
            continue
        try:
            max_overlap = number(exception.get("max_overlap_length"))
        except (TypeError, ValueError):
            continue
        if max_overlap <= 0 or overlap_length > max_overlap + 1e-9:
            continue
        region = exception.get("region")
        if region is None:
            return True
        if not isinstance(region, dict):
            continue
        try:
            region_box = (
                number(region["x"]),
                number(region["y"]),
                number(region["x"]) + number(region["width"]),
                number(region["y"]) + number(region["height"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
        if all(_segment_inside_box(first, second, region_box) for first, second in affected_segments):
            return True
    return False
