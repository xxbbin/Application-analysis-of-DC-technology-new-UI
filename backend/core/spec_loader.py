"""加载并校验唯一参数契约。"""

from functools import lru_cache
from pathlib import Path
import unicodedata

from .schemas import KnowledgeBase, PlanningRequest

DEFAULT_SPEC_PATH = Path(__file__).resolve().parents[2] / "spec" / "canonical_spec.json"


def load_canonical_spec(path: Path | str = DEFAULT_SPEC_PATH) -> KnowledgeBase:
    return KnowledgeBase.model_validate_json(Path(path).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def default_spec() -> KnowledgeBase:
    return load_canonical_spec()


def normalize_code(code: str, name: str = "", kb: KnowledgeBase | None = None) -> str:
    kb = kb or default_spec()
    token = "".join(unicodedata.normalize("NFKC", code).upper().split())
    mapped = kb.code_aliases.get(token, token)
    parts = [kb.code_aliases.get(part, part) for part in mapped.split("+")]
    if parts == ["A1"] and "文化" in name:
        return "A2"
    normalized = "+".join(parts)
    if len(parts) == 1 or normalized in kb.landuses:
        return normalized
    ordered = sorted(parts)
    return next((key for key in kb.landuses if "+" in key and sorted(key.split("+")) == ordered), normalized)


def get_default_benchmark_request(kb: KnowledgeBase | None = None) -> PlanningRequest:
    return (kb or default_spec()).benchmark.model_copy(deep=True)
