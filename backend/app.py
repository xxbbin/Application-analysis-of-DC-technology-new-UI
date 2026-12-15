"""区域交直流规划工作台的 FastAPI 同源服务。"""
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .core.multi_zone import evaluate_multi_zone, prepared_horizon_zones
from .core.schemas import (
    HYBRID, BaseModel, EvaluationResult, Fraction, Horizon, LayingMode, Nonnegative, Perspective, PlanningRequest,
    Positive, SensitivityYAxis, XY,
)
from .core.sensitivity import run_1d_load_density_sensitivity, run_2d_phase_diagram
from .core.spec_loader import default_spec
from .export.docx_report import export_docx
from .export.excel_export import export_excel
from .export.geojson_export import export_geojson
from .ingest.cad_dxf import analyze_dxf, preflight_dxf
from .ingest.geo_transform import DEFAULT_ANCHOR
from .ingest.llm_vision import VisionConfig, VisionError, classify_legend, probe
from .ingest.plan_parser import PlanOptions, Registration, analyze, plan_metadata, preflight
from .ingest.platform_adapter import demo_platform_package, platform_preview, to_planning_request, validate_geometry
from .ingest.skeleton_match import MISSING_REFERENCE, match_plan_to_reference_skeleton
from .ingest.tianditu_proxy import UpstreamError, router as tianditu_router

DEFAULT_PORT = 8530
MAX_UPLOAD_BYTES = 64 * 1024 * 1024
DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"

app = FastAPI(title="区域交直流技术应用研判与电压等级序列规划工作台")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.environ.get(
        "DC_PLANNING_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",") if origin.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.include_router(tianditu_router)


class _MapAccessFilter(logging.Filter):
    def filter(self, record):
        fields = record.args
        if isinstance(fields, tuple) and len(fields) == 5:
            path = fields[2]
            if isinstance(path, str) and path.startswith("/api/tianditu/"):
                record.args = (*fields[:2], path.partition("?")[0], *fields[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_MapAccessFilter())


def _validation_details(errors):
    detail = []
    for error in errors:
        field = tuple(error["loc"])
        message = "请求字段校验失败" if any(str(key).lower() in {"api_key", "tk", "tianditu_tk", "llm"} for key in field) else error["msg"]
        detail.append({"loc": field, "msg": message, "type": error["type"]})
    return detail


@app.exception_handler(RequestValidationError)
@app.exception_handler(ValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": _validation_details(exc.errors())}, status_code=422)


@app.exception_handler(ValueError)
async def input_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=422)


@app.exception_handler(VisionError)
async def vision_error(request, exc):
    return JSONResponse({"ok": False, "message": str(exc)}, status_code=502, headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health():
    return {"ok": True, "status": "ok", "spec_version": default_spec().metadata["version"]}


@app.get("/api/spec")
def spec():
    kb = default_spec()
    payload = kb.model_dump(mode="json")
    payload["sequence_catalog"] = [
        *payload["sequences"],
        {"sequence_id": HYBRID, "name": "中压交直流混联分供", "system_type": "HYBRID",
         "modes": ["shared_110kv", "dedicated_110kv"], "requires_parcels": True},
    ]
    payload["platform_demo"] = demo_platform_package()
    payload["plan_defaults"] = {"anchor": DEFAULT_ANCHOR, "opacity": Registration.model_fields["opacity"].default}
    return payload


@app.post("/api/ingest/platform", openapi_extra={"requestBody": {
    "content": {"application/json": {"schema": {"type": "object"}}},
}})
async def ingest_platform(http_request: Request, file: UploadFile | None = File(default=None)):
    if file is not None:
        data, _ = await _upload(file)
        payload = json.loads(data)
    else:
        payload = await http_request.json()
    return await run_in_threadpool(platform_preview, payload)


async def _upload(file: UploadFile):
    try:
        data = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "文件超过 64 MiB，请缩小图纸或拆分导出")
    if not data:
        raise ValueError("上传文件为空")
    return data, file.filename or ""


@lru_cache(maxsize=2)
def _preflight(data, filename):
    return preflight(data, filename)


class DxfOptions(BaseModel):
    anchor: XY = DEFAULT_ANCHOR
    epsg: int | None = None
    config: dict = Field(default_factory=dict)


@app.post("/api/ingest/plan/preflight")
async def plan_preflight(file: UploadFile = File(), options: str = Form("{}")):
    data, filename = await _upload(file)
    if Path(filename).suffix.lower() == ".dxf":
        config = DxfOptions.model_validate_json(options)
        return await run_in_threadpool(preflight_dxf, data, filename, anchor=config.anchor, epsg=config.epsg)
    return await run_in_threadpool(lambda: plan_metadata(_preflight(data, filename)))


@app.post("/api/ingest/plan/analyze")
async def plan_analyze(file: UploadFile = File(), options: str = Form("{}")):
    config = PlanOptions.model_validate_json(options)
    data, filename = await _upload(file)
    return await run_in_threadpool(lambda: analyze(_preflight(data, filename), config))


class SkeletonMatchOptions(BaseModel):
    initial_corners: list[XY] = Field(min_length=4, max_length=4)
    tianditu_tk: str | None = Field(None, max_length=512, repr=False)
    reference_geojson: dict | None = None


@app.post("/api/ingest/plan/skeleton-match")
async def plan_skeleton_match(file: UploadFile = File(), options: str = Form("{}")):
    headers = {"Cache-Control": "no-store"}
    try:
        data, filename = await _upload(file)
        config = SkeletonMatchOptions.model_validate_json(options)
        if config.reference_geojson is None and not (config.tianditu_tk or "").strip():
            return JSONResponse({"detail": MISSING_REFERENCE}, status_code=400, headers=headers)
        result = await run_in_threadpool(
            lambda: match_plan_to_reference_skeleton(_preflight(data, filename), config.initial_corners,
                                                      reference_geojson=config.reference_geojson,
                                                      tianditu_tk=config.tianditu_tk))
        return JSONResponse(result, headers=headers)
    except ValidationError as exc:
        return JSONResponse({"detail": _validation_details(exc.errors())}, status_code=422, headers=headers)
    except UpstreamError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status, headers=headers)
    except HTTPException as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=422, headers=headers)


