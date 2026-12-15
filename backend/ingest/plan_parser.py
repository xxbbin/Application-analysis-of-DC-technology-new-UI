"""Offline raster preflight, legend classification and closed parcel extraction."""
import base64
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
from threading import Lock
from typing import Literal

import cv2
import fitz
import numpy as np
from PIL import Image, ImageOps
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from pydantic import Field
from PIL import UnidentifiedImageError

from backend.core.schemas import BaseModel, XY
from backend.core.spec_loader import default_spec
from .geo_transform import DEFAULT_ANCHOR, pixel_transform, polygon_parts, repaired
from .legend_codes import label_code, land_name, normalize_code
from .zone_cluster import Parcel, plan_package

MAX_DIM = 2400
_OCR_LOCK = Lock()
_OCR = None
cv2.setNumThreads(2)

class ColorRule(BaseModel):
    land_code: str
    rgb: tuple[int, int, int]
    tolerance: float = Field(10, gt=0, le=100)
    enclosure_id: str | None = None

    def model_post_init(self, context):
        if any(not 0 <= value <= 255 for value in self.rgb):
            raise ValueError("颜色通道须在 0–255 之间")


class ControlPoint(BaseModel):
    pixel: XY
    geo: XY


class Registration(BaseModel):
    center_lon: float = Field(DEFAULT_ANCHOR[0], ge=-180, le=180)
    center_lat: float = Field(DEFAULT_ANCHOR[1], gt=-90, lt=90)
    width_m: float | None = Field(None, gt=0)
    height_m: float | None = Field(None, gt=0)
    m_per_pixel: float | None = Field(None, gt=0)
    rotation_deg: float = 0
    corners: list[XY] | None = Field(None, min_length=4, max_length=4)
    transform_mode: Literal["affine", "homography", "tps"] | None = None
    control_points: list[ControlPoint] | None = Field(None, max_length=64)
    opacity: float = Field(.55, ge=0, le=1)


class PlanOptions(BaseModel):
    registration: Registration = Field(default_factory=Registration)
    overrides: dict[str, str] = Field(default_factory=dict)
    color_rules: list[ColorRule] = Field(default_factory=list)
    config: dict = Field(default_factory=dict)


@dataclass
class Plan:
    rgb: np.ndarray
    mask: np.ndarray
    swatches: list[dict]
    scale: dict
    boundary: dict
    texts: list[tuple]
    warnings: list[str]

    def preview(self) -> str:
        ok, encoded = cv2.imencode(".png", cv2.cvtColor(self.rgb, cv2.COLOR_RGB2BGR))
        if not ok:
            raise ValueError("无法生成图纸预览")
        return base64.b64encode(encoded).decode("ascii")


def render(data: bytes, suffix: str) -> tuple[np.ndarray, list[tuple], list[str]]:
    if suffix == ".pdf":
        with fitz.open(stream=data, filetype="pdf") as doc:
            if not doc.page_count or doc.needs_pass:
                raise ValueError("PDF 无可读页面或已加密")
            page = doc[0]
            zoom = MAX_DIM / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csRGB, alpha=False)
            text = []
            for *coords, word, _, _, _ in page.get_text("words"):
                rect = fitz.Rect(coords) * page.rotation_matrix
                text.append((word, rect.x0 * zoom, rect.y0 * zoom, rect.x1 * zoom, rect.y1 * zoom))
            warnings = ["PDF 含多页，已使用第一页。"] if doc.page_count > 1 else []
            return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3), text, warnings
    with Image.open(BytesIO(data)) as image:
        if image.width * image.height > 65_000_000:
            raise ValueError("原图超过 6500 万像素，请缩小后上传")
        image = ImageOps.exif_transpose(image).convert("RGBA")
        image.thumbnail((MAX_DIM, MAX_DIM), Image.Resampling.LANCZOS)
        white = Image.new("RGB", image.size, "white")
        white.paste(image, mask=image.getchannel("A"))
        return np.asarray(white), [], []


