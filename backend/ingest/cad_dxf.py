"""Import closed DXF polygons, using contained text to resolve generic layers."""
import base64
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from math import radians, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
from ezdxf import path, units
from ezdxf.lldxf.const import DXFError
import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.ops import transform as map_coords
from shapely.strtree import STRtree

from backend.core.spec_loader import default_spec
from .geo_transform import A, DEFAULT_ANCHOR, E2, LocalFrame, check_lonlat, polygon_parts, repaired
from .legend_codes import label_code
from .zone_cluster import Parcel, plan_package


def read_cad(data: bytes, suffix: str):
    if suffix.lower() == ".dwg":
        raise ValueError("请在 CAD 中将 DWG 另存为 DXF，或导出为 PDF 后通过控规图入口上传")
    if suffix.lower() != ".dxf":
        raise ValueError("CAD 图纸请使用 DXF")
    try:
        with TemporaryDirectory(prefix="plan-cad-") as workspace:
            drawing = Path(workspace) / "plan.dxf"
            drawing.write_bytes(data)
            return ezdxf.readfile(drawing)
    except (DXFError, UnicodeError, OSError, ValueError):
        raise ValueError("无法读取 DXF 图纸，请核对文件格式或重新导出") from None


def hatch_geometry(entity, tolerance):
    # Ring containment, including nested islands. HATCH path order is not reliable.
    rings = []
    for boundary in path.from_hatch(entity):
        vertices = [(v.x, v.y) for v in boundary.flattening(tolerance)]
        if len(vertices) >= 3:
            rings.extend(polygon_parts(repaired(Polygon(vertices))))
    rings.sort(key=lambda ring: -ring.area)
    holes = [[] for _ in rings]
    depths = [0] * len(rings)
    for i, ring in enumerate(rings):
        parent = next((j for j in range(i-1, -1, -1) if rings[j].covers(ring)), None)
        if parent is not None:
            depths[i] = depths[parent]+1
            if depths[i] % 2:
                holes[parent].append(ring.exterior)
    return repaired(MultiPolygon([Polygon(ring.exterior, holes[i]) for i, ring in enumerate(rings)
                                  if depths[i] % 2 == 0]))


def inverse_gauss(easting, northing, central_lon: float, false_easting: float = 500000):
    # Invert CGCS2000 Gauss–Krüger (k0 = 1), with no external CRS runtime.
    x = easting - false_easting
    mu = northing / (A*(1-E2/4-3*E2**2/64-5*E2**3/256))
    e1 = (1-sqrt(1-E2))/(1+sqrt(1-E2))
    f = (mu + (3*e1/2-27*e1**3/32)*np.sin(2*mu) +
         (21*e1**2/16-55*e1**4/32)*np.sin(4*mu) + 151*e1**3/96*np.sin(6*mu) +
         1097*e1**4/512*np.sin(8*mu))
    ep2 = E2/(1-E2)
    c = ep2*np.cos(f)**2
    t = np.tan(f)**2
    q = 1-E2*np.sin(f)**2
    n = A/np.sqrt(q)
    r = A*(1-E2)/q**1.5
    d = x/n
    lat = f - n*np.tan(f)/r*(d**2/2 - (5+3*t+10*c-4*c**2-9*ep2)*d**4/24 +
                             (61+90*t+298*c+45*t**2-252*ep2-3*c**2)*d**6/720)
    lon = radians(central_lon) + (d-(1+2*t+c)*d**3/6 +
                                 (5-2*c+28*t-3*c**2+8*ep2+24*t**2)*d**5/120)/np.cos(f)
    return np.degrees(lon), np.degrees(lat)


@dataclass
class CadResult:
    parcels: list[Parcel]
    frame: LocalFrame
    coordinate_system: str
    warnings: list[str]


