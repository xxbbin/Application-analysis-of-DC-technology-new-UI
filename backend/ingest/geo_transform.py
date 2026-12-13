"""Affine registration and local CGCS2000 ellipsoid distance/area calculations."""
from dataclasses import dataclass
from math import cos, radians, sin, sqrt

import numpy as np
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.polygon import orient

DEFAULT_ANCHOR = (113.515, 22.130)
A = 6378137.0
E2 = 1 - (1 - 1 / 298.257222101) ** 2


def metres_per_degree(latitude: float) -> tuple[float, float]:
    phi = radians(latitude)
    q = 1 - E2 * sin(phi) ** 2
    return np.pi / 180 * A * cos(phi) / sqrt(q), np.pi / 180 * A * (1 - E2) / q ** 1.5


def check_lonlat(lon: float, lat: float) -> None:
    if not (-180 <= lon <= 180 and -90 < lat < 90):
        raise ValueError("经纬度超出有效范围")


@dataclass(frozen=True)
class LocalFrame:
    lon: float
    lat: float

    def __post_init__(self):
        check_lonlat(self.lon, self.lat)

    def from_geo(self, geom):
        dx, dy = metres_per_degree(self.lat)
        return affinity.affine_transform(geom, [dx, 0, 0, dy, -self.lon * dx, -self.lat * dy])

    def to_geo(self, geom):
        dx, dy = metres_per_degree(self.lat)
        return affinity.affine_transform(geom, [1 / dx, 0, 0, 1 / dy, self.lon, self.lat])


@dataclass(frozen=True)
class PixelTransform:
    frame: LocalFrame
    matrix: tuple[float, float, float, float, float, float]

    def to_metric(self, geom):
        return affinity.affine_transform(geom, self.matrix)

    def to_geo(self, geom):
        return self.frame.to_geo(self.to_metric(geom))

    def to_pixel(self, geom):
        a, b, d, e, x, y = self.matrix
        det = a * e - b * d
        return affinity.affine_transform(self.frame.from_geo(geom),
                                         [e/det, -b/det, -d/det, a/det,
                                          (b*y-e*x)/det, (d*x-a*y)/det])

    @property
    def m_per_pixel(self) -> float:
        a, b, d, e, _, _ = self.matrix
        return sqrt(abs(a * e - b * d))


def pixel_transform(width: int, height: int, *, center_lon: float = DEFAULT_ANCHOR[0],
                    center_lat: float = DEFAULT_ANCHOR[1], width_m: float | None = None,
                    height_m: float | None = None, m_per_pixel: float | None = None,
                    rotation_deg: float = 0, corners=None) -> PixelTransform:
    if corners is not None:
        if len(corners) != 4:
            raise ValueError("请按左上、右上、右下、左下输入四角经纬度")
        for lon, lat in corners:
            check_lonlat(lon, lat)
        center_lon, center_lat = np.mean(corners, axis=0)
        reference = LocalFrame(center_lon, center_lat)
        targets = (np.array(corners) - [center_lon, center_lat]) * metres_per_degree(center_lat)
        source = np.array([[0, 0, 1], [width, 0, 1], [width, height, 1], [0, height, 1]])
        values = np.linalg.lstsq(source, targets, rcond=None)[0]
        if np.max(np.linalg.norm(source @ values - targets, axis=1)) > max(.05, np.ptp(targets, axis=0).max() * .002):
            raise ValueError("四角未形成可用的仿射平行四边形，请调整配准点")
        matrix = (*values[:2, 0], *values[:2, 1], *values[2])
    else:
        reference = LocalFrame(center_lon, center_lat)
        sx = width_m / width if width_m is not None else m_per_pixel
        sy = height_m / height if height_m is not None else sx
        sx = sx if sx is not None else sy
        if sx is None or sy is None or min(sx, sy) <= 0:
            raise ValueError("请输入有效比例尺或实际图幅尺寸")
        theta = radians(rotation_deg)
        a, b, d, e = sx*cos(theta), -sy*sin(theta), -sx*sin(theta), -sy*cos(theta)
        matrix = (a, b, d, e, -(a*width+b*height)/2, -(d*width+e*height)/2)
    result = PixelTransform(reference, matrix)
    a, b, d, e, _, _ = matrix
    if not np.isfinite(matrix).all() or a * e - b * d >= -1e-10:
        raise ValueError("配准参数有误，或四角顺序反转")
    extent = result.to_geo(Polygon([(0, 0), (width, 0), (width, height), (0, height)]))
    check_lonlat(*extent.bounds[:2])
    check_lonlat(*extent.bounds[2:])
    return result


def polygon_parts(geom):
    if geom.is_empty:
        return
    if isinstance(geom, Polygon):
        yield geom
    elif hasattr(geom, "geoms"):
        for part in geom.geoms:
            yield from polygon_parts(part)


def repaired(geom):
    parts = list(polygon_parts(geom if geom.is_valid else geom.buffer(0)))
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def feature_geometry(geom) -> dict:
    parts = [orient(poly, sign=1) for poly in polygon_parts(geom)]
    return mapping(parts[0] if len(parts) == 1 else MultiPolygon(parts))


def area_m2(geo) -> float:
    point = geo.centroid
    return LocalFrame(point.x, point.y).from_geo(geo).area