@app.post("/api/ingest/plan/dxf")
async def plan_dxf(file: UploadFile = File(), options: str = Form("{}")):
    config = DxfOptions.model_validate_json(options)
    data, filename = await _upload(file)
    return await run_in_threadpool(analyze_dxf, data, filename, **config.model_dump())


@app.post("/api/ingest/llm/test")
def llm_test(config: VisionConfig):
    return JSONResponse(probe(config), headers={"Cache-Control": "no-store"})


def _analyze_with_vision(data, filename, config, vision):
    plan = _preflight(data, filename)
    try:
        overrides = classify_legend(vision, plan, config.overrides)
        status = {"ok": True, "classified": len(overrides)}
    except VisionError as exc:
        overrides = {}
        status = {"ok": False, "classified": 0, "message": str(exc)}
    result = analyze(plan, config, overrides)
    return {**result, "llm": status}


@app.post("/api/ingest/plan/analyze-llm")
async def plan_analyze_llm(file: UploadFile = File(), llm: str = Form(), options: str = Form("{}")):
    config = PlanOptions.model_validate_json(options)
    vision = VisionConfig.model_validate_json(llm)
    data, filename = await _upload(file)
    result = await run_in_threadpool(_analyze_with_vision, data, filename, config, vision)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def _planning(payload) -> PlanningRequest:
    if not isinstance(payload, dict):
        raise ValueError("规划请求须为 JSON 对象")
    if "planning_request" in payload:
        payload = payload["planning_request"]
        if not isinstance(payload, dict):
            raise ValueError("planning_request 须为 JSON 对象")
    parcels = payload.get("parcels")
    feature_rows = isinstance(parcels, list) and any(
        isinstance(row, dict) and row.get("type") == "Feature" for row in parcels
    )
    is_platform = (payload.get("type") == "FeatureCollection" or "crs" in payload or "config" in payload
                   or any(isinstance(payload.get(layer), dict) for layer in ("parcels", "grids", "zones"))
                   or feature_rows)
    if is_platform:
        return to_planning_request(payload)
    request = PlanningRequest.model_validate(payload)
    for source in (*request.parcels, *request.zones, *request.grids):
        if source.geometry:
            label = source.id if hasattr(source, "id") else source.zone_id
            validate_geometry(source.geometry.model_dump(), label)
    for zone in request.zones:
        for parcel in zone.parcels:
            if parcel.geometry:
                validate_geometry(parcel.geometry.model_dump(), parcel.id)
    return request


