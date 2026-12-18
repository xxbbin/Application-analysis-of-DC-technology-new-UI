"""CGCS2000 椭球上的局部方位等距投影与米制几何运算。"""

from dataclasses import dataclass
from math import atan, atan2, cos, degrees, hypot, radians, sin, sqrt, tan

from shapely import make_valid, union_all
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, transform

from .schemas import AreaGeometry, DistanceEdge, MultiPolygonGeometry, PolygonGeometry, XY

# CGCS2000 / GRS80 ellipsoid. Vincenty's direct and inverse geodesic algorithms.
_A = 6378137.0
_F = 1 / 298.257222101
_B = _A * (1 - _F)
_RADIAN_TOLERANCE = 1e-13


def _series(cos_sq_azimuth: float) -> tuple[float, float]:
    u = cos_sq_azimuth * ((_A / _B) ** 2 - 1)
    return (
        1 + u / 16384 * (4096 + u * (-768 + u * (320 - 175 * u))),
        u / 1024 * (256 + u * (-128 + u * (74 - 47 * u))),
    )


def _distance_correction(b: float, sigma: float, cos_mid: float) -> float:
    s, c = sin(sigma), cos(sigma)
    return b * s * (
        cos_mid + b / 4 * (c * (2 * cos_mid**2 - 1)
                          - b / 6 * cos_mid * (4 * s**2 - 3) * (4 * cos_mid**2 - 3))
    )


def _longitude_correction(sin_azimuth: float, cos_sq: float, sigma: float, cos_mid: float) -> float:
    c = _F / 16 * cos_sq * (4 + _F * (4 - 3 * cos_sq))
    return (1 - c) * _F * sin_azimuth * (
        sigma + c * sin(sigma) * (cos_mid + c * cos(sigma) * (2 * cos_mid**2 - 1))
    )


def _reduced_latitude(lat: float) -> float:
    return atan((1 - _F) * tan(radians(lat)))


def _extract_polygons(geometry: BaseGeometry) -> list[BaseGeometry]:
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return [] if geometry.is_empty else [geometry]
    parts = []
    for sub in getattr(geometry, "geoms", ()):
        parts.extend(_extract_polygons(sub))
    return parts


def _repair_transformed_polygon(geometry: BaseGeometry) -> BaseGeometry:
    if not geometry.is_valid:
        # At a shared vertex, projection and floating-point rounding can turn
        # valid clipped polygon components into crossing rings or line remnants.
        geometry = make_valid(geometry)
    parts = _extract_polygons(geometry)
    if not parts:
        return Polygon()
    repaired = parts[0] if len(parts) == 1 else union_all(parts)
    return repaired if isinstance(repaired, (Polygon, MultiPolygon)) else Polygon()


