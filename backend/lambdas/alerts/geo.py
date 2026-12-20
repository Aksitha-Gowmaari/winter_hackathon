"""Geographic calculations and spherical geodesic cell-radius intersection.

Supported WinterGuard pilot geographic limits (provisional engineering bounds;
exact AI grid cell dimensions require confirmation from the AI/data team):
- Latitudes must lie within [-75.0, +75.0] degrees.
- Cells whose boundaries span more than 180 degrees of longitude (crossing the
  antimeridian ±180°) or contain self-intersecting / zero-area / unclosed rings
  are rejected explicitly.
- Provisional cell dimension bounds (pending AI/data team contract):
  * MAX_CELL_EDGE_KM = 50.0 km per boundary edge
  * MAX_CELL_SPAN_KM = 100.0 km maximum vertex-to-vertex span
  * MAX_CELL_ASPECT_RATIO = 10.0 maximum km width/height ratio

Geodesic model & tolerance:
- Point-to-cell distances and point-in-polygon checks treat cell edges as
  spherical great-circle arcs on a sphere of radius R = 6371.0 km (matching
  `haversine_km`), computed via 3D unit vectors and gnomonic projection at the
  query point. This eliminates tangent-plane chord/latitude-curvature error on
  the spherical model.
- Note: Spherical Earth vs. WGS84 ellipsoid flattening introduces up to ~0.5%
  distance difference (~0.1 km at a 20 km radius).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

EARTH_RADIUS_KM = 6371.0
MIN_ALERT_RADIUS_KM = 2.0
MAX_ALERT_RADIUS_KM = 20.0
PILOT_MAX_ABS_LATITUDE = 75.0
MAX_CELL_EDGE_KM = 50.0
MAX_CELL_SPAN_KM = 100.0
MAX_CELL_ASPECT_RATIO = 10.0


def validate_latitude(value: Any, field_name: str = "latitude") -> float:
    """Validate that a latitude is finite, in [-90, 90], and within pilot limits (±75°)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be numeric.")
    lat = float(value)
    if not math.isfinite(lat) or lat < -90.0 or lat > 90.0:
        raise ValueError(f"{field_name} must be between -90 and 90 degrees.")
    if abs(lat) > PILOT_MAX_ABS_LATITUDE:
        raise ValueError(
            f"{field_name} exceeds supported WinterGuard pilot limit (±{PILOT_MAX_ABS_LATITUDE}°)."
        )
    return lat


def validate_longitude(value: Any, field_name: str = "longitude") -> float:
    """Validate that a longitude is a finite number in [-180, 180]."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be numeric.")
    lon = float(value)
    if not math.isfinite(lon) or lon < -180.0 or lon > 180.0:
        raise ValueError(f"{field_name} must be between -180 and 180 degrees.")
    return lon


def validate_alert_radius_km(value: Any) -> float:
    """Validate that alert_radius_km is finite and within [2, 20] km."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("alert_radius_km must be numeric.")
    radius = float(value)
    if (
        not math.isfinite(radius)
        or radius < MIN_ALERT_RADIUS_KM
        or radius > MAX_ALERT_RADIUS_KM
    ):
        raise ValueError(
            f"alert_radius_km must be between {MIN_ALERT_RADIUS_KM} and {MAX_ALERT_RADIUS_KM} km."
        )
    return radius


def _wrap_delta_lon(delta_lon: float) -> float:
    """Wrap a longitude difference into [-180, 180] degrees."""
    return ((delta_lon + 180.0) % 360.0) - 180.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometres using the Haversine formula."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(_wrap_delta_lon(lon2 - lon1))

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def _latlon_to_unit_vector(lat: float, lon: float) -> tuple[float, float, float]:
    phi = math.radians(lat)
    lam = math.radians(lon)
    cos_phi = math.cos(phi)
    return (cos_phi * math.cos(lam), cos_phi * math.sin(lam), math.sin(phi))


def _dot(u: tuple[float, float, float], v: tuple[float, float, float]) -> float:
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _cross(
    u: tuple[float, float, float], v: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )


def _norm(u: tuple[float, float, float]) -> float:
    return math.sqrt(_dot(u, u))


def _angular_distance_rad(
    u: tuple[float, float, float], v: tuple[float, float, float]
) -> float:
    return math.atan2(_norm(_cross(u, v)), _dot(u, v))