@lru_cache(maxsize=2)
def _evaluate(data: str):
    # Exporting the same immutable request can reuse its two-horizon result.
    return evaluate_multi_zone(PlanningRequest.model_validate_json(data))


def _evaluation(payload):
    request = _planning(payload)
    return request, _evaluate(request.model_dump_json())


@app.post("/api/evaluate")
def evaluate(payload: dict = Body()) -> EvaluationResult:
    return _evaluation(payload)[1]


class SensitivityOptions(BaseModel):
    planning_request: dict | None = None
    zone_id: str | None = None
    horizon: Horizon = "far"
    perspective: Perspective | None = None
    laying_mode: LayingMode | None = None
    area_km2: Positive | None = None
    land_cost_factor: Positive | None = None
    dc_converter_cost_scale: float | None = Field(None, ge=.2, le=2)
    dc_penetration: Fraction | None = None
    densities_mw_km2: list[Nonnegative] | None = Field(None, min_length=1, max_length=100)
    load_densities: list[Nonnegative] | None = Field(None, min_length=1, max_length=60)
    dc_penetrations: list[Fraction] | None = Field(None, min_length=1, max_length=60)
    y_axis: Literal["auto", SensitivityYAxis] = "auto"
    dc_converter_cost_scales: list[Annotated[float, Field(ge=.2, le=2)]] | None = Field(None, min_length=1, max_length=60)


@app.post("/api/sensitivity")
def sensitivity(options: SensitivityOptions = Body(default=SensitivityOptions())):
    request = _planning(options.planning_request) if options.planning_request is not None else None
    zone = None
    if options.zone_id is not None:
        zones = prepared_horizon_zones(request, options.horizon) if request else ()
        zone = next((zone for zone in zones if zone.zone_id == options.zone_id), None)
        if zone is None:
            raise ValueError("灵敏度基准片区不存在")
    explicit = options.model_dump(exclude_none=True, include={"area_km2", "laying_mode", "land_cost_factor",
                                                               "dc_converter_cost_scale", "perspective"})
    if zone:
        explicit = {"area_km2": zone.area_km2, "laying_mode": zone.laying_mode or "cable",
                    "land_cost_factor": zone.land_cost_factor or 1, **explicit}
        request = request.model_copy(update={"gamma_pv": request.gamma_pv if zone.gamma_pv is None else zone.gamma_pv})
    if request:
        explicit.setdefault("perspective", request.perspective)
    penetration = options.dc_penetration
    if penetration is None:
        penetration = zone.dc_penetration if zone else .5
    return {
        "curve_1d": run_1d_load_density_sensitivity(densities_mw_km2=options.densities_mw_km2,
                                                   dc_penetration=penetration, request=request, **explicit),
        "phase_2d": run_2d_phase_diagram(load_densities=options.load_densities, dc_penetrations=options.dc_penetrations,
                                         y_axis=options.y_axis, dc_converter_cost_scales=options.dc_converter_cost_scales,
                                         dc_penetration=penetration, request=request, **explicit),
    }


def _download(data, media_type, filename, fallback):
    header = f"attachment; filename={fallback}; filename*=UTF-8''{quote(filename, safe='')}"
    return Response(data, media_type=media_type, headers={"Content-Disposition": header})


@app.post("/api/export/geojson")
def geojson(payload: dict = Body()):
    request, result = _evaluation(payload)
    return _download(json.dumps(export_geojson(result, request), ensure_ascii=False, allow_nan=False),
                     "application/geo+json", "双水平年交直流研判.geojson", "planning.geojson")


@app.post("/api/export/excel")
def excel(payload: dict = Body()):
    request, result = _evaluation(payload)
    return _download(export_excel(result, request), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     "区域交直流研判台账.xlsx", "planning.xlsx")


@app.post("/api/export/docx")
def docx(payload: dict = Body()):
    request, result = _evaluation(payload)
    return _download(export_docx(result, request), "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                     "区域交直流技术应用研判与电压等级序列选型计算书.docx", "planning.docx")


if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=DEFAULT_PORT)