def ocr(rgb: np.ndarray, roi: tuple[int, int, int, int], scale: float = 2) -> list[tuple]:
    global _OCR
    x0, y0, x1, y1 = roi
    crop = rgb[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    with _OCR_LOCK:
        if _OCR is None:
            from rapidocr_onnxruntime import RapidOCR
            _OCR = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1, max_side_len=3600)
        result, _ = _OCR(cv2.cvtColor(enlarged, cv2.COLOR_RGB2BGR), use_cls=False)
    items = []
    for points, value, confidence in result or []:
        if confidence >= .55:
            x, y = np.asarray(points).min(axis=0) / scale
            u, v = np.asarray(points).max(axis=0) / scale
            items.append((value, x+x0, y+y0, u+x0, v+y0))
    return items


def rect_colors(rgb, x, y, w, h):
    patch = rgb[y+2:y+h-2, x+2:x+w-2]
    if patch.size == 0:
        return []
    colors = []
    for half in np.array_split(patch, 2, axis=1):
        flat = half.reshape(-1, 3)
        center = np.median(flat, axis=0).astype(int)
        if np.mean(np.max(np.abs(flat.astype(int) - center), axis=1) < 20) < .63:
            return []
        colors.append(tuple(int(v) for v in center))
    return colors if max(abs(a-b) for a, b in zip(*colors)) >= 18 else [colors[0]]


def legend_boxes(rgb):
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 25, 85)
    # Canny catches framed symbols. The color edge also catches light fills
    # whose luminance nearly equals that of the paper.
    for channel in cv2.split(rgb):
        edges |= cv2.Canny(channel, 28, 85)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if not (max(10, w*.006) <= bw <= w*.11 and max(6, h*.003) <= bh <= h*.045 and 1.15 <= bw/bh <= 6):
            continue
        if not (x < w*.28 or x+bw > w*.72 or y < h*.23 or y+bh > h*.76):
            continue
        if abs(cv2.contourArea(contour)) < bw*bh*.63:
            continue
        colors = rect_colors(rgb, x, y, bw, bh)
        if colors and max(colors[0]) >= 70:
            boxes.append((x, y, bw, bh, colors))
    dedup = []
    for b in sorted(boxes, key=lambda v: -v[2]*v[3]):
        if not any(abs(b[0]+b[2]/2-x-bw/2) < min(10, bw*.4) and
                   abs(b[1]+b[3]/2-y-bh/2) < min(8, bh*.4) for x, y, bw, bh, _ in dedup):
            dedup.append(b)
    bands = [
        [b for b in dedup if b[1] > h*.76], [b for b in dedup if b[0] > w*.72],
        [b for b in dedup if b[0]+b[2] < w*.28], [b for b in dedup if b[1]+b[3] < h*.23],
    ]
    best, best_score = [], 0
    for band in bands:
        for x, y, bw, bh, _ in band:
            peers = [b for b in band if .79 <= b[2]/bw <= 1.21 and .72 <= b[3]/bh <= 1.28]
            aligned = [b for b in peers if sum(abs(b[0]-p[0]) < bw*.13 or abs(b[1]-p[1]) < bh*.33
                                               for p in peers) >= 2]
            vivid = sum(any(max(c) - min(c) >= 20 for c in b[4]) for b in aligned)
            score = 2*vivid + len(aligned)
            if len(aligned) >= 3 and vivid >= 2 and score > best_score:
                best, best_score = aligned, score
    return sorted(best, key=lambda b: (b[1], b[0]))