def to_frame(geometries, anchor, epsg, unit):
    minx = min(g.bounds[0] for g in geometries)
    miny = min(g.bounds[1] for g in geometries)
    maxx = max(g.bounds[2] for g in geometries)
    maxy = max(g.bounds[3] for g in geometries)
    x, y = (minx+maxx)/2, (miny+maxy)/2
    # Compact angular drawings inside China with sub-degree extents can be
    # detected without misclassifying typical small local DXF coordinates.
    angular = 70 <= minx <= maxx <= 140 and 10 <= miny <= maxy <= 58 and max(maxx-minx, maxy-miny) < 1
    if epsg in {4326, 4490} or epsg is None and angular:
        for lon, lat in [(minx, miny), (maxx, maxy)]:
            check_lonlat(lon, lat)
        frame = LocalFrame(x, y)
        return frame, frame.from_geo, "cgcs2000_lonlat", []
    central_lon = None
    false_easting = 500000
    if epsg is not None:
        if 4491 <= epsg <= 4501:
            zone = epsg-4478
            central_lon, false_easting = zone*6-3, zone*1e6+500000
        elif 4502 <= epsg <= 4512:
            central_lon = 75+(epsg-4502)*6
        elif 4513 <= epsg <= 4533:
            zone = epsg-4488
            central_lon, false_easting = zone*3, zone*1e6+500000
        elif 4534 <= epsg <= 4554:
            central_lon = 75+(epsg-4534)*3
        else:
            raise ValueError(f"DXF 的 EPSG:{epsg} 暂不支持，请先转换成 CGCS2000")
    elif 1e6 < y < 7e6 and 13 <= int(x//1e6) <= 45 and 150000 < x%1e6 < 850000:
        zone = int(x//1e6)
        central_lon = zone*6-3 if zone <= 23 else zone*3
        false_easting = zone*1e6+500000
    if central_lon is not None:
        project = lambda geom: map_coords(lambda a, b: inverse_gauss(np.asarray(a), np.asarray(b),
                                                                     central_lon, false_easting), geom)
        lon, lat = inverse_gauss(x, y, central_lon, false_easting)
        frame = LocalFrame(float(lon), float(lat))
        warnings = [] if epsg else [f"按坐标带号推断 CGCS2000 高斯投影，中央经线 {central_lon}°，请核对落位。"]
        return frame, lambda geom: frame.from_geo(project(geom)), "cgcs2000_gauss_kruger", warnings
    frame = LocalFrame(*anchor)
    from shapely import affinity
    return frame, lambda geom: affinity.affine_transform(geom, [unit, 0, 0, unit, -x*unit, -y*unit]), \
        "local_metric", ["DXF 缺少可确定的投影信息，已按图纸单位平移至锚点，绝对位置需核对。"]


def parse_cad(data: bytes, suffix: str, anchor=DEFAULT_ANCHOR, *, input_epsg=None) -> CadResult:
    doc = read_cad(data, suffix)
    model = doc.modelspace()
    try:
        unit = units.conversion_factor(doc.units, units.M) if doc.units else 1
    except (TypeError, ValueError, ZeroDivisionError):
        unit = 1
    geodata = model.get_geodata()
    matrix, epsg = (None, input_epsg)
    if geodata is not None:
        try:
            matrix, epsg = geodata.get_crs_transformation()
        except (DXFError, ValueError, NotImplementedError, TypeError) as error:
            raise ValueError("DXF 的 GEODATA 无法转换，请导出为 CGCS2000 经纬度或标准平面图纸") from error
    labels = []
    for entity in (e for e in model if e.dxftype() in {"TEXT", "MTEXT"}):
        value = entity.plain_text()
        code = label_code(value, True)
        if code:
            insert = entity.dxf.insert
            if entity.dxftype() == "TEXT":
                _, first, _ = entity.get_placement()
                insert = entity.ocs().to_wcs(first)
            labels.append((Point(insert.x, insert.y), code))
    points = STRtree([p for p, _ in labels])
    records = []
    discarded = 0
    for entity in (e for e in model if e.dxftype() in {"LWPOLYLINE", "POLYLINE", "HATCH"}):
        kind = entity.dxftype()
        try:
            if kind == "HATCH":
                geom = hatch_geometry(entity, .2/unit)
            elif entity.is_closed and (kind == "LWPOLYLINE" or entity.is_2d_polyline or entity.is_3d_polyline):
                curve = path.make_path(entity)
                # Sub-degree geometry needs degree-scale arc flattening.
                value = curve.start
                tolerance = min(.2/unit, .000002) if 70 <= value.x <= 140 and 10 <= value.y <= 58 else .2/unit
                verts = [(v.x, v.y) for v in curve.flattening(tolerance)]
                if len(verts) < 3:
                    continue
                geom = repaired(Polygon(verts))
            else:
                continue
        except (DXFError, ValueError, TypeError, IndexError, NotImplementedError):
            discarded += 1
            continue
        layer = entity.dxf.layer
        code = label_code(layer, True)
        if geom.is_empty:
            continue
        if not code:
            contained = points.query(geom, predicate="covers")
            if len(contained):
                center = geom.representative_point()
                code = labels[min(contained, key=lambda i: center.distance(labels[i][0]))][1]
        if not code:
            discarded += 1
            continue
        if matrix is not None:
            def registered(x, y):
                output = list(matrix.transform_vertices(zip(x, y)))
                return [p.x for p in output], [p.y for p in output]
            geom = map_coords(registered, geom)
        records.append((entity.dxf.handle, code, geom, layer))
    if not records:
        raise ValueError("DXF 未找到可定类的闭合地块，请核对轮廓及图层或内部标注")
    frame, project, crs, warnings = to_frame([geom for _, _, geom, _ in records], anchor, epsg, unit)
    if discarded:
        warnings.append(f"跳过 {discarded} 个无有效用地编码或轮廓的闭合对象。")
    parcels = []
    seen = {}
    for key, code, shape, layer in records:
        geom = repaired(project(shape))
        if geom.is_empty:
            continue
        # CAD frequently repeats a boundary as both a hatch and a polyline.
        group = (code, *(round(value, 3) for value in geom.bounds), round(geom.area, 3))
        if any(geom.equals(old) for old in seen.get(group, [])):
            continue
        seen.setdefault(group, []).append(geom)
        props = {"cad_layer": layer}
        if code == "ROAD":
            props["land_name"] = layer
        parcels.append(Parcel(f"dxf-{key}", code, geom, props))
    return CadResult(parcels, frame, crs, warnings)


def _preview(cad):
    west, south = (min(p.geometry.bounds[i] for p in cad.parcels) for i in (0, 1))
    east, north = (max(p.geometry.bounds[i] for p in cad.parcels) for i in (2, 3))
    span = max(east - west, north - south)
    scale = span / 960
    pad = 16
    width = round((east - west) / scale) + 2 * pad
    height = round((north - south) / scale) + 2 * pad
    image = Image.new("RGB", (width, height), "#f4f7f9")
    draw = ImageDraw.Draw(image)
    kb = default_spec()
    inks = {"active": "#a5d6cc", "zero": "#d3e5f3", "excluded": "#dbe0e4", "pending": "#f8e5af"}

    def pixels(ring):
        return [((x - west) / scale + pad, (north - y) / scale + pad) for x, y in ring.coords]

    for parcel in cad.parcels:
        for polygon in polygon_parts(parcel.geometry):
            draw.polygon(pixels(polygon.exterior), fill=inks[kb.landuses[parcel.code].status], outline="#285464")
            for hole in polygon.interiors:
                draw.line(pixels(hole), fill="#285464", width=1)
    stream = BytesIO()
    image.save(stream, format="PNG")
    counts = Counter(p.code for p in cad.parcels)
    corners = [
        list(cad.frame.to_geo(Point(west + (x - pad) * scale, north - (y - pad) * scale)).coords[0])
        for x, y in ((0, 0), (width, 0), (width, height), (0, height))
    ]
    return {
        "width_px": width, "height_px": height, "preview_base64": base64.b64encode(stream.getvalue()).decode("ascii"),
        "scale": {"m_per_pixel": scale, "source": "cad_coordinates", "needs_scale_confirm": False},
        "legend": [{"land_code": code, "land_name": kb.landuses[code].name, "parcel_count": count}
                   for code, count in sorted(counts.items())],
        "legend_stats": {"total": len(counts), "classified": len(counts)},
        "registration": {"corners": corners, "position_source": "cad_coordinates"},
    }


def preflight_dxf(data, filename, *, anchor=DEFAULT_ANCHOR, epsg=None):
    cad = parse_cad(data, Path(filename).suffix, anchor, input_epsg=epsg)
    return {**_preview(cad), "coordinate_system": cad.coordinate_system, "warnings": cad.warnings}


def analyze_dxf(data, filename, *, anchor=DEFAULT_ANCHOR, epsg=None, config=None):
    cad = parse_cad(data, Path(filename).suffix, anchor, input_epsg=epsg)
    result = plan_package(cad.parcels, cad.frame, config or {}, minimum_area=0, minimum_load=0)
    result.update(_preview(cad))
    result["coordinate_system"] = cad.coordinate_system
    result["warnings"] = [*cad.warnings, *result["warnings"]]
    return result
