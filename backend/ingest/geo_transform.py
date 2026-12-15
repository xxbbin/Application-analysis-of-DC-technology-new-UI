"""Raster registration and local CGCS2000 ellipsoid distance/area calculations."""
from collections.abc import Callable
from dataclasses import dataclass
from math import cos, radians, sin, sqrt

import cv2
import numpy as np
from scipy.interpolate import RBFInterpolator
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.polygon import orient
from shapely.ops import transform as transform_geometry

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
    mode = "affine"
    rmse_m = 0.0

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


@dataclass(frozen=True)
class WarpedPixelTransform:
    frame: LocalFrame
    mode: str
    forward: Callable
    inverse: Callable
    rmse_m: float
    m_per_pixel: float
    segment_px: float | None = None

    @staticmethod
    def _warp(geom, mapping_fn):
        def coordinates(x, y, z=None):
            return tuple(mapping_fn(np.column_stack((x, y))).T)

        return transform_geometry(coordinates, geom)

    def to_metric(self, geom):
        # Straight pixel edges become curves under a spline.
        if self.segment_px:
            geom = geom.segmentize(self.segment_px)
        return self._warp(geom, self.forward)

    def to_geo(self, geom):
        return self.frame.to_geo(self.to_metric(geom))

    def to_pixel(self, geom):
        return self._warp(self.frame.from_geo(geom), self.inverse)


def _project(points, matrix):
    mapped = points @ matrix[:, :2].T + matrix[:, 2]
    return mapped[:, :2] / mapped[:, 2:]


def _no_collinear_triples(points):
    for i, point in enumerate(points[:-2]):
        for j in range(i + 1, len(points) - 1):
            a = points[j] - point
            b = points[j + 1:] - point
            if np.any(np.abs(a[0] * b[:, 1] - a[1] * b[:, 0]) <=
                      1e-10 * np.linalg.norm(a) * np.linalg.norm(b, axis=1)):
                return False
    return True


def _jacobian_determinants(mapping_fn, points, step=0.01):
    dx, dy = np.eye(2) * step
    east = (mapping_fn(points + dx) - mapping_fn(points - dx)) / (2 * step)
    down = (mapping_fn(points + dy) - mapping_fn(points - dy)) / (2 * step)
    return east[:, 0] * down[:, 1] - east[:, 1] * down[:, 0]


def _warped_transform(width, height, mode, pixels, geos):
    pixels, geos = np.asarray(pixels, dtype=float), np.asarray(geos, dtype=float)
    minimum = 4 if mode == "homography" else 6
    if len(pixels) < minimum:
        raise ValueError(f"此配准方法至少需要 {minimum} 组控制点")
    if not np.isfinite(pixels).all() or np.any(pixels < 0) or np.any(pixels > [width, height]):
        raise ValueError("图上控制点须位于图纸范围内")
    for point in geos:
        check_lonlat(*point)
    center = geos.mean(axis=0)
    frame = LocalFrame(*center)
    units = metres_per_degree(frame.lat)
    targets = (geos - center) * units
    source_affine = np.column_stack((pixels, np.ones(len(pixels))))
    target_affine = np.column_stack((targets, np.ones(len(targets))))
    if (len(np.unique(pixels, axis=0)) != len(pixels) or len(np.unique(targets, axis=0)) != len(targets)
            or np.linalg.matrix_rank(source_affine) < 3 or np.linalg.matrix_rank(target_affine) < 3):
        raise ValueError("控制点重合或共线，请选取分布更广的地标")

    corners = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=float)
    checks = np.vstack(([width / 2, height / 2], corners))
    segment_px = None
    if mode == "homography":
        if not _no_collinear_triples(pixels) or not _no_collinear_triples(targets):
            raise ValueError("透视配准的任意三组图上或实地控制点不得共线")
        matrix, _ = cv2.findHomography(pixels, targets, method=0)
        if matrix is None or not np.isfinite(matrix).all() or abs(np.linalg.det(matrix)) <= 1e-12:
            raise ValueError("无法求得有效的透视变换")
        denominators = corners @ matrix[2, :2] + matrix[2, 2]
        if not (np.all(denominators > 1e-9) or np.all(denominators < -1e-9)):
            raise ValueError("透视变换发生折叠或反转，请检查控制点")
        inverse_matrix = np.linalg.inv(matrix)

        def forward(points):
            return _project(points, matrix)

        def inverse(points):
            return _project(points, inverse_matrix)
    else:
        try:
            forward = RBFInterpolator(pixels, targets, kernel="thin_plate_spline", degree=1, smoothing=1e-6)
            inverse = RBFInterpolator(targets, pixels, kernel="thin_plate_spline", degree=1, smoothing=1e-6)
        except np.linalg.LinAlgError:
            raise ValueError("无法求得有效的薄板样条变换，请调整控制点") from None
        grid = [[width * x / 8, height * y / 8] for x in range(9) for y in range(9)]
        checks = np.vstack((checks, pixels, grid))
        segment_px = max(1, min(width, height) / 40)

    determinants = _jacobian_determinants(forward, checks)
    if not np.isfinite(determinants).all() or np.any(determinants >= 0):
        raise ValueError("配准发生折叠或反转，请检查控制点")
    for point in center + forward(checks) / units:
        check_lonlat(*point)
    comparison = (forward(pixels) if mode == "homography" and len(pixels) > 4
                  else source_affine @ np.linalg.lstsq(source_affine, targets, rcond=None)[0])
    rmse = float(np.sqrt(np.mean(np.sum((comparison - targets) ** 2, axis=1))))
    return WarpedPixelTransform(frame, mode, forward, inverse, rmse, sqrt(-determinants[0]), segment_px)


def pixel_transform(width: int, height: int, *, center_lon: float = DEFAULT_ANCHOR[0],
                    center_lat: float = DEFAULT_ANCHOR[1], width_m: float | None = None,
                    height_m: float | None = None, m_per_pixel: float | None = None,
                    rotation_deg: float = 0, corners=None, transform_mode=None,
                    control_points=None) -> PixelTransform | WarpedPixelTransform:
    if width <= 0 or height <= 0:
        raise ValueError("图纸尺寸须大于零")
    if transform_mode not in {None, "affine", "homography", "tps"}:
        raise ValueError("不支持的配准方法")
    if control_points is not None:
        if transform_mode == "affine":
            raise ValueError("控制点配准请选择透视或薄板样条变换")
        return _warped_transform(width, height, transform_mode or "homography",
                                 [pair["pixel"] for pair in control_points], [pair["geo"] for pair in control_points])
    if transform_mode == "tps":
        raise ValueError("薄板样条配准至少需要 6 组控制点")
    if transform_mode == "homography" and corners is None:
        raise ValueError("透视配准需要四角坐标或至少 4 组控制点")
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
        residual = np.max(np.linalg.norm(source @ values - targets, axis=1))
        if transform_mode == "homography" or residual > max(.05, np.ptp(targets, axis=0).max() * .002):
            if transform_mode == "affine":
                raise ValueError("四角未形成可用的仿射平行四边形，请调整配准点")
            return _warped_transform(width, height, "homography", source[:, :2], corners)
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
