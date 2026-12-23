"""Visible SVG marker/connector collision gate. Coordinates are page inches.

Linear marker primitives and nested g/use are supported. Unsupported paint or
geometry fails closed. No shared-node whole-pair suppression is used.
"""

from __future__ import annotations

import hashlib
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

I = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
S = "{http://www.w3.org/2000/svg}"
XL = "{http://www.w3.org/1999/xlink}"


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def closest(p, a, b):
    d = sub(b, a)
    n = d[0] ** 2 + d[1] ** 2
    t = max(0.0, min(1.0, sum(x * y for x, y in zip(sub(p, a), d)) / n)) if n else 0.0
    q = lerp(a, b, t)
    return math.dist(p, q), q


def cuts(a, b, u, v):
    d = sub(b, a)
    e = sub(v, u)
    den = cross(d, e)
    if abs(den) < 1e-14:
        return []
    t = cross(sub(u, a), e) / den
    q = cross(sub(u, a), d) / den
    return [max(0.0, min(1.0, t))] if -1e-10 <= t <= 1 + 1e-10 and -1e-10 <= q <= 1 + 1e-10 else []


def inside(p, poly):
    hit = False
    for a, b in zip(poly, poly[1:] + poly[:1]):
        if closest(p, a, b)[0] < 1e-10:
            return True
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            hit = not hit
    return hit


def contact(a, b, poly, filled=True):
    ts = sorted(set([0.0, 1.0] + [t for u, v in zip(poly, poly[1:] + poly[:1]) for t in cuts(a, b, u, v)]))
    spans = [(x, y) for x, y in zip(ts, ts[1:]) if filled and inside(lerp(a, b, (x + y) / 2), poly)]
    if spans:
        return (
            0.0,
            sum(y - x for x, y in spans) * math.dist(a, b),
            [lerp(a, b, spans[0][0]), lerp(a, b, spans[-1][1])],
        )
    candidates = []
    for u, v in zip(poly, poly[1:] + poly[:1]):
        for t in cuts(a, b, u, v):
            candidates.append((0.0, lerp(a, b, t)))
        for p in (u, v):
            candidates.append(closest(p, a, b))
        for p in (a, b):
            candidates.append((closest(p, u, v)[0], p))
    distance, q = min(candidates, key=lambda x: x[0])
    return distance, 0.0, [q, q]


def scale(m):
    # Largest singular value: conservative under anisotropic transforms.
    a, b, c, d, _, _ = m
    s = a * a + b * b + c * c + d * d
    det = (a * d - b * c) ** 2
    return math.sqrt(max(0, (s + math.sqrt(max(0, s * s - 4 * det))) / 2))


