"""同事平台的 GeoJSON/JSON 规范化、负荷校核与网格预览。"""
from collections import Counter, defaultdict
from collections.abc import Mapping
from math import fsum
import re

from pydantic import TypeAdapter
from shapely import orient_polygons
from shapely.geometry import box, mapping, shape

from backend.core.projection import LocalProjection
from backend.core.schemas import AreaGeometry, GridInput, ParcelInput, PlanningRequest
from backend.core.spec_loader import default_spec, normalize_code
from backend.core.whitebox_load import prepare_zones

_AREA = TypeAdapter(AreaGeometry)


def feature_collection(features):
    return {"type": "FeatureCollection", "features": list(features)}


def _check_crs(source):
    if isinstance(source, dict):
        properties = source.get("properties", {})
        source = properties.get("name", properties.get("code")) if isinstance(properties, dict) else None
        if source is None:
            raise ValueError("CRS 对象缺少可识别的 name 或 code")
    if source is None:
        return
    token = str(source).strip().upper()
    match = re.fullmatch(r"(?:(?:URN:OGC:DEF:CRS:)?EPSG(?::[^:]*:|:))?(4490|4326)", token)
    if not match and token not in {"CRS84", "OGC:CRS84", "URN:OGC:DEF:CRS:OGC:1.3:CRS84"}:
        raise ValueError("坐标系须为 EPSG:4490 或 EPSG:4326 经纬度（经度在前）")


def validate_geometry(value, label):
    geometry = _AREA.validate_python(value)
    polygons = [geometry.coordinates] if geometry.type == "Polygon" else geometry.coordinates
    if not polygons or any(not polygon for polygon in polygons):
        raise ValueError(f"{label}须有非空多边形")
    for polygon in polygons:
        for ring in polygon:
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError(f"{label}的多边形环须闭合且至少包含四个坐标")
            if any(not (-180 <= lon <= 180 and -90 <= lat <= 90) for lon, lat in ring):
                raise ValueError(f"{label}的坐标须为有效经纬度")
    polygon = shape(geometry.model_dump())
    if not polygon.is_valid or polygon.area <= 0:
        raise ValueError(f"{label}的多边形自交、孔洞无效或面积为零")
    return _AREA.validate_python(mapping(orient_polygons(polygon)))


def _entries(layer, name):
    if layer is None:
        return []
    if isinstance(layer, dict) and layer.get("type") == "FeatureCollection":
        _check_crs(layer.get("crs"))
        layer = layer.get("features")
    if not isinstance(layer, list):
        raise ValueError(f"{name}须为数组或 GeoJSON FeatureCollection")
    entries = []
    for row in layer:
        if not isinstance(row, dict):
            raise ValueError(f"{name}包含非对象记录")
        if row.get("type") == "Feature":
            props = row.get("properties") or {}
            if not isinstance(props, dict):
                raise ValueError(f"{name}的 properties 须为对象")
            if row.get("id") is not None and props.get("id") is not None and str(row["id"]) != str(props["id"]):
                raise ValueError(f"{name}的 Feature id 与属性 id 不一致")
            row = {"id": row.get("id"), **props, "geometry": row.get("geometry")}
        entries.append(row)
    return entries


def _identifier(value, label):
    if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip():
        raise ValueError(f"{label}须有非空 ID")
    return str(value).strip()


def _parts(value, kb):
    if isinstance(value, dict):
        value = [{"code": code, "share": share} for code, share in value.items()]
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError("mix_components 须为分项数组或用地编码与份额的映射")
    result = []
    for item in value:
        raw_code = item.get("code", item.get("land_code"))
        if not isinstance(raw_code, str):
            raise ValueError("混合用地分项须提供编码")
        code = normalize_code(raw_code, kb=kb)
        if code not in kb.landuses:
            raise ValueError(f"混合用地分项编码未知：{raw_code}")
        result.append({"code": code, "share": item.get("share")})
    return result


def _parcel(row, kb):
    key = _identifier(row.get("id"), "地块")
    name = row.get("land_name") or ""
    raw_code = _identifier(row.get("land_code"), f"地块 {key} 的用地编码")
    if not isinstance(name, str):
        raise ValueError(f"地块 {key} 的 land_name 须为字符串")
    code = normalize_code(raw_code, name, kb)
    fields = {k: row[k] for k in ParcelInput.model_fields if k in row}
    fields.update(id=key, land_code=code, land_name=name or (kb.landuses[code].name if code in kb.landuses else ""),
                  geometry=validate_geometry(row.get("geometry"), f"地块 {key}"))
    if row.get("zone_id") is not None:
        fields["zone_id"] = _identifier(row["zone_id"], f"地块 {key} 的网格")
    if row.get("mix_components") is not None:
        fields["mix_components"] = _parts(row["mix_components"], kb)
    else:
        fields.pop("mix_components", None)
    return ParcelInput.model_validate(fields)


def _grid(row):
    key = _identifier(row.get("zone_id", row.get("id")), "网格")
    fields = {k: row[k] for k in GridInput.model_fields if k in row}
    fields.update(zone_id=key, zone_name=row.get("zone_name") or row.get("name") or key)
    if row.get("geometry") is not None:
        fields["geometry"] = validate_geometry(row["geometry"], f"网格 {key}")
    elif row.get("area_km2") is None and row.get("area_m2") is not None:
        try:
            fields["area_km2"] = float(row["area_m2"]) / 1e6
        except (TypeError, ValueError):
            raise ValueError(f"网格 {key} 的 area_m2 须为数值") from None
    return GridInput.model_validate(fields)