@dataclass(frozen=True)
class LocalProjection:
    origin_lonlat: XY

    def forward(self, lon: float, lat: float) -> XY:
        """返回距投影原点的测地距离按初始方位角分解得到的东、北坐标。"""
        lon0, lat0 = self.origin_lonlat
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("CGCS2000 坐标须为经纬度（度）")
        u1, u2 = _reduced_latitude(lat0), _reduced_latitude(lat)
        s1, c1, s2, c2 = sin(u1), cos(u1), sin(u2), cos(u2)
        delta = radians((lon - lon0 + 180) % 360 - 180)
        lam = delta
        for _ in range(100):
            east = c2 * sin(lam)
            north = c1 * s2 - s1 * c2 * cos(lam)
            sin_sigma = hypot(east, north)
            if sin_sigma == 0:
                return 0.0, 0.0
            cos_sigma = s1 * s2 + c1 * c2 * cos(lam)
            sigma = atan2(sin_sigma, cos_sigma)
            sin_azimuth = c1 * east / sin_sigma
            cos_sq = max(0.0, 1 - sin_azimuth**2)
            cos_mid = cos_sigma - 2 * s1 * s2 / cos_sq if cos_sq > 1e-15 else 0.0
            updated = delta + _longitude_correction(sin_azimuth, cos_sq, sigma, cos_mid)
            if abs(updated - lam) <= _RADIAN_TOLERANCE:
                a, b = _series(cos_sq)
                dist = _B * a * (sigma - _distance_correction(b, sigma, cos_mid))
                return dist * east / sin_sigma, dist * north / sin_sigma
            lam = updated
        raise ValueError("地块距离投影原点过远，局部测地投影未收敛")

    def inverse(self, x: float, y: float) -> XY:
        lon0, lat0 = self.origin_lonlat
        az = atan2(x, y)
        u1 = _reduced_latitude(lat0)
        s1, c1 = sin(u1), cos(u1)
        sigma1 = atan2(tan(u1), cos(az))
        sin_azimuth = c1 * sin(az)
        cos_sq = max(0.0, 1 - sin_azimuth**2)
        a, b = _series(cos_sq)
        initial = hypot(x, y) / (_B * a)
        sigma = initial
        for _ in range(100):
            cos_mid = cos(2 * sigma1 + sigma)
            updated = initial + _distance_correction(b, sigma, cos_mid)
            if abs(updated - sigma) <= _RADIAN_TOLERANCE:
                s, c = sin(sigma), cos(sigma)
                tmp = s1 * s - c1 * c * cos(az)
                lat = atan2(s1 * c + c1 * s * cos(az), (1 - _F) * sqrt(sin_azimuth**2 + tmp**2))
                lon = atan2(s * sin(az), c1 * c - s1 * s * cos(az))
                lon -= _longitude_correction(sin_azimuth, cos_sq, sigma, cos_mid)
                return (lon0 + degrees(lon) + 180) % 360 - 180, degrees(lat)
            sigma = updated
        raise ValueError("局部测地反算未收敛")

    def project(self, geometry: AreaGeometry) -> BaseGeometry:
        source = shape(geometry.model_dump())
        if source.is_empty or not source.is_valid:
            raise ValueError("用地或网格须为有效的非空多边形")
        projected = _repair_transformed_polygon(transform(self.forward, source))
        if not projected.is_valid or projected.area <= 0:
            raise ValueError("投影后的多边形无效或面积为零")
        return projected

    def unproject(self, geometry: BaseGeometry) -> AreaGeometry:
        geographic = _repair_transformed_polygon(transform(self.inverse, geometry))
        if geographic.is_empty or geographic.area <= 0:
            raise ValueError("反算后的多边形面积为零")
        payload = mapping(geographic)
        model = PolygonGeometry if geographic.geom_type == "Polygon" else MultiPolygonGeometry
        return model.model_validate(payload)


def projection_for(geometries: list[AreaGeometry]) -> LocalProjection | None:
    if not geometries:
        return None
    points = [shape(g.model_dump()).bounds for g in geometries]
    if any(bounds[0] != bounds[0] for bounds in points):
        raise ValueError("投影范围存在空多边形")
    return LocalProjection((
        (min(b[0] for b in points) + max(b[2] for b in points)) / 2,
        (min(b[1] for b in points) + max(b[3] for b in points)) / 2,
    ))


def area_m2(geometry: AreaGeometry, projection: LocalProjection | None = None) -> float:
    return (projection or projection_for([geometry])).project(geometry).area


def intersection_fraction(parcel: BaseGeometry, grid: BaseGeometry) -> float:
    return parcel.intersection(grid).area / parcel.area


def geometry_centroid(geometry: BaseGeometry) -> XY:
    center = geometry.centroid
    return center.x, center.y


def edge_distance(a: BaseGeometry, b: BaseGeometry) -> float:
    return a.distance(b)


def distance_edge(a_id, b_id, a, b, projection, kind="mst") -> DistanceEdge:
    start, end = nearest_points(a, b)
    points = ((start.x, start.y), (end.x, end.y))
    return DistanceEdge(
        from_id=a_id, to_id=b_id, distance_m=start.distance(end), coordinates_m=points,
        coordinates_lonlat=tuple(projection.inverse(*point) for point in points), kind=kind,
    )


def minimum_spanning_edges(
    geometries: dict[str, BaseGeometry], projection: LocalProjection, kind="mst"
) -> list[DistanceEdge]:
    """Prim：每个未接入结点只保留到已接入树的最近候选边。"""
    if len(geometries) < 2:
        return []
    remaining = set(geometries)
    last = min(remaining)
    nearest: dict[str, tuple[float, str]] = {}
    edges = []
    while True:
        remaining.remove(last)
        if not remaining:
            return edges
        for node in remaining:
            candidate = (edge_distance(geometries[last], geometries[node]), last)
            if node not in nearest or candidate < nearest[node]:
                nearest[node] = candidate
        node = min(remaining, key=lambda key: (*nearest[key], key))
        _, parent = nearest[node]
        edges.append(distance_edge(parent, node, geometries[parent], geometries[node], projection, kind))
        last = node