def spherical_point_to_arc_km(
    p_lat: float,
    p_lon: float,
    a_lat: float,
    a_lon: float,
    b_lat: float,
    b_lon: float,
) -> float:
    """Exact spherical great-circle distance from point P to minor arc AB in km."""
    p = _latlon_to_unit_vector(p_lat, p_lon)
    a = _latlon_to_unit_vector(a_lat, a_lon)
    b = _latlon_to_unit_vector(b_lat, b_lon)

    n = _cross(a, b)
    n_norm = _norm(n)
    if n_norm <= 1e-12:
        return min(_angular_distance_rad(p, a), _angular_distance_rad(p, b)) * EARTH_RADIUS_KM

    n_hat = (n[0] / n_norm, n[1] / n_norm, n[2] / n_norm)
    p_dot_n = _dot(p, n_hat)
    q_proj = (
        p[0] - p_dot_n * n_hat[0],
        p[1] - p_dot_n * n_hat[1],
        p[2] - p_dot_n * n_hat[2],
    )
    q_norm = _norm(q_proj)

    if q_norm > 1e-12:
        q = (q_proj[0] / q_norm, q_proj[1] / q_norm, q_proj[2] / q_norm)
        on_arc = (
            _dot(_cross(a, q), n_hat) >= -1e-12
            and _dot(_cross(q, b), n_hat) >= -1e-12
        )
        if on_arc:
            return math.atan2(abs(p_dot_n), q_norm) * EARTH_RADIUS_KM

    return min(_angular_distance_rad(p, a), _angular_distance_rad(p, b)) * EARTH_RADIUS_KM


def _polygon_area_nonzero(vertices: Sequence[tuple[float, float]]) -> bool:
    """Return True if a polygon has positive planar area (non-degenerate)."""
    area = 0.0
    n = len(vertices)
    for i in range(n):
        lat1, lon1 = vertices[i]
        lat2, lon2 = vertices[(i + 1) % n]
        area += lon1 * lat2 - lon2 * lat1
    return abs(area) > 1e-12


def _point_on_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> bool:
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > 1e-12:
        return False
    return (
        min(ax, bx) - 1e-12 <= px <= max(ax, bx) + 1e-12
        and min(ay, by) - 1e-12 <= py <= max(ay, by) + 1e-12
    )


def _segments_intersect(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> bool:
    """Return True if closed segments a1-a2 and b1-b2 intersect."""

    def _orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[1] - p[1]) * (r[0] - q[0]) - (q[0] - p[0]) * (r[1] - q[1])

    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)

    if (o1 > 1e-12 and o2 < -1e-12 or o1 < -1e-12 and o2 > 1e-12) and (
        o3 > 1e-12 and o4 < -1e-12 or o3 < -1e-12 and o4 > 1e-12
    ):
        return True
    if abs(o1) <= 1e-12 and _point_on_segment(b1[0], b1[1], a1[0], a1[1], a2[0], a2[1]):
        return True
    if abs(o2) <= 1e-12 and _point_on_segment(b2[0], b2[1], a1[0], a1[1], a2[0], a2[1]):
        return True
    if abs(o3) <= 1e-12 and _point_on_segment(a1[0], a1[1], b1[0], b1[1], b2[0], b2[1]):
        return True
    if abs(o4) <= 1e-12 and _point_on_segment(a2[0], a2[1], b1[0], b1[1], b2[0], b2[1]):
        return True
    return False


def _validate_polygon_dimensions(vertices: Sequence[tuple[float, float]]) -> None:
    """Enforce maximum cell edge, span, and aspect-ratio bounds."""
    n = len(vertices)
    for i in range(n):
        lat1, lon1 = vertices[i]
        lat2, lon2 = vertices[(i + 1) % n]
        edge_km = haversine_km(lat1, lon1, lat2, lon2)
        if edge_km > MAX_CELL_EDGE_KM:
            raise ValueError(
                f"Cell boundary edge length ({edge_km:.2f} km) exceeds supported limit ({MAX_CELL_EDGE_KM} km)."
            )

    max_span_km = 0.0
    for i in range(n):
        for j in range(i + 1, n):
            span_km = haversine_km(
                vertices[i][0], vertices[i][1], vertices[j][0], vertices[j][1]
            )
            if span_km > max_span_km:
                max_span_km = span_km
    if max_span_km > MAX_CELL_SPAN_KM:
        raise ValueError(
            f"Cell boundary span ({max_span_km:.2f} km) exceeds supported limit ({MAX_CELL_SPAN_KM} km)."
        )

    lats = [v[0] for v in vertices]
    lons = [v[1] for v in vertices]
    mid_lat = (min(lats) + max(lats)) / 2.0
    height_km = haversine_km(min(lats), min(lons), max(lats), min(lons))
    width_km = haversine_km(mid_lat, min(lons), mid_lat, max(lons))
    smaller = min(height_km, width_km)
    larger = max(height_km, width_km)
    if smaller <= 1e-6 or (larger / smaller) > MAX_CELL_ASPECT_RATIO:
        raise ValueError(
            f"Elongated cell geometry exceeds supported aspect ratio ({MAX_CELL_ASPECT_RATIO}:1)."
        )