def to_planning_request(package: Mapping) -> PlanningRequest:
    if not isinstance(package, Mapping):
        raise ValueError("导入包须为 JSON 对象")
    _check_crs(package.get("crs", package.get("epsg")))
    if package.get("type") == "FeatureCollection":
        features = _entries(package, "要素")
        zone_features = [row for row in features if row.get("feature_kind") in {"zone", "grid"}]
        parcel_features = [row for row in features if row.get("feature_kind") in {None, "parcel"}]
    else:
        if package.get("grids") is not None and package.get("zones") is not None:
            raise ValueError("网格图层请使用 grids 或 zones 其中一个字段")
        grids = package.get("grids")
        zone_features = _entries(package.get("zones") if grids is None else grids, "网格")
        parcel_features = _entries(package.get("parcels"), "地块")
    if not parcel_features:
        raise ValueError("导入包至少须包含一个地块")
    kb = default_spec()
    config = package.get("config", {})
    if not isinstance(config, dict) or {"parcels", "grids", "zones"} & config.keys():
        raise ValueError("config 须为计算参数对象，地块与网格须放在包的顶层")
    return PlanningRequest(**config, parcels=[_parcel(row, kb) for row in parcel_features],
                           grids=[_grid(row) for row in zone_features])


def _as_feature(row, key):
    props = row.model_dump(mode="json", exclude_none=True, exclude={"geometry"})
    return {"type": "Feature", "id": key, "properties": props,
            "geometry": row.geometry.model_dump(mode="json") if row.geometry else None}


def platform_preview(package):
    request = to_planning_request(package)
    zones, _, uncovered = prepare_zones(request, "near")
    coverage = defaultdict(float)
    sources = defaultdict(set)
    unknown = set()
    for parcel in [*(p for zone in zones for p in zone.parcels), *uncovered]:
        sources[parcel.id].add(parcel.load_source)
        if parcel.status == "unknown":
            unknown.add(parcel.id)
    for parcel in uncovered:
        coverage[parcel.id] += parcel.allocation_fraction
    warnings = []
    if coverage:
        warnings.append(f"{len(coverage)} 个地块全部或部分未归属网格，未覆盖部分单列。")
    if unknown:
        warnings.append(f"{len(unknown)} 个地块的用地编码待核对。")
    source_counts = Counter(next(iter(values)) if len(values) == 1 else "mixed" for values in sources.values())
    uncovered_area = fsum(p.area_m2 for p in uncovered)
    assigned_area = fsum(p.area_m2 for zone in zones for p in zone.parcels)
    mapped_area = assigned_area + uncovered_area
    return {
        "crs": "EPSG:4490",
        "parcels": feature_collection(_as_feature(p, p.id) for p in request.parcels),
        "grids": feature_collection(_as_feature(grid, grid.zone_id) for grid in request.grids),
        "planning_request": request.model_dump(mode="json", exclude_none=True),
        "stats": {
            "parcel_count": len(request.parcels), "grid_count": len(zones),
            "coverage_ratio": max(0, 1 - fsum(coverage.values()) / len(request.parcels)),
            "coverage_basis": "地块分摊比例均值",
            "area_coverage_ratio": assigned_area / mapped_area if mapped_area else None,
            "unassigned_parcel_ids": sorted(coverage),
            "unassigned_area_m2": uncovered_area,
            "load_source_counts": dict(source_counts),
            "warnings": warnings,
        },
        "warnings": warnings,
    }


def demo_platform_package():
    """演示负荷与工程布置为模拟输入，坐标锚定横琴。"""
    projection = LocalProjection((113.477, 22.099))
    parcels, grids = [], []
    for key, name, offset, dispersed in (
        ("compact", "横琴西侧 · 极核集聚", 0, False),
        ("dispersed", "横琴东侧 · 负荷弥散", 5500, True),
    ):
        def geometry(x, y, width, height):
            return projection.unproject(box(offset + x, y, offset + x + width, y + height)).model_dump(mode="json")

        grids.append({"type": "Feature", "id": key, "properties": {"zone_name": name, "laying_mode": "cable"},
                      "geometry": geometry(-20, -20, 5500, 5500)})
        # 两片区使用相同的模拟负荷，由地块净距区分集聚分供与点状直供。
        for index, (code, total) in enumerate((("B42", 5500), ("U15", 5500), ("M0", 8000),
                                               ("H14", 24750), ("R2", 5500))):
            if index < 3:
                x, y = (index * 1760, 275) if dispersed else ((0, 150, 375)[index], 40)
                width, height = 150, 150
            else:
                x, y, width, height = 200 + (index - 3) * 200, 3850, 170, 200
            props = {"land_code": code, "zone_id": key}
            if index == 2:
                props.update(area_m2=width * height, load_density_mw_km2=total * 1000 / (width * height))
            else:
                props["total_load_kw"] = total
            parcels.append({"type": "Feature", "id": f"{key}-{code}", "properties": props,
                            "geometry": geometry(x, y, width, height)})
    return {"crs": "EPSG:4490", "parcels": feature_collection(parcels), "grids": feature_collection(grids),
            "config": {"project_name": "横琴交直流极核集聚与弥散对比演示"}}
