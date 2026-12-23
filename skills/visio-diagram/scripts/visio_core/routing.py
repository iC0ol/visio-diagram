"""Resolve orthogonal paths, measure detours and validate scoped exceptions."""

from __future__ import annotations

import hashlib
import heapq
import math
from typing import Any

from .common import add_issue, as_list, number
from .geometry import (
    _connector_endpoint,
    _point_record,
    _segments_intersect,
    _shape_box,
)
from .policy import ROUTING_PUBLICATION_FLOORS


def resolve_connector_routes(
    compiled_spec: dict[str, Any],
    *,
    publication: bool,
) -> dict[str, Any]:
    shapes = {str(shape.get("id")): shape for shape in compiled_spec.get("shapes") or [] if shape.get("id")}
    routes: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    existing_segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for connector in compiled_spec.get("connectors") or []:
        connector_id = str(connector.get("id") or f"{connector.get('from')}->{connector.get('to')}")
        from_shape = shapes.get(str(connector.get("from")))
        to_shape = shapes.get(str(connector.get("to")))
        if not from_shape or not to_shape:
            continue
        explicit_waypoints = bool(connector.get("waypoints"))
        raw_points = [
            _connector_endpoint(from_shape, connector.get("from_anchor"), connector.get("from_side")),
            *[(number(point.get("x")), number(point.get("y"))) for point in connector.get("waypoints") or []],
            _connector_endpoint(to_shape, connector.get("to_anchor"), connector.get("to_side")),
        ]
        points = _dedupe_route_points(raw_points)
        route_kind = str(connector.get("route") or "auto").lower()
        resolved = explicit_waypoints or route_kind == "straight"
        route_source = (
            "explicit_waypoints" if explicit_waypoints else ("trivial_direct" if resolved else "visio_dynamic")
        )
        if route_kind == "orthogonal" and not explicit_waypoints:
            obstacles = _routing_obstacles(
                shapes,
                excluded_ids={str(connector.get("from")), str(connector.get("to"))},
                clearance=ROUTING_PUBLICATION_FLOORS["obstacle_clearance_in"],
            )
            direct_axis_aligned = len(points) == 2 and _segment_is_axis_aligned(points[0], points[1])
            direct_clear = direct_axis_aligned and _axis_segment_clear(points[0], points[1], obstacles)
            if direct_clear:
                resolved = True
                route_source = "trivial_direct"
            elif publication:
                routed = _route_orthogonal_connector(
                    connector,
                    points[0],
                    points[-1],
                    obstacles,
                    compiled_spec.get("page") or {},
                    existing_segments,
                )
                if routed:
                    points = routed
                    resolved = True
                    route_source = "obstacle_aware_router"
                else:
                    resolved = False
                    route_source = "unresolved"
                    add_issue(
                        issues,
                        "connector-route-unresolved",
                        "critical",
                        "Publication orthogonal connector could not be resolved by the deterministic router.",
                        connector_id=connector_id,
                    )
            else:
                resolved = False
                route_source = "visio_dynamic"
        if route_kind == "orthogonal" and resolved:
            for first, second in zip(points, points[1:]):
                if not _segment_is_axis_aligned(first, second):
                    add_issue(
                        issues,
                        "connector-route-nonorthogonal",
                        "critical",
                        "Resolved orthogonal connector contains a diagonal segment.",
                        connector_id=connector_id,
                        segment=[_point_record(first), _point_record(second)],
                    )
            backtracking_points = _route_backtracking_points(points)
            if backtracking_points:
                add_issue(
                    issues,
                    "connector-route-backtracking",
                    "critical",
                    "Resolved connector reverses direction immediately on the same axis.",
                    connector_id=connector_id,
                    points=[_point_record(point) for point in backtracking_points],
                )
            self_intersections = _route_self_intersections(points)
            if self_intersections:
                add_issue(
                    issues,
                    "connector-route-self-intersection",
                    "critical",
                    "Resolved connector intersects itself.",
                    connector_id=connector_id,
                    intersections=self_intersections,
                )
        if resolved:
            points = _simplify_route_points(points)
            connector["resolved_points"] = [_point_record(point) for point in points]
            connector["waypoints"] = [_point_record(point) for point in points[1:-1]]
            existing_segments.extend(zip(points, points[1:]))
        routes.append(
            {
                "id": connector_id,
                "source_id": connector.get("from"),
                "target_id": connector.get("to"),
                "route": route_kind,
                "resolved": resolved,
                "source": route_source,
                "points": [_point_record(point) for point in points] if resolved else [],
                "backtracking_count": len(_route_backtracking_points(points)) if resolved else None,
                "self_intersection_count": len(_route_self_intersections(points)) if resolved else None,
            }
        )
    return {
        "status": "fail" if any(issue.get("severity") == "critical" for issue in issues) else "pass",
        "route_count": len(routes),
        "resolved_count": sum(1 for route in routes if route["resolved"]),
        "unresolved_count": sum(1 for route in routes if not route["resolved"]),
        "routes": routes,
        "issues": issues,
        "issue_count": len(issues),
    }