def _validate_polygon_edges(vertices: Sequence[tuple[float, float]]) -> None:
    """Reject duplicate consecutive vertices, antimeridian spans, and self-intersections."""
    n = len(vertices)
    for i in range(n):
        lat1, lon1 = vertices[i]
        lat2, lon2 = vertices[(i + 1) % n]
        if abs(lat1 - lat2) <= 1e-12 and abs(lon1 - lon2) <= 1e-12:
            raise ValueError("Cell boundary cannot contain duplicate consecutive vertices.")
        if abs(lon2 - lon1) > 180.0:
            raise ValueError(
                "Cell boundaries crossing the antimeridian (±180° longitude) are not supported."
            )

    for i in range(n):
        a1 = vertices[i]
        a2 = vertices[(i + 1) % n]
        for j in range(i + 1, n):
            if j == (i + 1) % n or i == (j + 1) % n:
                continue
            b1 = vertices[j]
            b2 = vertices[(j + 1) % n]
            if _segments_intersect(a1, a2, b1, b2):
                raise ValueError("Cell boundary polygon must not be self-intersecting.")

    _validate_polygon_dimensions(vertices)


def _parse_vertex(item: Any) -> tuple[float, float]:
    if isinstance(item, Mapping):
        lat_raw = item.get("latitude") if "latitude" in item else item.get("lat")
        lon_raw = item.get("longitude") if "longitude" in item else item.get("lon")
        if lon_raw is None:
            lon_raw = item.get("lng")
        return (
            validate_latitude(lat_raw, "boundary latitude"),
            validate_longitude(lon_raw, "boundary longitude"),
        )
    if isinstance(item, (list, tuple)) and len(item) == 2:
        return (
            validate_latitude(item[0], "boundary latitude"),
            validate_longitude(item[1], "boundary longitude"),
        )
    raise ValueError("Boundary vertex must be [lat, lon] or {latitude, longitude}.")


def _parse_geojson_point(pt: Any) -> tuple[float, float]:
    if not isinstance(pt, (list, tuple)) or len(pt) not in (2, 3):
        raise ValueError("GeoJSON Polygon point must be [lon, lat] or [lon, lat, alt].")
    if len(pt) == 3 and (
        isinstance(pt[2], bool)
        or not isinstance(pt[2], (int, float))
        or not math.isfinite(float(pt[2]))
    ):
        raise ValueError("GeoJSON Polygon altitude must be finite numeric if provided.")
    lon = validate_longitude(pt[0], "boundary longitude")
    lat = validate_latitude(pt[1], "boundary latitude")
    return (lat, lon)