def detect_swatches(rgb, boxes, texts):
    if not boxes:
        return [], None, []
    warnings = []
    h, w = rgb.shape[:2]
    x0 = max(0, min(b[0] for b in boxes)-12)
    y0 = max(0, min(b[1] for b in boxes)-8)
    x1 = min(w, max(b[0]+b[2]*3 for b in boxes))
    y1 = min(h, max(b[1]+b[3] for b in boxes)+8)
    try:
        recognized = ocr(rgb, (x0, y0, x1, y1))
    except (ImportError, OSError, RuntimeError, ValueError):
        recognized = []
        warnings.append("离线 OCR 不可用，已采用 PDF 文字层；请核对未定类图例。")
    swatches = []
    for x, y, bw, bh, colors in boxes:
        limit = min((b[0] for b in boxes if b[0] > x+bw and abs(b[1]-y) < bh*.5), default=x+bw*3)

        def on_row(items, left, right):
            return sorted((item for item in items if left <= (item[1]+item[3])/2 <= right and
                           abs((item[2]+item[4])/2-y-bh/2) <= bh*.47), key=lambda item: item[1])

        around = on_row(recognized, x+bw, limit)
        pdf_inside = on_row(texts, x, x+bw)
        ocr_inside = on_row(recognized, x, x+bw)
        label = " ".join(item[0] for item in around)
        code = next((c for entry in pdf_inside + ocr_inside if (c := label_code(entry[0], True))), None)
        if code == "A1" and "文化" in label:
            code = "A2"
        code = code or label_code(label, True)
        if not code and not label:
            label = " ".join(item[0] for item in on_row(texts, x+bw, limit))
            code = label_code(label, True)
        if "规划范围" in label:
            continue
        swatches.append({"id": f"swatch-{x}-{y}", "land_code": code, "label": label,
                         "land_name": land_name(code) if code else "",
                         "colors": colors, "bbox_px": [x, y, bw, bh], "matched_area_m2": 0})
    return swatches, (x0, y0, x1, y1), warnings


_SCALE = re.compile(r"^(\d+(?:\.\d+)?)\s*(公里|千米|KM|米|M)?$", re.I)


def detect_scale(rgb, texts):
    h, w = rgb.shape[:2]
    dark = (cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY) < 105).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, int(w*.003)), 1))
    segments = cv2.morphologyEx(dark, cv2.MORPH_OPEN, kernel)
    candidates = []
    count, _, stats, _ = cv2.connectedComponentsWithStats(segments)
    for x, y, bw, bh, _ in stats[1:count]:
        if (.012*w <= bw <= .24*w and bh <= max(8, h*.009) and
                (y > h*.72 or y < h*.24 or x > w*.76 or x < w*.22)):
            candidates.append((x, y, bw, bh))
    fallback = None

    def from_labels(items):
        labels = []
        for value, x, y, u, v in items:
            match = _SCALE.fullmatch(value.strip().replace(",", ""))
            if match:
                unit = (match[2] or "").upper()
                labels.append((float(match[1]) * (1000 if unit in {"KM", "千米", "公里"} else 1),
                               float(x), float(u), (y+v)/2, unit))
        answers = []
        for start, left, right, sy, _ in labels:
            if start != 0:
                continue
            for end, a, b, ey, unit in labels:
                span = b - left
                if not (10 <= end <= 50_000 and .018*w <= span <= .3*w and abs(sy-ey) < h*.023):
                    continue
                nearby = [c for c in candidates if abs(c[1]-sy) < h*.023 and abs(c[1]-ey) < h*.023
                          and c[0] >= left-span*.12 and c[0]+c[2] <= b+span*.12]
                if not nearby:
                    continue
                x0 = min(c[0] for c in nearby)
                x1 = max(c[0]+c[2] for c in nearby)
                coverage = np.zeros(w, dtype=bool)
                for x, _, bw, _ in nearby:
                    coverage[x:x+bw] = True
                if not (abs(x0-left) <= span*.17 and a-span*.14 <= x1 <= b+span*.12 and
                        coverage[x0:x1].mean() >= .72):
                    continue
                answers.append((bool(unit), end, x1-x0))
        if answers:
            _, meters, span = max(answers)
            return {"m_per_pixel": meters/span, "pixel_span": int(span), "actual_meters": meters,
                    "source": "scale_bar_labels", "needs_scale_confirm": False}
        return None

    confirmed = from_labels(texts)
    if confirmed:
        return confirmed
    if candidates:
        for x0, y0, x1, y1 in [(int(w*.65), int(h*.76), w, h), (0, int(h*.76), int(w*.45), h),
                               (int(w*.65), 0, w, int(h*.24)), (0, 0, int(w*.45), int(h*.24))]:
            local = [c for c in candidates if x0 <= c[0] < x1 and y0 <= c[1] < y1]
            if not local:
                continue
            try:
                confirmed = from_labels(ocr(rgb, (x0, y0, x1, y1)))
            except (ImportError, OSError, RuntimeError, ValueError):
                break
            if confirmed:
                return confirmed
        # A long line alone cannot establish its real-world length.
        tick_lines = [c for c in candidates if c[2] >= w*.04 and
                      (dark[max(0, c[1]-5):c[1]+c[3]+6, c[0]:c[0]+c[2]].sum(axis=0) > c[3]+2).sum() >= 2]
        if tick_lines:
            fallback = int(max(c[2] for c in tick_lines))
    return {"m_per_pixel": None, "pixel_span": fallback, "actual_meters": None,
            "source": "scale_bar_unverified" if fallback else "uncalibrated", "needs_scale_confirm": True}