def _dedupe_route_points(
    points: list[tuple[float, float]], tolerance: float = 1e-9
) -> list[tuple[float, float]]:
    result: list[tuple[float, float]] = []
    for point in points:
        normalized = (float(point[0]), float(point[1]))
        if result and math.dist(result[-1], normalized) <= tolerance:
            continue
        result.append(normalized)
    return result


def _segment_is_axis_aligned(
    first: tuple[float, float],
    second: tuple[float, float],
    tolerance: float = 1e-5,
) -> bool:
    return abs(first[0] - second[0]) <= tolerance or abs(first[1] - second[1]) <= tolerance


def _route_backtracking_points(
    points: list[tuple[float, float]],
    tolerance: float = 1e-9,
) -> list[tuple[float, float]]:
    reversals: list[tuple[float, float]] = []
    for first, middle, last in zip(points, points[1:], points[2:]):
        incoming = (middle[0] - first[0], middle[1] - first[1])
        outgoing = (last[0] - middle[0], last[1] - middle[1])
        same_axis = (abs(incoming[0]) <= tolerance and abs(outgoing[0]) <= tolerance) or (
            abs(incoming[1]) <= tolerance and abs(outgoing[1]) <= tolerance
        )
        if same_axis and incoming[0] * outgoing[0] + incoming[1] * outgoing[1] < -tolerance:
            reversals.append(middle)
    return reversals


def _route_self_intersections(
    points: list[tuple[float, float]],
) -> list[dict[str, Any]]:
    segments = list(zip(points, points[1:]))
    intersections: list[dict[str, Any]] = []
    for first_index, first in enumerate(segments):
        for second_index in range(first_index + 2, len(segments)):
            second = segments[second_index]
            if _segments_intersect(first[0], first[1], second[0], second[1]):
                intersections.append(
                    {
                        "segment_indexes": [first_index, second_index],
                        "first": [_point_record(first[0]), _point_record(first[1])],
                        "second": [_point_record(second[0]), _point_record(second[1])],
                    }
                )
    return intersections


def _simplify_route_points(
    points: list[tuple[float, float]],
    tolerance: float = 1e-5,
) -> list[tuple[float, float]]:
    points = _dedupe_route_points(points, tolerance)
    if len(points) < 3:
        return points
    simplified = [points[0]]
    for index, point in enumerate(points[1:-1], start=1):
        previous = simplified[-1]
        following = points[index + 1]
        same_x = abs(previous[0] - point[0]) <= tolerance and abs(point[0] - following[0]) <= tolerance
        same_y = abs(previous[1] - point[1]) <= tolerance and abs(point[1] - following[1]) <= tolerance
        if same_x or same_y:
            continue
        simplified.append(point)
    simplified.append(points[-1])
    return simplified


def _routing_obstacles(
    shapes: dict[str, dict[str, Any]],
    *,
    excluded_ids: set[str],
    clearance: float,
) -> list[tuple[float, float, float, float]]:
    obstacles = []
    for shape_id, shape in shapes.items():
        if shape_id in excluded_ids:
            continue
        if shape.get("allows_children") or shape.get("connector_obstacle") is False:
            continue
        left, bottom, right, top = _shape_box(shape)
        obstacles.append((left - clearance, bottom - clearance, right + clearance, top + clearance))
    return obstacles


