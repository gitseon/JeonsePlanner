"""환경변수 기반 설정. get_settings()는 호출마다 환경변수를 다시 읽는다."""
import math
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# backend/app/config.py -> parents[2] = 프로젝트 폴더(JeonsePlanner)
_PROJECT_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_CHROMA_DIR = _PROJECT_DIR.parent / "RegLens" / "data" / "chroma"

load_dotenv(_PROJECT_DIR / "backend" / ".env")  # 이미 설정된 환경변수는 덮어쓰지 않음


def _opt(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value else None


DEFAULT_LLM_TIMEOUT_SEC = 30.0
DEFAULT_LLM_MAX_RETRIES = 1
DEFAULT_DIAGNOSIS_TIMEOUT_SEC = 10.0
DEFAULT_LLM_MAX_TOKENS = 2048
DEFAULT_ANTHROPIC_BASE_URL = "https://gms.ssafy.io/gmsapi/api.anthropic.com"   # GMS 의 Anthropic 경로(GMS_KEY 로 인증)
DEFAULT_CLAUDE_MODEL = "claude-haiku-5-5"


def _positive_number(name: str, default, cast):
    """양수만 받는다. 비었거나 숫자가 아니거나 0 이하·nan·inf 이면 기본값."""
    raw = os.environ.get(name)
    try:
        value = cast(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and value > 0 else default


@dataclass(frozen=True)
class Settings:
    gms_key: str | None
    gms_base_url: str
    chat_model: str
    fast_model: str
    embedding_model: str
    data_go_kr_key: str | None
    fss_finlife_key: str | None
    ecos_key: str | None
    max_replan: int
    db_path: str
    reglens_chroma_dir: Path
    llm_timeout_sec: float = DEFAULT_LLM_TIMEOUT_SEC             # LLM·임베딩 호출 한 번의 제한 시간
    llm_max_retries: int = DEFAULT_LLM_MAX_RETRIES               # SDK 자동 재시도 횟수
    diagnosis_timeout_sec: float = DEFAULT_DIAGNOSIS_TIMEOUT_SEC  # 이상 진단 LLM 호출이 응답을 붙잡아 둘 수 있는 최대 시간
    anthropic_base_url: str = DEFAULT_ANTHROPIC_BASE_URL         # CHAT_MODEL/FAST_MODEL 이 claude* 일 때 쓰는 경로
    llm_max_tokens: int = DEFAULT_LLM_MAX_TOKENS                 # Claude 응답 최대 토큰(OpenAI 경로에는 쓰지 않는다)


def get_settings() -> Settings:
    return Settings(
        gms_key=_opt("GMS_KEY"),
        gms_base_url=os.environ.get("GMS_BASE_URL") or "https://gms.ssafy.io/gmsapi/api.openai.com/v1/",
        chat_model=os.environ.get("CHAT_MODEL") or DEFAULT_CLAUDE_MODEL,
        fast_model=os.environ.get("FAST_MODEL") or DEFAULT_CLAUDE_MODEL,
        embedding_model=os.environ.get("EMBEDDING_MODEL") or "text-embedding-3-small",
        data_go_kr_key=_opt("DATA_GO_KR_KEY"),
        fss_finlife_key=_opt("FSS_FINLIFE_KEY"),
        ecos_key=_opt("ECOS_KEY"),
        max_replan=int(os.environ.get("MAX_REPLAN") or 3),
        db_path=os.environ.get("DB_PATH") or "planner.db",
        reglens_chroma_dir=Path(os.environ.get("REGLENS_CHROMA_DIR") or _DEFAULT_CHROMA_DIR),
        llm_timeout_sec=_positive_number("LLM_TIMEOUT_SEC", DEFAULT_LLM_TIMEOUT_SEC, float),
        llm_max_retries=_positive_number("LLM_MAX_RETRIES", DEFAULT_LLM_MAX_RETRIES, int),
        diagnosis_timeout_sec=_positive_number("DIAGNOSIS_TIMEOUT_SEC", DEFAULT_DIAGNOSIS_TIMEOUT_SEC, float),
        anthropic_base_url=os.environ.get("ANTHROPIC_BASE_URL") or DEFAULT_ANTHROPIC_BASE_URL,
        llm_max_tokens=_positive_number("LLM_MAX_TOKENS", DEFAULT_LLM_MAX_TOKENS, int),
    )
