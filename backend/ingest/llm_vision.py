"""OpenAI 兼容视觉探针与未定类图例协同识别。"""
import base64
from io import BytesIO
import json
import re
from time import perf_counter
from urllib.parse import urlsplit, urlunsplit

import httpx
from PIL import Image, ImageDraw
from pydantic import Field, SecretStr

from backend.core.schemas import BaseModel
from backend.core.spec_loader import default_spec
from .legend_codes import normalize_code


class VisionConfig(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    api_key: SecretStr
    model: str = Field(min_length=1, max_length=200)
    timeout_sec: float = Field(30, gt=0, le=120)

    def model_post_init(self, context):
        if not self.api_key.get_secret_value().strip() or not self.model.strip():
            raise ValueError("请填写 API Key 和视觉模型名称")
        _endpoint(self.base_url)


class VisionError(RuntimeError):
    """可返回给调用方的视觉服务错误。"""


def _endpoint(base_url):
    parsed = urlsplit(base_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Base URL 须为 HTTP 或 HTTPS 模型接口地址")
    if parsed.query or parsed.fragment:
        raise ValueError("Base URL 须使用接口路径，鉴权信息请填写在 API Key 字段")
    path = parsed.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _data_url(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def _chat(config, prompt, image, max_tokens):
    started = perf_counter()
    try:
        response = httpx.post(
            _endpoint(config.base_url), timeout=config.timeout_sec, follow_redirects=False,
            headers={"Authorization": f"Bearer {config.api_key.get_secret_value().strip()}"},
            json={"model": config.model.strip(), "max_tokens": max_tokens, "messages": [
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": _data_url(image)}},
                ]},
            ]},
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        message = {
            401: "API 鉴权失败，请核对 Key", 403: "API 拒绝访问，请核对 Key 和模型授权",
            400: "视觉请求被拒绝，请核对模型是否支持图片与 OpenAI 兼容协议",
            404: "未找到接口或模型，请核对 Base URL 和模型名称", 429: "请求频率或配额超限",
        }.get(code, "视觉服务返回异常状态")
        raise VisionError(f"{message}（HTTP {code}）") from None
    except httpx.TimeoutException:
        raise VisionError("视觉服务连接超时") from None
    except httpx.HTTPError:
        raise VisionError("无法连接视觉服务，请核对接口和网络") from None

    try:
        content = response.json()["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = " ".join(item["text"] for item in content if item.get("type") == "text")
        if not isinstance(content, str) or not content.strip():
            raise ValueError
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise VisionError("视觉服务未返回有效的消息内容") from None
    return content, round((perf_counter() - started) * 1000)


def probe(config: VisionConfig):
    image = Image.new("RGB", (64, 64), "white")
    ImageDraw.Draw(image).rectangle((12, 12, 51, 51), fill="#2563eb")
    reply, latency = _chat(config, "请识别图片中正方形的颜色。只回复英文颜色名称，例如 RED 或 GREEN。", image, 24)
    confirmed = reply.strip().strip('.!。').casefold() in {"blue", "蓝", "蓝色"}
    return {"ok": confirmed, "multimodal_supported": confirmed, "authentication_ok": True, "latency_ms": latency,
            "message": "鉴权与图像识别已验证" if confirmed else "接口已响应，未能通过图像内容校验"}


def classify_legend(config: VisionConfig, plan, manual_overrides=None):
    """仅用图例局部图辅助定类，结果再用权威目录约束。"""
    pending = [s for s in plan.swatches if not s["land_code"] and s["id"] not in (manual_overrides or {})]
    if not pending:
        return {}
    rgb = Image.fromarray(plan.rgb)
    catalog = "，".join(f"{code} {land.name}" for code, land in default_spec().landuses.items())
    matched = {}
    for start in range(0, len(pending), 18):
        batch = pending[start:start + 18]
        tiles = Image.new("RGB", (620, 52 * len(batch)), "white")
        label = ImageDraw.Draw(tiles)
        for index, swatch in enumerate(batch):
            x, y, w, h = swatch["bbox_px"]
            # Limit the right edge at the next swatch on the same row.
            right = min((s["bbox_px"][0] for s in plan.swatches if s["bbox_px"][0] > x + w
                         and abs(s["bbox_px"][1] - y) < h * .5), default=x + 3 * w)
            crop = rgb.crop((x, max(0, y - 2), min(rgb.width, right), min(rgb.height, y + h + 2)))
            crop.thumbnail((570, 48), Image.Resampling.LANCZOS)
            label.text((4, index * 52 + 16), str(index + 1), fill="black")
            tiles.paste(crop, (44, index * 52 + 2))
        prompt = ("逐行读取控规图例色块内的用地代码与右侧图例文字，按下列目录定类。"
                  "返回 JSON 对象，键为行号字符串，值为目录编码。无法确定时省略该行。目录：" + catalog)
        raw, _ = _chat(config, prompt, tiles, 360)
        fenced = re.fullmatch(r"\s*\x60{3}(?:json)?\s*(.*?)\s*\x60{3}\s*", raw, flags=re.I | re.S)
        try:
            values = json.loads(fenced[1] if fenced else raw)
        except ValueError:
            raise VisionError("视觉服务未返回可解析的图例编码") from None
        if not isinstance(values, dict):
            raise VisionError("视觉服务返回的图例不是行号到编码的映射")
        for index, swatch in enumerate(batch, 1):
            value = values.get(str(index))
            if isinstance(value, str) and (code := normalize_code(value, swatch["label"])):
                matched[swatch["id"]] = code
    return matched