def _route_orthogonal_connector(
    connector: dict[str, Any],
    source: tuple[float, float],
    target: tuple[float, float],
    obstacles: list[tuple[float, float, float, float]],
    page: dict[str, Any],
    existing_segments: list[tuple[tuple[float, float], tuple[float, float]]],
) -> list[tuple[float, float]] | None:
    page_width = number(page.get("width"), 0)
    page_height = number(page.get("height"), 0)
    if page_width <= 0 or page_height <= 0:
        return None
    lane = ROUTING_PUBLICATION_FLOORS["lane_separation_in"]
    page_edge = ROUTING_PUBLICATION_FLOORS["protected_page_edge_in"]
    source_vector = _port_vector(connector.get("from_side"))
    target_vector = _port_vector(connector.get("to_side"))
    source_lead = (source[0] + source_vector[0] * lane, source[1] + source_vector[1] * lane)
    target_lead = (target[0] + target_vector[0] * lane, target[1] + target_vector[1] * lane)
    source_lead = _clamp_point(source_lead, page_width, page_height, page_edge)
    target_lead = _clamp_point(target_lead, page_width, page_height, page_edge)

    xs = {source_lead[0], target_lead[0], page_edge, page_width - page_edge}
    ys = {source_lead[1], target_lead[1], page_edge, page_height - page_edge}
    for left, bottom, right, top in obstacles:
        xs.update((max(page_edge, left), min(page_width - page_edge, right)))
        ys.update((max(page_edge, bottom), min(page_height - page_edge, top)))
    xs = sorted(round(value, 9) for value in xs if page_edge <= value <= page_width - page_edge)
    ys = sorted(round(value, 9) for value in ys if page_edge <= value <= page_height - page_edge)
    nodes = {(x, y) for x in xs for y in ys if not any(_point_inside_box((x, y), box) for box in obstacles)}
    nodes.update((source_lead, target_lead))
    rows: dict[float, list[tuple[float, float]]] = {}
    columns: dict[float, list[tuple[float, float]]] = {}
    for point in nodes:
        rows.setdefault(point[1], []).append(point)
        columns.setdefault(point[0], []).append(point)
    for values in rows.values():
        values.sort()
    for values in columns.values():
        values.sort(key=lambda point: point[1])
    adjacency: dict[tuple[float, float], list[tuple[float, float]]] = {point: [] for point in nodes}
    for values in list(rows.values()) + list(columns.values()):
        for first, second in zip(values, values[1:]):
            if _axis_segment_clear(first, second, obstacles):
                adjacency[first].append(second)
                adjacency[second].append(first)
    for neighbors in adjacency.values():
        neighbors.sort()

    source_direction = _direction_axis(source, source_lead)
    target_direction = _direction_axis(target_lead, target)
    start_state = (source_lead, source_direction)
    distances = {start_state: 0.0}
    bends = {start_state: 0}
    previous: dict[
        tuple[tuple[float, float], str],
        tuple[tuple[float, float], str] | None,
    ] = {start_state: None}
    connector_tie = int(hashlib.sha256(str(connector.get("id") or "").encode("utf-8")).hexdigest()[:8], 16)
    queue: list[tuple[float, float, int, int, tuple[float, float], str]] = []
    heapq.heappush(
        queue,
        (
            _manhattan(source_lead, target_lead),
            0.0,
            0,
            connector_tie,
            source_lead,
            source_direction,
        ),
    )
    goal_states: list[tuple[float, int, tuple[tuple[float, float], str]]] = []
    while queue:
        _estimated, cost, bend_count, _tie, point, direction = heapq.heappop(queue)
        state = (point, direction)
        if cost > distances.get(state, math.inf) + 1e-12:
            continue
        if point == target_lead:
            terminal_bend = 0 if direction in {"", target_direction} or target_direction == "" else 1
            goal_states.append((cost + terminal_bend * 0.18, bend_count + terminal_bend, state))
            continue
        for neighbor in adjacency.get(point, []):
            next_direction = _direction_axis(point, neighbor)
            bend = 0 if direction in {"", next_direction} else 1
            segment_length = _manhattan(point, neighbor)
            crossing_penalty, overlap_penalty = _existing_route_penalties(
                (point, neighbor),
                existing_segments,
            )
            edge_clearance = min(
                point[0],
                point[1],
                page_width - point[0],
                page_height - point[1],
                neighbor[0],
                neighbor[1],
                page_width - neighbor[0],
                page_height - neighbor[1],
            )
            edge_penalty = 0.4 if edge_clearance <= page_edge + lane / 2 else 0.0
            next_cost = (
                cost
                + segment_length
                + bend * 0.18
                + crossing_penalty * 3.0
                + overlap_penalty * 5.0
                + edge_penalty
            )
            next_state = (neighbor, next_direction)
            next_bends = bend_count + bend
            current_best = distances.get(next_state, math.inf)
            if next_cost + 1e-12 >= current_best:
                continue
            distances[next_state] = next_cost
            bends[next_state] = next_bends
            previous[next_state] = state
            heuristic = _manhattan(neighbor, target_lead)
            heapq.heappush(
                queue,
                (
                    next_cost + heuristic,
                    next_cost,
                    next_bends,
                    connector_tie,
                    neighbor,
                    next_direction,
                ),
            )
    if not goal_states:
        return None
    _goal_cost, _goal_bends, goal_state = min(
        goal_states,
        key=lambda item: (item[0], item[1], item[2][0][0], item[2][0][1], item[2][1]),
    )
    routed = []
    current: tuple[tuple[float, float], str] | None = goal_state
    while current is not None:
        routed.append(current[0])
        current = previous[current]
    routed.reverse()
    return _simplify_route_points([source, *routed, target])