def audit(svg_path: Path, compiled: dict) -> dict:
    from visio_core.svg import _parse_svg_linear_path as points
    from visio_core.svg import _svg_apply_matrix as apply
    from visio_core.svg import _svg_matrix_multiply as mul
    from visio_core.svg import _svg_transform_matrix as transform

    root = ET.parse(svg_path).getroot()
    vb = list(map(float, root.get("viewBox", "").replace(",", " ").split()))
    page = compiled["page"]
    sx = page["width"] / vb[2]
    sy = page["height"] / vb[3]
    page_matrix = (sx, 0.0, 0.0, -sy, -vb[0] * sx, page["height"] + vb[1] * sy)
    ids = {e.get("id"): e for e in root.iter() if e.get("id")}
    rules = []
    for e in root.iter(S + "style"):
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", e.text or ""):
            decl = dict(re.findall(r"([\w-]+)\s*:\s*([^;]+)", body))
            for selector in selectors.split(","):
                rules.append((selector.strip(), decl))

    def style(el, parent):
        # Non-inherited properties aren't relevant to supported opaque markers.
        st = dict(parent)
        st.update({k: v for k, v in el.attrib.items() if not k.startswith("{")})
        for selector, decl in rules:
            if (
                selector == el.tag.split("}")[-1]
                or selector == "#" + el.get("id", "")
                or (selector.startswith(".") and selector[1:] in el.get("class", "").split())
            ):
                st.update(decl)
        st.update(dict(re.findall(r"([\w-]+)\s*:\s*([^;]+)", el.get("style", ""))))
        return st

    def num(v):
        if not re.fullmatch(r"[-+\d.eE]+(?:px)?", str(v)):
            raise ValueError("Unsupported SVG length " + str(v))
        return float(str(v).removesuffix("px"))

    defs = {x["id"]: x for x in compiled.get("connectors", [])}
    expected = {"connector_" + re.sub("[^A-Za-z0-9_]", "_", k): k for k in defs}
    routes = {}
    arrows = []
    unsupported = []

    def error(cid, reason):
        unsupported.append(dict(connector_id=cid, reason=str(reason)))

    def primitive(el, m, parent, seen):
        tag = el.tag.split("}")[-1]
        st = style(el, parent)
        m = mul(m, transform(el.get("transform", "")))
        for prop in ("clip-path", "mask", "filter", "vector-effect"):
            if st.get(prop, "none") not in ("none", ""):
                raise ValueError("Unsupported marker " + prop)
        if st.get("display") == "none" or st.get("visibility") == "hidden":
            return []
        if tag == "use":
            href = el.get("href", el.get(XL + "href", ""))
            if not href.startswith("#") or href[1:] not in ids or href in seen:
                raise ValueError("Unresolved/cyclic marker use " + href)
            return primitive(
                ids[href[1:]], mul(m, (1, 0, 0, 1, num(el.get("x", 0)), num(el.get("y", 0)))), st, seen | {href}
            )
        if tag in ("g", "marker"):
            return [p for child in el if child.tag.startswith(S) for p in primitive(child, m, st, seen)]
        if tag in ("title", "desc", "metadata"):
            return []
        if tag == "path":
            p = points(el.get("d", ""), allow_close=True)
        elif tag in ("polygon", "polyline"):
            raw = [
                float(x) for x in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", el.get("points", ""))
            ]
            p = list(zip(raw[::2], raw[1::2]))
        elif tag == "rect":
            if num(el.get("rx", 0)) or num(el.get("ry", 0)):
                raise ValueError("Rounded marker rect unsupported")
            x, y, w, h = [num(el.get(k, 0)) for k in ("x", "y", "width", "height")]
            p = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        else:
            raise ValueError("Unsupported marker primitive " + tag)
        if len(p) < 3:
            raise ValueError("Marker primitive needs at least three vertices")
        filled = st.get("fill", "black") != "none" and num(st.get("fill-opacity", 1)) > 0
        stroked = st.get("stroke", "none") != "none" and num(st.get("stroke-opacity", 1)) > 0
        radius = num(st.get("stroke-width", 1)) * scale(m) / 2 if stroked else 0.0
        if stroked and st.get("stroke-linejoin", "miter") == "miter":
            radius *= num(st.get("stroke-miterlimit", 4))
        return (
            [
                dict(
                    polygon_in=[apply(m, q) for q in p],
                    stroke_radius_in=radius,
                    filled=filled,
                    transform=list(m),
                )
            ]
            if filled or stroked
            else []
        )

    def walk(el, m, parent, cid=None):
        m = mul(m, transform(el.get("transform", "")))
        st = style(el, parent)
        title = el.find(S + "title")
        if title is not None and title.text in expected:
            cid = expected[title.text]
        if cid and el.tag == S + "path":
            try:
                raw = points(el.get("d", ""))
                raw = [p for i, p in enumerate(raw) if i == 0 or math.dist(p, raw[i - 1]) > 1e-10]
                pm = mul(page_matrix, m)
                ps = [apply(pm, p) for p in raw]
                if cid in routes:
                    raise ValueError("Multiple connector paths unsupported")
                width = num(st.get("stroke-width", 1))
                routes[cid] = dict(points=ps, stroke_radius_in=width * scale(pm) / 2, transform=list(pm))
                if st.get("marker-mid", "none") != "none":
                    raise ValueError("marker-mid requires explicit support")
                for end, index, neighbor in [("start", 0, 1), ("end", -1, -2)]:
                    ref = st.get("marker-" + end, "none")
                    if ref == "none":
                        continue
                    match = re.fullmatch(r"url\([\s\"\']*#([^\s\"\')]+)[\s\"\']*\)", ref.strip())
                    if not match or match[1] not in ids:
                        raise ValueError("Unsupported marker reference " + ref)
                    marker = ids[match[1]]
                    ms = style(marker, {})
                    orient = marker.get("orient", "0")
                    d = sub(raw[index], raw[neighbor]) if end == "end" else sub(raw[neighbor], raw[index])
                    angle = (
                        math.atan2(d[1], d[0])
                        if orient in ("auto", "auto-start-reverse")
                        else math.radians(num(orient.removesuffix("deg")))
                    )
                    if end == "start" and orient == "auto-start-reverse":
                        angle += math.pi
                    units = marker.get("markerUnits", "strokeWidth")
                    if units not in ("strokeWidth", "userSpaceOnUse"):
                        raise ValueError("Unsupported markerUnits " + units)
                    u = width if units == "strokeWidth" else 1.0
                    mm = mul(
                        pm,
                        (
                            math.cos(angle) * u,
                            math.sin(angle) * u,
                            -math.sin(angle) * u,
                            math.cos(angle) * u,
                            *raw[index],
                        ),
                    )
                    if marker.get("viewBox"):
                        raise ValueError("marker viewBox is not supported; explicit gate failure")
                    mm = mul(mm, (1, 0, 0, 1, -num(marker.get("refX", 0)), -num(marker.get("refY", 0))))
                    if ms.get("overflow", marker.get("overflow", "hidden")) != "visible":
                        raise ValueError("Clipped marker viewport unsupported")
                    parts = primitive(marker, mm, {}, set())
                    if not parts:
                        raise ValueError("Referenced marker has no visible supported primitives")
                    arrows.append(
                        dict(
                            connector_id=cid,
                            end=end,
                            marker_id=match[1],
                            refX=num(marker.get("refX", 0)),
                            refY=num(marker.get("refY", 0)),
                            markerUnits=units,
                            orient=orient,
                            path_transform=list(pm),
                            marker_transform=list(mm),
                            parts=parts,
                        )
                    )
            except Exception as exc:
                error(cid, exc)
        for child in el:
            if child.tag not in (S + "defs", S + "marker"):
                walk(child, m, st, cid)

    walk(root, I, {})
    for cid in defs:
        if cid not in routes:
            error(cid, "Expected connector path missing")
    findings = []
    clearances = []

    def local_exception(arrow, pid, si, region):
        aid = arrow["connector_id"]
        ad = defs[aid]
        pd = defs[pid]
        owner_end = "to" if arrow["end"] == "end" else "from"
        for key, idx, seg in [("from", 0, 0), ("to", -1, len(routes[pid]["points"]) - 2)]:
            if ad[owner_end] != pd[key] or si != seg:
                continue
            # Local incident segment only. A shared source does not exempt a target arrow.
            endpoint = routes[pid]["points"][idx]
            tip = routes[aid]["points"][-1 if owner_end == "to" else 0]
            radius = (
                max(math.dist(q, tip) for part in arrow["parts"] for q in part["polygon_in"])
                + routes[pid]["stroke_radius_in"]
                + 0.1 / 25.4
            )
            if math.dist(endpoint, tip) <= radius and all(math.dist(q, endpoint) <= radius for q in region):
                return dict(
                    type="local_shared_endpoint",
                    node=ad[owner_end],
                    endpoint_in=endpoint,
                    radius_mm=radius * 25.4,
                    segment=si,
                    reason="Only incident segment inside marker-sized endpoint neighborhood",
                )
        # Existing exact exceptions require the entire affected region, not any overlap.
        for first, other in [(ad, pid), (pd, aid)]:
            for ex in first.get("routing_exceptions", []):
                r = ex.get("region")
                if (
                    ex.get("target_id") != other
                    or ex.get("type") not in ("crossing", "shared_trunk")
                    or not ex.get("reason")
                    or not r
                ):
                    continue
                if all(
                    r["x"] <= q[0] <= r["x"] + r["width"] and r["y"] <= q[1] <= r["y"] + r["height"]
                    for q in region
                ):
                    return ex
        return None

    for arrow in arrows:
        aid = arrow["connector_id"]
        for pid, route in routes.items():
            if pid == aid:
                continue
            best = math.inf
            for si, (a, b) in enumerate(zip(route["points"], route["points"][1:])):
                for part in arrow["parts"]:
                    dist, length, region = contact(a, b, part["polygon_in"], part["filled"])
                    clearance = dist - part["stroke_radius_in"] - route["stroke_radius_in"]
                    best = min(best, clearance)
                    if clearance > 1e-9:
                        continue
                    exception = local_exception(arrow, pid, si, region)
                    findings.append(
                        dict(
                            connector_id=pid,
                            arrow_connector_id=aid,
                            arrow_end=arrow["end"],
                            segment=si,
                            region_in=region,
                            centerline_interior_length_mm=length * 25.4,
                            visible_clearance_mm=clearance * 25.4,
                            line_stroke_radius_mm=route["stroke_radius_in"] * 25.4,
                            arrow_stroke_radius_mm=part["stroke_radius_in"] * 25.4,
                            decision="allowed_local_contact" if exception else "unexplained_overlap",
                            exception=exception,
                        )
                    )
            clearances.append(
                dict(
                    connector_id=pid,
                    arrow_connector_id=aid,
                    arrow_end=arrow["end"],
                    visible_clearance_mm=best * 25.4,
                )
            )
    issues = [
        dict(
            code="connector-visible-marker-overlap",
            severity="critical",
            message="Visible arrow intersects another connector stroke.",
            **f,
        )
        for f in findings
        if not f["exception"]
    ]
    issues += [
        dict(
            code="connector-marker-unsupported",
            severity="critical",
            message="Visible marker audit failed closed.",
            **r,
        )
        for r in unsupported
    ]
    return dict(
        status="fail" if issues else "pass",
        svg_path=str(svg_path),
        svg_sha256=hashlib.sha256(Path(svg_path).read_bytes()).hexdigest(),
        units="page inches; distances mm",
        method="transformed visible marker polygons versus connector stroke capsules; conservative singular-value stroke bound",
        connector_count=len(routes),
        marker_count=len(arrows),
        markers=arrows,
        findings=findings,
        pair_clearances=clearances,
        unsupported=unsupported,
        issues=issues,
    )