def planning_boundary(rgb, legend_roi):
    h, w = rgb.shape[:2]
    hue, sat, val = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV))
    red = ((hue < 8) | (hue > 172)) & (sat >= 150) & (val >= 100)
    magenta = (hue >= 143) & (hue <= 162) & (sat >= 155) & (val >= 110)
    mask = np.full((h, w), 255, np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(w*.025) | 1,)*2)
    mode = "unbounded"
    for name, ink in (("magenta", magenta), ("red", red)):
        if legend_roi:
            x, y, u, v = legend_roi
            ink[y:v, x:u] = False
        bridged = cv2.dilate(ink.astype(np.uint8), kernel)
        contours, _ = cv2.findContours(bridged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:3]:
            if not .08*h*w < cv2.contourArea(contour) < .92*h*w:
                continue
            candidate = np.zeros_like(mask)
            cv2.drawContours(candidate, [contour], 0, 255, cv2.FILLED)
            candidate = cv2.erode(candidate, kernel)
            count = np.count_nonzero(candidate)
            if count > .07*h*w and np.count_nonzero(ink & (candidate > 0)) < count*.40:
                mask, mode = candidate, name
                break
        if mode != "unbounded":
            break
    if legend_roi:
        x, y, u, v = legend_roi
        mask[y:v, x:u] = 0
    outlines = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    outline = max(outlines, key=cv2.contourArea) if outlines else np.empty((0, 1, 2), np.int32)
    return mask, {"source": mode, "polygon_px": cv2.approxPolyDP(outline, 2, True).reshape(-1, 2).tolist()
                  if outline.size else []}


def preflight(data: bytes, filename: str) -> Plan:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
        raise ValueError("控规图请使用 PDF、JPG 或 PNG；DXF 请使用 CAD 导入接口")
    try:
        rgb, texts, warnings = render(data, suffix)
    except (fitz.FileDataError, UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise ValueError("无法读取图纸，请核对文件格式或重新导出") from None
    swatches, roi, notes = detect_swatches(rgb, legend_boxes(rgb), texts)
    warnings.extend(notes)
    mask, boundary = planning_boundary(rgb, roi)
    scale = detect_scale(rgb, texts)
    if not any(s["land_code"] for s in swatches):
        warnings.append("未自动定类图例，可使用手工颜色规则补全街坊。")
    if boundary["source"] == "unbounded":
        warnings.append("未检出可靠的闭合规划范围线，已使用扣除图例后的图面。")
    boundary["legend_roi_px"] = roi
    return Plan(rgb, mask, swatches, scale, boundary, texts, warnings)


def rgb_lab(values):
    return cv2.cvtColor(np.asarray(values, np.uint8).reshape(1, -1, 3), cv2.COLOR_RGB2LAB)[0].astype(np.float32)


def contours(mask: np.ndarray, min_area: int = 16):
    found, hierarchy = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return
    links = hierarchy[0]

    def ring(item):
        return cv2.approxPolyDP(item, .75, True).reshape(-1, 2)

    for i, outer in enumerate(found):
        if links[i][3] != -1 or cv2.contourArea(outer) < min_area:
            continue
        shell = ring(outer)
        if len(shell) < 3:
            continue
        inner = []
        j = links[i][2]
        while j != -1:
            # Fill tiny text/antialiasing holes but retain genuine interior rings.
            if cv2.contourArea(found[j]) >= 12:
                hole = ring(found[j])
                if len(hole) >= 3:
                    inner.append(hole)
            j = links[j][0]
        yield from (p for p in polygon_parts(repaired(Polygon(shell, inner))) if p.area >= min_area)


def detect_road_barriers(rgb, active, water, transform):
    """Find long pale road corridors between classified blocks."""
    _, saturation, value = cv2.split(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV))
    pavement = active & ~water & (saturation <= 45) & (value >= 185)
    pavement = cv2.morphologyEx(pavement.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    dist = cv2.distanceTransform(pavement, cv2.DIST_L2, 5)
    scale = transform.m_per_pixel
    center = ((dist >= max(1.35, 10/scale)) & (dist <= max(4, 42/scale)) &
              (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8))-.1)).astype(np.uint8)
    lines = cv2.HoughLinesP(center, 1, np.pi/180, threshold=18,
                            minLineLength=max(18, int(160/scale)), maxLineGap=max(3, int(25/scale)))
    if lines is None:
        return []
    corridors = []
    for x, y, u, v in lines[:, 0]:
        samples = np.linspace((x, y), (u, v), 16).astype(int)
        radius = dist[samples[:, 1], samples[:, 0]]
        if np.count_nonzero(radius >= 1) < 14:
            continue
        # Keep only the road center strip. Adjacent development stays in its parcel.
        line = transform.to_metric(LineString([(x, y), (u, v)]))
        corridors.append(line.buffer(3, quad_segs=2))
    return corridors