def _port_vector(side: Any) -> tuple[float, float]:
    return {
        "left": (-1.0, 0.0),
        "right": (1.0, 0.0),
        "top": (0.0, 1.0),
        "bottom": (0.0, -1.0),
    }.get(str(side or "").lower(), (0.0, 0.0))


def _clamp_point(
    point: tuple[float, float],
    page_width: float,
    page_height: float,
    margin: float,
) -> tuple[float, float]:
    return (
        round(max(margin, min(page_width - margin, point[0])), 9),
        round(max(margin, min(page_height - margin, point[1])), 9),
    )


def _point_inside_box(
    point: tuple[float, float],
    box: tuple[float, float, float, float],
    tolerance: float = 1e-9,
) -> bool:
    left, bottom, right, top = box
    return left + tolerance < point[0] < right - tolerance and bottom + tolerance < point[1] < top - tolerance


def _axis_segment_clear(
    first: tuple[float, float],
    second: tuple[float, float],
    obstacles: list[tuple[float, float, float, float]],
    tolerance: float = 1e-9,
) -> bool:
    if not _segment_is_axis_aligned(first, second, tolerance):
        return False
    for left, bottom, right, top in obstacles:
        if abs(first[0] - second[0]) <= tolerance:
            x = first[0]
            low, high = sorted((first[1], second[1]))
            if left + tolerance < x < right - tolerance and max(low, bottom) < min(high, top) - tolerance:
                return False
        else:
            y = first[1]
            low, high = sorted((first[0], second[0]))
            if bottom + tolerance < y < top - tolerance and max(low, left) < min(high, right) - tolerance:
                return False
    return True


def _direction_axis(first: tuple[float, float], second: tuple[float, float]) -> str:
    if abs(first[0] - second[0]) <= 1e-9:
        return "v" if abs(first[1] - second[1]) > 1e-9 else ""
    return "h"


def _manhattan(first: tuple[float, float], second: tuple[float, float]) -> float:
    return abs(first[0] - second[0]) + abs(first[1] - second[1])


def _existing_route_penalties(
    segment: tuple[tuple[float, float], tuple[float, float]],
    existing_segments: list[tuple[tuple[float, float], tuple[float, float]]],
) -> tuple[int, float]:
    crossings = 0
    overlap = 0.0
    for existing in existing_segments:
        overlap_length = _collinear_overlap_length(segment, existing)
        if overlap_length > 1e-9:
            overlap += overlap_length
        elif _segments_intersect(segment[0], segment[1], existing[0], existing[1]):
            shared_endpoint = set(segment) & set(existing)
            if not shared_endpoint:
                crossings += 1
    return crossings, overlap


def _collinear_overlap_length(
    first: tuple[tuple[float, float], tuple[float, float]],
    second: tuple[tuple[float, float], tuple[float, float]],
    tolerance: float = 1e-9,
) -> float:
    a, b = first
    c, d = second
    if abs(a[1] - b[1]) <= tolerance and abs(c[1] - d[1]) <= tolerance and abs(a[1] - c[1]) <= tolerance:
        return max(0.0, min(max(a[0], b[0]), max(c[0], d[0])) - max(min(a[0], b[0]), min(c[0], d[0])))
    if abs(a[0] - b[0]) <= tolerance and abs(c[0] - d[0]) <= tolerance and abs(a[0] - c[0]) <= tolerance:
        return max(0.0, min(max(a[1], b[1]), max(c[1], d[1])) - max(min(a[1], b[1]), min(c[1], d[1])))
    return 0.0