@dataclass(frozen=True)
class CellBoundary:
    """Validated geographic boundary (polygon or bounding box) for a prediction cell."""

    vertices: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if len(self.vertices) < 3:
            raise ValueError("Cell boundary must contain at least 3 vertices.")
        cleaned = tuple(
            (
                validate_latitude(lat, "boundary latitude"),
                validate_longitude(lon, "boundary longitude"),
            )
            for lat, lon in self.vertices
        )
        _validate_polygon_edges(cleaned)
        if not _polygon_area_nonzero(cleaned):
            raise ValueError("Cell boundary polygon must have non-zero area.")
        object.__setattr__(self, "vertices", cleaned)

    @classmethod
    def from_raw(cls, raw: CellBoundary | Mapping[str, Any] | Sequence[Any]) -> CellBoundary:
        """Parse bounding-box dict, GeoJSON Polygon, or vertex list into CellBoundary."""
        if isinstance(raw, CellBoundary):
            return raw

        if isinstance(raw, Mapping):
            if "min_lat" in raw or "minLat" in raw:
                min_lat = validate_latitude(
                    raw.get("min_lat", raw.get("minLat")), "min_lat"
                )
                max_lat = validate_latitude(
                    raw.get("max_lat", raw.get("maxLat")), "max_lat"
                )
                min_lon = validate_longitude(
                    raw.get("min_lon", raw.get("minLon")), "min_lon"
                )
                max_lon = validate_longitude(
                    raw.get("max_lon", raw.get("maxLon")), "max_lon"
                )
                if min_lat >= max_lat or min_lon >= max_lon:
                    raise ValueError(
                        "Bounding box must satisfy min_lat < max_lat and min_lon < max_lon."
                    )
                if (max_lon - min_lon) > 180.0:
                    raise ValueError(
                        "Bounding box spanning > 180° longitude (antimeridian) is not supported."
                    )
                return cls(
                    vertices=(
                        (min_lat, min_lon),
                        (min_lat, max_lon),
                        (max_lat, max_lon),
                        (max_lat, min_lon),
                    )
                )

            if raw.get("type") == "Polygon":
                coords = raw.get("coordinates")
                if not isinstance(coords, (list, tuple)) or not coords:
                    raise ValueError("GeoJSON Polygon must include an outer ring.")
                if len(coords) > 1:
                    raise ValueError(
                        "GeoJSON Polygon interior rings (holes) are not supported."
                    )
                outer = coords[0]
                if not isinstance(outer, (list, tuple)) or len(outer) < 4:
                    raise ValueError(
                        "GeoJSON Polygon outer ring must be a closed ring with at least 4 points."
                    )
                ring = [_parse_geojson_point(pt) for pt in outer]
                if ring[0] != ring[-1]:
                    raise ValueError(
                        "GeoJSON Polygon outer ring must be closed (first == last)."
                    )
                return cls(vertices=tuple(ring[:-1]))

            if isinstance(raw.get("vertices"), (list, tuple)):
                raw = raw["vertices"]
            else:
                raise ValueError("Unsupported cell boundary mapping format.")

        if isinstance(raw, (list, tuple)):
            pts = [_parse_vertex(pt) for pt in raw]
            if len(pts) >= 4 and pts[0] == pts[-1]:
                pts = pts[:-1]
            return cls(vertices=tuple(pts))

        raise ValueError("Cell boundaries must be a mapping or sequence of vertices.")


def point_in_polygon(
    lat: float, lon: float, vertices: Sequence[tuple[float, float]]
) -> bool:
    """Return True if (lat, lon) lies inside or on the great-circle polygon."""
    n = len(vertices)
    if n < 3:
        return False

    # Project vertices onto the gnomonic tangent plane centered at (lat, lon).
    # Great-circle arcs project to exact straight segments in this plane.
    p = _latlon_to_unit_vector(lat, lon)
    lam = math.radians(lon)
    east = (-math.sin(lam), math.cos(lam), 0.0)
    north = _cross(p, east)

    projected: list[tuple[float, float]] = []
    for v_lat, v_lon in vertices:
        v = _latlon_to_unit_vector(v_lat, v_lon)
        denom = _dot(p, v)
        if denom <= 0.1:
            return False
        projected.append((_dot(v, east) / denom, _dot(v, north) / denom))

    inside = False
    for i in range(n):
        x1, y1 = projected[i]
        x2, y2 = projected[(i + 1) % n]

        if _point_on_segment(0.0, 0.0, x1, y1, x2, y2):
            return True

        intersects = (y1 > 0.0) != (y2 > 0.0)
        if intersects:
            x_intersect = (x2 - x1) * (-y1) / (y2 - y1) + x1
            if 0.0 <= x_intersect:
                inside = not inside
    return inside


def min_distance_to_boundary_km(
    lat: float, lon: float, boundary: CellBoundary
) -> float:
    """Return exact spherical great-circle distance in km from (lat, lon) to cell."""
    vertices = boundary.vertices
    if point_in_polygon(lat, lon, vertices):
        return 0.0

    min_dist = float("inf")
    n = len(vertices)
    for i in range(n):
        lat_a, lon_a = vertices[i]
        lat_b, lon_b = vertices[(i + 1) % n]
        dist = spherical_point_to_arc_km(lat, lon, lat_a, lon_a, lat_b, lon_b)
        if dist < min_dist:
            min_dist = dist
    return min_dist


def cell_intersects_radius(
    user_lat: float,
    user_lon: float,
    alert_radius_km: float,
    cell_lat: float | None,
    cell_lon: float | None,
    cell_boundaries: CellBoundary | None = None,
) -> bool:
    """Return True if the prediction cell intersects the user's alert circle."""
    if cell_boundaries is not None:
        return (
            min_distance_to_boundary_km(user_lat, user_lon, cell_boundaries)
            <= alert_radius_km
        )
    if cell_lat is not None and cell_lon is not None:
        return haversine_km(user_lat, user_lon, cell_lat, cell_lon) <= alert_radius_km
    return False