def extract(plan: Plan, transform, overrides: dict, rules: list):

    swatches = [dict(s) for s in plan.swatches]
    by_id = {s["id"]: s for s in swatches}
    for key, raw in overrides.items():
        if key not in by_id:
            raise ValueError(f"图例编号不存在：{key}")
        code = normalize_code(raw) if raw.strip() else None
        if not code and raw.strip():
            raise ValueError(f"无法识别用地编码：{raw}")
        by_id[key].update(land_code=code, land_name=land_name(code) if code else "", manual=True)
    for index, rule in enumerate(rules):
        code = normalize_code(rule.land_code)
        if not code:
            raise ValueError(f"无法识别用地编码：{rule.land_code}")
        swatches.append({"id": f"custom-{index+1}", "land_code": code, "label": "手工颜色规则",
                         "land_name": land_name(code), "colors": [rule.rgb], "tolerance": rule.tolerance,
                         "matched_area_m2": 0, "enclosure_id": rule.enclosure_id, "manual": True})

    lab = cv2.cvtColor(plan.rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    active = plan.mask > 0
    best = np.full(active.shape, np.inf, np.float32)
    assigned = np.full(active.shape, -1, np.int16)
    groups = []
    ink = cv2.cvtColor(plan.rgb, cv2.COLOR_RGB2GRAY)
    for s in swatches:
        code = s["land_code"]
        if not code or s.get("enclosure_id"):
            continue
        for color, lab_color in zip(s["colors"], rgb_lab(s["colors"])):
            # White paper and map annotation strokes cannot become supply parcels.
            if min(color) >= 242 or code == "ROAD" and max(color)-min(color) < 14:
                continue
            near = next((g for g in groups if np.linalg.norm(g["lab"]-lab_color) <= 3.2), None)
            if near is not None:
                near["swatches"].append(s)
            else:
                groups.append({"lab": lab_color, "swatches": [s], "rgb": color})
    water = np.zeros(active.shape, bool)
    for i, group in enumerate(groups):
        distance = np.square(lab-group["lab"]).sum(axis=2)
        sw = group["swatches"]
        protect = any(s["land_code"] == "E1" for s in sw)
        tolerance = max((s.get("tolerance", 14 if protect else 10) for s in sw))
        valid = active & (distance <= tolerance**2) & (ink >= 30)
        if protect:
            water |= valid
        nearer = valid & (distance < best)
        best[nearer] = distance[nearer]
        assigned[nearer] = i
    # Water colors win their tight neighborhood even when similar municipal
    # colors are present. Multiple swatches may describe the same water class.
    for i, group in enumerate(groups):
        if any(s["land_code"] == "E1" for s in group["swatches"]):
            water_color = np.square(lab-group["lab"]).sum(axis=2) <= 14**2
            assigned[water & water_color] = i

    parcel_data = []
    warnings = []
    matched_mask = np.zeros(active.shape, bool)
    collisions = 0
    text_points = [(label_code(t, True), Point((x+u)/2, (y+v)/2)) for t,x,y,u,v in plan.texts
                   if t.strip() and t.strip()[0].isascii() and t.strip()[0].isalpha()]
    for i, group in enumerate(groups):
        options = {s["land_code"]: s for s in reversed(group["swatches"])}
        selected = assigned == i
        if not selected.any():
            continue
        # Close single-pixel scan seams and thin overprinted labels without
        # swallowing road-width gaps or another class's color.
        closed = cv2.morphologyEx(selected.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
        closed &= active & ((assigned < 0) | selected)
        closed &= ~water if "E1" not in options else active
        if max(group["rgb"]) - min(group["rgb"]) <= 10:
            # Pale thin road casings and overprinted text are not gray land-use fills.
            closed = cv2.morphologyEx(closed.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
        for poly in contours(closed, 20):
            if "E1" in options:
                swatch = options["E1"]
            elif len(options) == 1:
                swatch = next(iter(options.values()))
            else:
                votes = Counter(code for code, p in text_points if code in options and poly.covers(p))
                if votes:
                    swatch = options[votes.most_common(1)[0][0]]
                else:
                    collisions += 1
                    # Never infer a rare high-intensity facility from shared ink.
                    safe = min(options, key=lambda code: (not options[code].get("manual", False),
                                                         code in {"B42", "U15", "U14", "U12", "U31", "B41", "S2"},
                                                         "+" in code,
                                                         default_spec().landuses[code].density["v8_high_intensity"], code))
                    swatch = options[safe]
            parcel_data.append((poly, swatch))
        matched_mask |= closed

    unmatched = []
    # Candidate fills must be spatially coherent and enclosed. Quantize colors
    # before testing components so aerial-image textures do not become parcels.
    unmatched_ink = active & ~matched_mask & ~water & (ink > 42) & (ink < 244)
    hsv = cv2.cvtColor(plan.rgb, cv2.COLOR_RGB2HSV)
    unmatched_ink &= (hsv[:, :, 1] >= 32) | (ink < 190)
    colors, counts = np.unique((plan.rgb[unmatched_ink] // 12), axis=0, return_counts=True)
    positions = np.argsort(counts)[-36:][::-1]
    visited = np.zeros(active.shape, bool)
    for idx in positions:
        if len(unmatched) >= 100 or counts[idx] < 45:
            break
        color = np.minimum(colors[idx].astype(np.int16)*12+5, 255)
        region = cv2.inRange(plan.rgb, tuple(int(max(0, v-11)) for v in color),
                             tuple(int(min(255, v+11)) for v in color)) > 0
        for poly in contours(region & unmatched_ink & ~visited, 40):
            if len(unmatched) >= 100:
                break
            x1,y1,x2,y2 = poly.bounds
            if min(x2-x1, y2-y1) < 5 or poly.area / ((x2-x1)*(y2-y1)) < .22:
                continue
            p = poly.representative_point()
            x, y = int(round(p.x)), int(round(p.y))
            ring = np.asarray(poly.exterior.coords, np.int32)
            if visited[y, x]:
                continue
            # Paint only this patch to avoid repeatedly allocating a full map mask.
            patch = visited[int(y1):int(y2)+1, int(x1):int(x2)+1]
            local = np.zeros(patch.shape, np.uint8)
            cv2.fillPoly(local, [ring - [int(x1), int(y1)]], 1)
            patch |= local > 0
            key = f"enclosure-{x}-{y}"
            chosen = next((s for s in swatches if s.get("enclosure_id") == key), None)
            if chosen:
                parcel_data.append((poly, chosen))
            else:
                unmatched.append({"id": key, "center_px": [x, y], "bbox_px": [x1,y1,x2,y2],
                                  "rgb": plan.rgb[y, x].tolist(), "outline_px": ring.tolist(),
                                  "area_m2": round(transform.to_metric(poly).area, 2)})

    parcels = []
    protected = [poly for poly, s in parcel_data if s["land_code"] == "E1"]
    protected_tree = STRtree(protected)
    for poly, swatch in parcel_data:
        if swatch["land_code"] != "E1":
            hits = protected_tree.query(poly, predicate="intersects")
            if len(hits):
                poly = repaired(poly.difference(unary_union([protected[i] for i in hits])))
        for part in polygon_parts(poly):
            metric = transform.to_metric(part)
            if metric.area <= 0:
                continue
            swatch["matched_area_m2"] += metric.area
            parcels.append(Parcel(f"parcel-{len(parcels)+1}", swatch["land_code"], metric, {}))
    for s in swatches:
        s["matched_area_m2"] = round(s["matched_area_m2"], 2)
    if collisions:
        warnings.append(f"{collisions} 个地块存在同色候选且缺少可读地块标注，已保守定类。")
    unknown = sum(not s["land_code"] for s in swatches)
    if unknown:
        warnings.append(f"{unknown} 张图例色卡待核对编码。")
    if unmatched:
        warnings.append(f"发现 {len(unmatched)} 个未匹配街坊候选，可手工补全。")
    boundary = unary_union(list(contours(plan.mask, 40)))
    roads = detect_road_barriers(plan.rgb, active, water, transform)
    return parcels, swatches, unmatched, warnings, transform.to_metric(boundary) if not boundary.is_empty else None, roads


def plan_metadata(plan, *, include_preview=True, swatches=None):
    swatches = plan.swatches if swatches is None else swatches
    height, width = plan.rgb.shape[:2]
    metadata = {
        "width_px": width, "height_px": height, "scale": plan.scale, "boundary": plan.boundary,
        "legend": swatches, "legend_stats": {"total": len(swatches),
                                              "classified": sum(bool(s["land_code"]) for s in swatches)},
        "warnings": plan.warnings,
    }
    if include_preview:
        metadata["preview_base64"] = plan.preview()
    return metadata


def analyze(plan: Plan, options: PlanOptions, llm_overrides=None):
    registration = options.registration
    height, width = plan.rgb.shape[:2]
    params = registration.model_dump(exclude={"opacity"}, exclude_none=True)
    manual_scale = {"m_per_pixel", "width_m", "height_m", "corners", "control_points"} & params.keys()
    if not manual_scale and plan.scale["m_per_pixel"] is not None:
        params.setdefault("m_per_pixel", plan.scale["m_per_pixel"])
    transform = pixel_transform(width, height, **params)
    overrides = {**(llm_overrides or {}), **options.overrides}
    parcels, swatches, unmatched, warnings, boundary, roads = extract(plan, transform, overrides, options.color_rules)
    metadata = plan_metadata(plan, swatches=swatches)
    metadata["scale"] = {**plan.scale, "m_per_pixel": transform.m_per_pixel, "needs_scale_confirm": False}
    manual_position = {"center_lon", "center_lat", "rotation_deg", "corners", "control_points"} & registration.model_fields_set
    if manual_scale:
        metadata["scale"]["source"] = "manual_affine"
    if not manual_position:
        warnings.append("图像按默认横琴锚点与图示比例尺落位，绝对位置须用控制点核对。")
    corners = [(0, 0), (width, 0), (width, height), (0, height)]
    metadata["registration"] = {
        "corners": [list(transform.to_geo(Point(x, y)).coords[0]) for x, y in corners],
        "opacity": registration.opacity,
        "transform_mode": transform.mode, "control_points": params.get("control_points"),
        "rmse_m": transform.rmse_m,
        "position_source": "manual_affine" if manual_position else "default_anchor",
    }
    if transform.mode == "affine":
        metadata["registration"]["matrix"] = transform.matrix
    metadata["unmatched_enclosures"] = unmatched
    package = plan_package(parcels, transform.frame, options.config, boundary, roads)
    return {**metadata, **package, "warnings": [*plan.warnings, *warnings, *package["warnings"]]}
