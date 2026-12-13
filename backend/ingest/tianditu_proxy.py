"""Standalone-only Tianditu gateway. Upstream hosts and WMTS layers are fixed."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, quote_plus, urlencode
from urllib.request import ProxyHandler, Request, build_opener

from fastapi import APIRouter, Path, Query, Response
from fastapi.responses import JSONResponse
from shapely import wkt
from shapely.errors import GEOSException


router = APIRouter(prefix="/api/tianditu")
LAYERS = {"vec", "cva", "img", "cia", "ter", "cta"}
TIMEOUT = 8
KEY_HINT = "请核对 Key 是否有效、是否为服务端类型，以及出口 IP 白名单和服务权限。"


class UpstreamError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _detail(body):
    if not isinstance(body, dict):
        return ""
    status = body.get("status")
    for obj in (body, status):
        if isinstance(obj, dict):
            for field in ("message", "msg", "error", "cndesc", "description", "returnMsg"):
                if isinstance(obj.get(field), str):
                    return obj[field]
    return ""


def _failure(status, raw, key, reason=None):
    try:
        body = json.loads(raw)
        detail = _detail(body)
        if reason and isinstance(body, dict):
            code = str(body.get("code", body.get("status", "")))
            if code in ("401", "403", "418", "429"):
                status = int(code)
                reason += f"（错误码 {code}）"
    except ValueError:
        detail = ""
    message = reason or f"天地图返回 HTTP {status}"
    if detail:
        message += "，" + _redact(detail, key)[:160]
    return UpstreamError(status, f"{message}。{KEY_HINT}")


def _request(url, params, key):
    if not key.strip():
        raise UpstreamError(400, "请输入天地图 Key。")
    request = Request(url + "?" + urlencode({**params, "tk": key.strip()}),
                      headers={"User-Agent": "TiandituServerProxy/1.0"})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=TIMEOUT) as response:
            data = response.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise UpstreamError(502, "天地图响应超过大小限制。")
            if response.status != 200:
                raise _failure(response.status, data, key)
            return data, response.headers
    except HTTPError as exc:
        with exc:
            status = exc.code if exc.code in {400, 401, 403, 404, 418, 429} else 502
            raise _failure(status, exc.read(4096), key) from None
    except (URLError, OSError, HTTPException) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError):
            raise UpstreamError(504, "天地图请求超时，请检查网络后重试。") from None
        error_type = type(reason if isinstance(reason, BaseException) else exc).__name__
        raise UpstreamError(502, f"无法连接天地图（{error_type}），请检查网络、代理和证书。") from None


def _redact(value, key):
    for token in {key.strip(), quote(key.strip(), safe=""), quote_plus(key.strip(), safe="")} - {""}:
        value = re.sub(re.escape(token), "***", value, flags=re.I)
    return value


def _tile(layer, z, x, y, key):
    host = (x + y) % 8
    data, headers = _request(f"https://t{host}.tianditu.gov.cn/{layer}_w/wmts", {
        "SERVICE": "WMTS", "REQUEST": "GetTile", "VERSION": "1.0.0", "LAYER": layer,
        "STYLE": "default", "TILEMATRIXSET": "w", "FORMAT": "tiles",
        "TILEMATRIX": z, "TILEROW": y, "TILECOL": x,
    }, key)
    content_type = headers.get("Content-Type", "")
    if not data or not content_type.lower().startswith("image/"):
        raise _failure(502, data, key, "天地图 HTTP 200 返回非图片或空瓦片")
    return Response(data, media_type=content_type, headers={"Cache-Control": "private, max-age=3600"})


def _tile_response(layer, z, x, y, tk):
    if layer not in LAYERS:
        return JSONResponse({"message": "不支持的天地图图层"}, status_code=400)
    if max(x, y) >= 2**z:
        return JSONResponse({"message": "瓦片行列超出缩放级别范围"}, status_code=400)
    try:
        return _tile(layer, z, x, y, tk)
    except UpstreamError as exc:
        return JSONResponse({"message": str(exc)}, status_code=exc.status, headers={"Cache-Control": "no-store"})


@router.get("/tile")
def tile(layer: str, z: int = Query(ge=0, le=22), x: int = Query(ge=0), y: int = Query(ge=0),
         tk: str = Query(min_length=1, max_length=512)):
    return _tile_response(layer, z, x, y, tk)


@router.get("/tile/{layer}/{z}/{x}/{y}")
def tile_path(layer: str, z: int = Path(ge=0, le=22), x: int = Path(ge=0), y: int = Path(ge=0),
              tk: str = Query(min_length=1, max_length=512)):
    return _tile_response(layer, z, x, y, tk)


def _point(value):
    if isinstance(value, dict):
        for field in ("lnt", "lng", "lon"):
            if field in value and (point := _point([value[field], value.get("lat")])):
                return point
        return None
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value.strip())
    if not isinstance(value, list) or len(value) != 2 or any(isinstance(v, bool) for v in value):
        return None
    try:
        lon, lat = map(float, value)
    except (TypeError, ValueError, OverflowError):
        return None
    if -180 <= lon <= 180 and -90 <= lat <= 90:
        return [lon, lat]


def _wkt_boundary(value):
    try:
        shape = wkt.loads(value)
    except GEOSException:
        return None
    if shape.is_empty or not shape.is_valid or shape.has_z or shape.has_m:
        return None
    west, south, east, north = shape.bounds
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        return None

    def rings(polygon):
        return [[list(point) for point in ring.coords] for ring in (polygon.exterior, *polygon.interiors)]

    if shape.geom_type == "Polygon":
        return {"type": "Polygon", "coordinates": rings(shape)}
    if shape.geom_type == "MultiPolygon":
        return {"type": "MultiPolygon", "coordinates": [rings(p) for p in shape.geoms]}


def _boundary(value):
    if isinstance(value, str) and re.match(r"^\s*(?:MULTI)?POLYGON\b", value, re.I):
        return _wkt_boundary(value)
    rings = []
    for part in value if isinstance(value, list) else [value]:
        line = part.get("region") if isinstance(part, dict) else part
        if not isinstance(line, str):
            continue
        for segment in line.split("|"):
            # region uses "lon lat,lon lat", older responses use "lon,lat;lon,lat".
            segment = segment.strip(" \t\r\n;,")
            pairs = segment.split(";" if ";" in segment else ",")
            points = [_point(pair) for pair in pairs]
            if None in points or len({tuple(p) for p in points}) < 3:
                continue
            if points[0] != points[-1]:
                points.append(points[0])
            rings.append(points)
    if len(rings) == 1:
        return {"type": "Polygon", "coordinates": rings}
    if rings:
        return {"type": "MultiPolygon", "coordinates": [[ring] for ring in rings]}


def parse_administrative(body, query=""):
    data = body.get("data", body)
    if isinstance(data, dict):
        data = data.get("district", data)
    items = []
    for row in data if isinstance(data, list) else [data]:
        if not isinstance(row, dict):
            continue
        item = {"name": row.get("name") or query, "kind": "district"}
        center = _point(row.get("center")) or _point(row)
        if center:
            item["coordinate"] = center
        for field in ("points", "boundary", "polygon", "bound"):
            shape = _boundary(row.get(field))
            if shape:
                item["boundary"] = shape
                break
        if center or "boundary" in item:
            items.append(item)
    return items


def _lookup(query, key, extent=None):
    administrative = extent is None
    if administrative:
        path = "v2/administrative"
        params = {"keyword": query, "childLevel": "0", "extensions": "true"}
    else:
        path = "v2/search"
        post = {"keyWord": query, "level": 13, "mapBound": extent, "queryType": 1, "start": 0, "count": 8}
        params = {"type": "query", "postStr": json.dumps(post, ensure_ascii=False, separators=(",", ":"))}
    data, _ = _request("https://api.tianditu.gov.cn/" + path, params, key)
    try:
        body = json.loads(data)
    except ValueError:
        raise UpstreamError(502, f"天地图检索返回非 JSON 数据。{KEY_HINT}") from None
    if not isinstance(body, dict):
        raise UpstreamError(502, "天地图检索响应格式异常。")
    status = body.get("status")
    code = status.get("infocode") if isinstance(status, dict) else status
    code = str(code if code is not None else body.get("code", body.get("returncode", "")))
    detail = _redact(_detail(body), key)[:160]
    if (code.lower() not in ("", "0", "1", "100", "200", "1000", "ok", "success")
            or body.get("error") or body.get("success") is False
            or re.search(r"失败|错误|无效|非法|拒绝|受限|白名单|权限|过期|不匹配|超限|invalid|denied|forbidden|超过|expired", detail, re.I)):
        raise UpstreamError(int(code) if code in ("401", "403", "418", "429") else 502,
                            f"天地图检索失败 {_redact(code, key)[:40]} {detail}。{KEY_HINT}")
    fields = ("data", "district", "pois", "count", "resultType", "status", "returncode")
    if administrative:
        fields += ("center", "lat", "points", "boundary", "polygon", "bound")
    if not any(field in body for field in fields):
        raise UpstreamError(502, f"天地图检索响应异常，{detail or '未返回检索数据'}。{KEY_HINT}")
    if administrative:
        return parse_administrative(body, query)
    pois = body.get("pois")
    return [{"name": row.get("name") or query, "coordinate": point, "kind": "place"}
            for row in (pois if isinstance(pois, list) else [])
            if isinstance(row, dict) and (point := _point(row.get("lonlat")))]


@router.get("/administrative")
def administrative(tk: str = Query(min_length=1, max_length=512),
                   keyword: str | None = Query(None, min_length=1, max_length=200),
                   q: str | None = Query(None, min_length=1, max_length=200)):
    term = (keyword or q or "").strip()
    if not term:
        return JSONResponse({"ok": False, "message": "请输入行政区划名称"}, status_code=422)
    try:
        return {"ok": True, "items": _lookup(term, tk)}
    except UpstreamError as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=exc.status)


@router.get("/search")
def search(q: str = Query(min_length=1, max_length=200), tk: str = Query(min_length=1, max_length=512),
           extent: str = Query(default="113.40,22.06,113.63,22.21", max_length=256)):
    items, errors = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(_lookup, q, tk), pool.submit(_lookup, q, tk, extent)]
        for label, job in zip(("行政区", "地名"), jobs):
            try:
                items.extend(job.result())
            except UpstreamError as exc:
                errors.append(f"{label}：{exc}")
    return {"ok": len(errors) < 2, "items": items, "errors": errors}


def _probe(job, label):
    try:
        if not job.result():
            raise UpstreamError(502, f"未取得珠海市行政区数据。{KEY_HINT}")
        return {"ok": True, "status": 200, "message": label + "正常"}
    except UpstreamError as exc:
        return {"ok": False, "status": exc.status, "message": f"{label}：{exc}"}


@router.get("/check")
def check(tk: str = Query(min_length=1, max_length=512)):
    with ThreadPoolExecutor(max_workers=2) as pool:
        tile_job = pool.submit(_tile, "vec", 11, 1669, 894, tk)
        search_job = pool.submit(_lookup, "珠海市", tk)
        tile_result = _probe(tile_job, "瓦片")
        search_result = _probe(search_job, "检索")
    ok = tile_result["ok"] and search_result["ok"]
    summary = " / ".join(result["message"] for result in (tile_result, search_result))
    return {"ok": ok, "tile": tile_result, "search": search_result,
            "summary": f"连接成功（{summary}）" if ok else summary}
