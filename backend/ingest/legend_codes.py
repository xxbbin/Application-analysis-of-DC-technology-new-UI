"""通过权威目录和规划图常见文字识别用地分类。"""
from functools import cache
import re
from unicodedata import normalize

from backend.core.spec_loader import default_spec, normalize_code as canonical_code

TOKEN = re.compile(r"(?<![A-Z0-9+])(?:[A-Z][A-Z0-9]*|[0-9]{2,4})(?:\+[A-Z][A-Z0-9]*)*(?![A-Z0-9+])")


def normalize_code(raw: str, label: str = "") -> str | None:
    text = "".join(normalize("NFKC", raw).upper().split())
    if text in {"A1(A2)", "A1/A2"}:
        return "A2"
    code = canonical_code(text, label)
    return code if code in default_spec().landuses else None


def land_name(code: str) -> str:
    return default_spec().landuses[code].name


@cache
def _labels():
    names = {
        "城市道路": "ROAD", "主干道": "ROAD", "快速路": "ROAD", "文化设施": "A2",
        "海域": "E1", "水域": "E1", "水系": "E1", "河道": "E1", "山体": "E2",
        "农林": "E2", "林地": "E2", "防护绿地": "G2", "公园绿地": "G1",
        "二类居住": "R2", "住宅": "R2", "幼托": "R53", "行政办公": "A1",
        "商住混合": "BR", "商务": "B2", "新型产业": "M0", "充电站": "B42",
    }
    names.update({v.name: k for k, v in default_spec().landuses.items()})
    return sorted(names.items(), key=lambda entry: -len(entry[0]))


def label_code(label: str, embedded: bool = False) -> str | None:
    label = normalize("NFKC", label).strip().upper()
    # CAD commonly separates the leading use code with underscores.
    code = normalize_code(label, label)
    if code:
        return code
    if embedded:
        for match in TOKEN.finditer(label):
            if code := normalize_code(match[0], label):
                return code
    return next((code for name, code in _labels() if name in label), None)
