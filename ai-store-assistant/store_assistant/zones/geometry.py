"""Zone geometry and polygon validation (normalized coordinates)."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from store_assistant.domain import VALID_ZONE_TYPES, BBox, Zone

Point = tuple[float, float]


def validate_polygon(points: Iterable[Sequence[float]]) -> list[Point]:
    """Validate a normalized polygon (0..1 coordinates) and return clean points."""
    polygon: list[Point] = []
    for raw in points:
        if len(raw) != 2:
            raise ValueError("Each polygon point must have exactly two coordinates")
        x, y = float(raw[0]), float(raw[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("Polygon coordinates must be finite numbers")
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError("Polygon coordinates must be normalized in [0, 1]")
        polygon.append((x, y))
    if len(polygon) < 3:
        raise ValueError("A zone polygon needs at least 3 points")
    if polygon_area(polygon) <= 1e-9:
        raise ValueError("Zone polygon area must be greater than zero")
    if is_self_intersecting(polygon):
        raise ValueError("Zone polygon must not self-intersect")
    return polygon


def validate_zone_type(zone_type: str) -> str:
    normalized = (zone_type or "").strip().lower()
    if normalized not in VALID_ZONE_TYPES:
        raise ValueError(f"Unsupported zone_type {zone_type!r}; expected one of {VALID_ZONE_TYPES}")
    return normalized


def polygon_area(points: Sequence[Point]) -> float:
    if len(points) < 3:
        return 0.0
    area = 0.0
    for idx, (x1, y1) in enumerate(points):
        x2, y2 = points[(idx + 1) % len(points)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def polygon_centroid(points: Sequence[Point]) -> Point:
    if not points:
        return (0.0, 0.0)
    sx = sum(p[0] for p in points) / len(points)
    sy = sum(p[1] for p in points) / len(points)
    return (sx, sy)


def point_on_segment(point: Point, a: Point, b: Point, eps: float = 1e-9) -> bool:
    px, py = point
    ax, ay = a
    bx, by = b
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > eps:
        return False
    return (
        min(ax, bx) - eps <= px <= max(ax, bx) + eps
        and min(ay, by) - eps <= py <= max(ay, by) + eps
    )


def point_in_polygon(x: float, y: float, polygon: Sequence[Point]) -> bool:
    """Ray-casting point-in-polygon; points on edges count as inside."""
    if len(polygon) < 3:
        return False
    inside = False
    count = len(polygon)
    for idx in range(count):
        a = polygon[idx]
        b = polygon[(idx + 1) % count]
        if point_on_segment((x, y), a, b):
            return True
        ax, ay = a
        bx, by = b
        if (ay > y) != (by > y):
            x_intersect = (bx - ax) * (y - ay) / (by - ay) + ax
            if x < x_intersect:
                inside = not inside
    return inside


def _orient(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Strict intersection test for non-adjacent polygon edges."""
    o1 = _orient(a, b, c)
    o2 = _orient(a, b, d)
    o3 = _orient(c, d, a)
    o4 = _orient(c, d, b)
    eps = 1e-12
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    # Collinear overlap cases
    def on_seg(p: Point, q: Point, r: Point) -> bool:
        return (
            min(p[0], q[0]) - eps <= r[0] <= max(p[0], q[0]) + eps
            and min(p[1], q[1]) - eps <= r[1] <= max(p[1], q[1]) + eps
        )

    if abs(o1) <= eps and on_seg(a, b, c):
        return True
    if abs(o2) <= eps and on_seg(a, b, d):
        return True
    if abs(o3) <= eps and on_seg(c, d, a):
        return True
    if abs(o4) <= eps and on_seg(c, d, b):
        return True
    return False


def is_self_intersecting(polygon: Sequence[Point]) -> bool:
    """Return True when two non-adjacent polygon edges cross or overlap."""
    count = len(polygon)
    if count < 4:
        return False
    for i in range(count):
        a = polygon[i]
        b = polygon[(i + 1) % count]
        for j in range(i + 1, count):
            if j == i or (j + 1) % count == i or (i + 1) % count == j:
                continue
            c = polygon[j]
            d = polygon[(j + 1) % count]
            if _segments_intersect(a, b, c, d):
                return True
    return False


def normalize_point(x: float, y: float, width: float, height: float) -> Point:
    if width <= 0 or height <= 0:
        raise ValueError("Frame width and height must be positive")
    nx = min(max(float(x) / float(width), 0.0), 1.0)
    ny = min(max(float(y) / float(height), 0.0), 1.0)
    return (nx, ny)


def bbox_center_normalized(bbox: BBox, width: float, height: float) -> Point:
    return normalize_point(bbox.cx, bbox.cy, width, height)


def zones_for_point(zones: Sequence[Zone], x: float, y: float) -> list[Zone]:
    return [zone for zone in zones if point_in_polygon(x, y, zone.polygon)]


def zones_for_bbox(zones: Sequence[Zone], bbox: BBox, width: float, height: float) -> list[Zone]:
    nx, ny = bbox_center_normalized(bbox, width, height)
    return zones_for_point(zones, nx, ny)
