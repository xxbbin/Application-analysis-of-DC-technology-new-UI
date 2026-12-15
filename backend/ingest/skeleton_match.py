"""Local alignment of raster road and water linework to geographic references."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product

import cv2
import numpy as np
from scipy.ndimage import map_coordinates
from scipy.optimize import minimize

from . import tianditu_proxy
from .geo_transform import check_lonlat, metres_per_degree, pixel_transform


MISSING_REFERENCE = "道路骨架匹配需要开启天地图底图（配置天地图 Key）或上传参考路网 GeoJSON，也可改用 4 控制点或 6 控制点配准。"
MERCATOR_LIMIT = 85.05112878


def _thin(mask):
    """Zhang–Suen thinning with separately applied deletion subiterations."""
    padded = np.pad(mask.astype(np.uint8), 1)
    center = padded[1:-1, 1:-1]
    neighbors = (padded[:-2, 1:-1], padded[:-2, 2:], padded[1:-1, 2:], padded[2:, 2:],
                 padded[2:, 1:-1], padded[2:, :-2], padded[1:-1, :-2], padded[:-2, :-2])
    n, _, e, _, s, _, w, _ = neighbors
    while True:
        changed = False
        for first in (True, False):
            count = sum(neighbors)
            transitions = sum((a == 0) & (b == 1) for a, b in zip(neighbors, (*neighbors[1:], n)))
            corner1, corner2 = (n * e * s, e * s * w) if first else (n * e * w, n * s * w)
            remove = (center == 1) & (count >= 2) & (count <= 6) & (transitions == 1) & (corner1 == 0) & (corner2 == 0)
            changed |= bool(remove.any())
            center[remove] = 0
        if not changed:
            return center.copy()


def _preview_lines(mask):
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    longest = sorted(contours, key=lambda line: cv2.arcLength(line, False), reverse=True)[:120]
    return [cv2.approxPolyDP(line, 1.3, False).reshape(-1, 2).tolist()
            for line in longest if len(line) >= 2 and cv2.arcLength(line, False) >= 5]


def _clean_components(mask, minimum):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    keep = stats[:, cv2.CC_STAT_AREA] >= minimum
    keep[0] = False
    return keep[labels].astype(np.uint8)


def _skeleton(rgb, active, *, vector_tiles=False):
    hue, sat, value = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    water = active & (hue >= 78) & (hue <= 125) & (sat >= (18 if vector_tiles else 55)) & (value >= 115)
    water = cv2.morphologyEx(water.astype(np.uint8), cv2.MORPH_CLOSE, kernel)
    water = _clean_components(water, 22)
    coast = np.zeros_like(water)
    contours, _ = cv2.findContours(water, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(coast, contours, -1, 1, 1)

    bright = ((sat <= 48) & (value >= 215))
    if vector_tiles:
        bright |= ((hue <= 38) | (hue >= 167)) & (sat >= 55) & (value >= 185)
    corridors = cv2.morphologyEx((bright & active & ~water.astype(bool)).astype(np.uint8), cv2.MORPH_CLOSE, kernel)
    half_width = max(6, min(rgb.shape[:2]) * (.022 if vector_tiles else .045))
    distance = cv2.distanceTransform(np.pad(corridors, 1), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
    broad = distance > half_width
    if broad.any():
        distance_to_background = cv2.distanceTransform((~broad).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        corridors[distance_to_background <= half_width] = 0
    # Suppress isolated lettering and contour fragments before scoring.
    roads = _clean_components(corridors, 20)
    return (_thin(roads) | coast) & active.astype(np.uint8)


def extract_plan_skeleton(rgb, mask):
    skeleton = _skeleton(rgb, mask > 0)
    return skeleton, _preview_lines(skeleton)


def _canvas_shape(bounds_m, resolution_m):
    west, south, east, north = bounds_m
    return (round((north - south) / resolution_m) + 1, round((east - west) / resolution_m) + 1)


def _local_to_geo(points, frame):
    return (np.asarray(points) / metres_per_degree(frame.lat) + [frame.lon, frame.lat]).tolist()


def _geojson_lines(obj):
    kind = obj.get("type")
    coordinates = obj.get("coordinates")
    if kind == "FeatureCollection":
        for feature in obj["features"]:
            yield from _geojson_lines(feature)
    elif kind == "Feature":
        if obj["geometry"] is not None:
            yield from _geojson_lines(obj["geometry"])
    elif kind == "LineString":
        yield coordinates, False
    elif kind in {"MultiLineString", "Polygon"}:
        for line in coordinates:
            yield line, kind == "Polygon"
    elif kind == "MultiPolygon":
        for polygon in coordinates:
            for line in polygon:
                yield line, True
    elif kind == "GeometryCollection":
        for geometry in obj["geometries"]:
            yield from _geojson_lines(geometry)


def extract_reference_skeleton_from_geojson(geojson_obj, frame, bounds_m, resolution_m):
    canvas = np.zeros(_canvas_shape(bounds_m, resolution_m), np.uint8)
    west, _, _, north = bounds_m
    origin = np.array([frame.lon, frame.lat])
    units = metres_per_degree(frame.lat)
    try:
        for line, closed in _geojson_lines(geojson_obj):
            points = np.asarray(line, dtype=float)
            if points.ndim != 2 or points.shape[1] < 2 or len(points) < 2:
                raise ValueError
            points = points[:, :2]
            if not np.all((np.abs(points[:, 0]) <= 180) & (np.abs(points[:, 1]) < 90)):
                raise ValueError
            metric = (points - origin) * units
            px = (metric - [west, north]) / [resolution_m, -resolution_m]
            # OpenCV clips segments to the canvas, including lines with both endpoints outside.
            for a, b in zip(px, np.roll(px, -1, axis=0) if closed else px[1:]):
                a, b = tuple(np.rint(a).astype(np.int64)), tuple(np.rint(b).astype(np.int64))
                if max(map(abs, (*a, *b))) > 2**30:
                    raise ValueError
                cv2.line(canvas, a, b, 1, 1)
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, cv2.error):
        raise ValueError("参考路网 GeoJSON 的经纬度或线面结构无效") from None
    return canvas, _reference_preview(canvas, frame, bounds_m, resolution_m)


def _reference_preview(mask, frame, bounds_m, resolution_m):
    west, _, _, north = bounds_m
    return [_local_to_geo(np.asarray(line) * [resolution_m, -resolution_m] + [west, north], frame)
            for line in _preview_lines(mask)]


def _world_pixels(lon, lat, zoom):
    size = 256 * 2**zoom
    y = np.arcsinh(np.tan(np.deg2rad(np.clip(lat, -MERCATOR_LIMIT, MERCATOR_LIMIT))))
    return (lon + 180) / 360 * size, (1 - y / np.pi) * size / 2


def extract_reference_skeleton_from_tianditu(tianditu_tk, frame, bounds_m, resolution_m):
    west, south, east, north = bounds_m
    dx, dy = metres_per_degree(frame.lat)
    left, right = frame.lon + np.array([west, east]) / dx
    bottom, top = frame.lat + np.array([south, north]) / dy
    if not (-180 <= left < right <= 180 and -MERCATOR_LIMIT <= bottom < top <= MERCATOR_LIMIT):
        raise ValueError("匹配范围超出天地图瓦片覆盖范围")
    for zoom in range(16, 11, -1):
        tile_min = np.floor(np.asarray(_world_pixels(left, top, zoom)) / 256).astype(int)
        tile_max = np.floor(np.asarray(_world_pixels(right, bottom, zoom)) / 256).astype(int)
        x0, y0 = np.clip(tile_min, 0, 2**zoom - 1)
        x1, y1 = np.clip(tile_max, 0, 2**zoom - 1)
        if (x1 - x0 + 1) * (y1 - y0 + 1) <= 25:
            break
    else:
        raise ValueError("匹配范围过大，请缩小图纸落位范围后重试")

    tiles = list(product(range(x0, x1 + 1), range(y0, y1 + 1)))
    mosaic = np.empty(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256, 3), dtype=np.uint8)

    def fetch(tile):
        x, y = tile
        response = tianditu_proxy._tile("vec", zoom, int(x), int(y), tianditu_tk)
        image = cv2.imdecode(np.frombuffer(response.body, np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape != (256, 256, 3):
            raise ValueError("天地图返回不可用的矢量瓦片")
        return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for (x, y), image in zip(tiles, pool.map(fetch, tiles)):
            i, j = (y - y0) * 256, (x - x0) * 256
            mosaic[i:i + 256, j:j + 256] = image
    height, width = _canvas_shape(bounds_m, resolution_m)
    lon = left + np.arange(width) * resolution_m / dx
    lat = top - np.arange(height) * resolution_m / dy
    x, y = _world_pixels(lon, lat, zoom)
    coords = np.meshgrid((x - x0 * 256).astype(np.float32), (y - y0 * 256).astype(np.float32))
    rgb = cv2.remap(mosaic, *coords, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    skeleton = _skeleton(rgb, np.ones((height, width), dtype=bool), vector_tiles=True)
    return skeleton, _reference_preview(skeleton, frame, bounds_m, resolution_m)


def match_plan_to_reference_skeleton(plan, initial_corners, *, tianditu_tk=None, reference_geojson=None):
    if reference_geojson is None and not (tianditu_tk or "").strip():
        raise ValueError(MISSING_REFERENCE)
    height, width = plan.rgb.shape[:2]
    transform = pixel_transform(width, height, corners=initial_corners, transform_mode="homography")
    frame = transform.frame
    corners = transform.forward(np.array([(0, 0), (width, 0), (width, height), (0, height)]))
    center = corners.mean(axis=0)
    span = np.ptp(corners, axis=0).max()
    radius = np.linalg.norm(corners - center, axis=1).max()
    margin = radius * 1.25 + span * .32
    bounds = (*tuple(center - margin), *tuple(center + margin))
    resolution = span / 650
    plan_mask, plan_lines = extract_plan_skeleton(plan.rgb, plan.mask)
    yy, xx = np.nonzero(plan_mask)
    if len(xx) < 20:
        raise ValueError("图纸未检出足够的道路或水岸线")
    # Select across the full image, with bounded scoring cost independent of image resolution.
    sample = np.linspace(0, len(xx) - 1, min(1500, len(xx)), dtype=int)
    points = transform.forward(np.column_stack((xx[sample], yy[sample]))) - center
    if reference_geojson is not None:
        reference, reference_lines = extract_reference_skeleton_from_geojson(reference_geojson, frame, bounds, resolution)
    else:
        reference, reference_lines = extract_reference_skeleton_from_tianditu(tianditu_tk, frame, bounds, resolution)
    if np.count_nonzero(reference) < 10:
        raise ValueError("匹配范围内未检出足够的参考道路或水岸线")

    max_distance = max(50., .055 * span)
    distances = np.minimum(cv2.distanceTransform(1 - reference, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) * resolution,
                           max_distance)
    west, _, _, north = bounds

    def apply(xy, parameters):
        dx, dy, scale, degrees = parameters
        angle = np.deg2rad(degrees)
        c, s = np.cos(angle), np.sin(angle)
        return xy @ np.array([[c, s], [-s, c]]) * scale + center + [dx * span, dy * span]

    def errors(parameters):
        metric = apply(points, parameters)
        raster = (metric - [west, north]) / [resolution, -resolution]
        return map_coordinates(distances, raster.T[::-1], order=1, mode="constant", cval=max_distance)

    def score(parameters):
        error = errors(parameters)
        return float(np.mean(error**2))

    original = (0., 0., 1., 0.)
    limits = ((-.25, .25), (-.25, .25), (.80, 1.25), (-12., 12.))
    axes = (np.linspace(-.25, .25, 11), np.linspace(-.25, .25, 11),
            np.linspace(.80, 1.25, 10), np.linspace(-12., 12., 9))
    coarse = sorted((score(candidate), candidate) for candidate in product(*axes))
    best = min((score(original), original), coarse[0])
    for _, seed in coarse[:5]:
        local_bounds = [(max(low, value - step), min(high, value + step))
                        for value, step, (low, high) in zip(seed, (.065, .065, .075, 4.), limits)]
        result = minimize(score, seed, method="Powell", bounds=local_bounds,
                          options={"xtol": 1e-5, "ftol": 1e-6, "maxiter": 55})
        if result.fun < best[0]:
            best = (result.fun, result.x)

    tolerance = max(35., .008 * span)
    matched = errors(best[1])
    inliers = matched <= tolerance
    matched_corners = _local_to_geo(apply(corners - center, best[1]), frame)
    for point in matched_corners:
        check_lonlat(*point)
    return {
        "initial_overlap_score": float(np.mean(errors(original) <= tolerance)),
        "overlap_score": float(np.mean(inliers)),
        "mean_error_m": float(matched[inliers].mean()) if inliers.any() else None,
        "corners": matched_corners,
        "registration": {"transform_mode": "homography", "corners": matched_corners},
        "plan_skeleton_geo": [_local_to_geo(apply(transform.forward(np.asarray(line)) - center, best[1]), frame)
                              for line in plan_lines],
        "reference_skeleton_geo": reference_lines,
    }
