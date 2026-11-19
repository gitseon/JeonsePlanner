"""환경변수 기반 설정. get_settings()는 호출마다 환경변수를 다시 읽는다."""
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


def get_settings() -> Settings:
    return Settings(
        gms_key=_opt("GMS_KEY"),
        gms_base_url=os.environ.get("GMS_BASE_URL") or "https://gms.ssafy.io/gmsapi/api.openai.com/v1/",
        chat_model=os.environ.get("CHAT_MODEL") or "gpt-6.1-sol",
        fast_model=os.environ.get("FAST_MODEL") or "gpt-6-luna",
        embedding_model=os.environ.get("EMBEDDING_MODEL") or "text-embedding-3-small",
        data_go_kr_key=_opt("DATA_GO_KR_KEY"),
        fss_finlife_key=_opt("FSS_FINLIFE_KEY"),
        ecos_key=_opt("ECOS_KEY"),
        max_replan=int(os.environ.get("MAX_REPLAN") or 3),
        db_path=os.environ.get("DB_PATH") or "planner.db",
        reglens_chroma_dir=Path(os.environ.get("REGLENS_CHROMA_DIR") or _DEFAULT_CHROMA_DIR),
    )