def _collinear_overlap_segment(
    first: tuple[tuple[float, float], tuple[float, float]],
    second: tuple[tuple[float, float], tuple[float, float]],
    tolerance: float = 1e-9,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    if _collinear_overlap_length(first, second, tolerance) <= tolerance:
        return None
    a, b = first
    c, d = second
    if abs(a[1] - b[1]) <= tolerance:
        left = max(min(a[0], b[0]), min(c[0], d[0]))
        right = min(max(a[0], b[0]), max(c[0], d[0]))
        return ((left, a[1]), (right, a[1]))
    bottom = max(min(a[1], b[1]), min(c[1], d[1]))
    top = min(max(a[1], b[1]), max(c[1], d[1]))
    return ((a[0], bottom), (a[0], top))


def _boxes_intersect(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
    tolerance: float = 1e-9,
) -> bool:
    return not (
        first[2] < second[0] - tolerance
        or second[2] < first[0] - tolerance
        or first[3] < second[1] - tolerance
        or second[3] < first[1] - tolerance
    )


def _segment_inside_box(
    first: tuple[float, float],
    second: tuple[float, float],
    box: tuple[float, float, float, float],
    tolerance: float = 1e-9,
) -> bool:
    return all(
        box[0] - tolerance <= point[0] <= box[2] + tolerance
        and box[1] - tolerance <= point[1] <= box[3] + tolerance
        for point in (first, second)
    )


def validate_connector_exceptions(
    connectors: list[dict[str, Any]],
    shapes: list[dict[str, Any]],
    *,
    publication: bool,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    if not publication:
        return issues
    connector_ids = {str(connector.get("id") or "") for connector in connectors}
    shape_ids = {str(shape.get("id") or "") for shape in shapes}
    allowed_types = {"crossing", "shared_trunk", "node_pass_through"}
    forbidden_targets = {"all", "any", "*"}
    for connector in connectors:
        connector_id = str(connector.get("id") or "")
        if connector.get("intentional_crossing") or connector.get("intentional_overlap"):
            add_issue(
                issues,
                "connector-exception-legacy",
                "critical",
                "Publication routing exceptions must use routing_exceptions with a narrow type, exact target_id, and reason.",
                connector_id=connector_id,
            )
        for exception in as_list(connector.get("routing_exceptions")):
            if not isinstance(exception, dict):
                add_issue(
                    issues,
                    "connector-exception-invalid",
                    "critical",
                    "Routing exceptions must be objects.",
                    connector_id=connector_id,
                )
                continue
            exception_type = str(exception.get("type") or "").strip().lower()
            target_id = str(exception.get("target_id") or "").strip()
            reason = str(exception.get("reason") or "").strip()
            invalid = (
                exception_type not in allowed_types
                or not target_id
                or target_id.lower() in forbidden_targets
                or not reason
            )
            if exception_type in {"crossing", "shared_trunk"} and (
                target_id not in connector_ids or target_id == connector_id
            ):
                invalid = True
            if exception_type == "node_pass_through" and target_id not in shape_ids:
                invalid = True
            if exception_type == "shared_trunk":
                max_overlap = exception.get("max_overlap_length")
                if (
                    isinstance(max_overlap, bool)
                    or not isinstance(max_overlap, (int, float))
                    or float(max_overlap) <= 0
                ):
                    invalid = True
            region = exception.get("region")
            if region is not None:
                if not isinstance(region, dict):
                    invalid = True
                else:
                    values = [region.get(field) for field in ("x", "y", "width", "height")]
                    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
                        invalid = True
                    elif float(values[2]) <= 0 or float(values[3]) <= 0:
                        invalid = True
            if invalid:
                add_issue(
                    issues,
                    "connector-exception-invalid",
                    "critical",
                    "Routing exceptions require a supported type, exact target_id, nonempty reason, and valid type-specific bounds.",
                    connector_id=connector_id,
                    exception=exception,
                )
    return issues


def _normalize_rendered_polyline(
    points: list[tuple[float, float]],
    tolerance: float = 1e-3,
) -> list[tuple[float, float]]:
    normalized = _dedupe_route_points(points, tolerance)
    if not normalized:
        return []
    snapped = [normalized[0]]
    for point in normalized[1:]:
        previous = snapped[-1]
        if abs(point[0] - previous[0]) <= tolerance:
            point = (previous[0], point[1])
        elif abs(point[1] - previous[1]) <= tolerance:
            point = (point[0], previous[1])
        snapped.append(point)
    return _simplify_route_points(snapped, tolerance)
