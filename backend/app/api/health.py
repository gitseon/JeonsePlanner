"""설정 상태 점검. 키가 '있는지'만 알려 주고 값·경로는 내보내지 않는다."""
from fastapi import APIRouter, Depends

from app.api.deps import current_settings
from app.config import Settings
from app.schemas import HealthOut

router = APIRouter(prefix="/api", tags=["상태"])


def _index_ready(settings: Settings) -> bool:
    d = settings.reglens_chroma_dir
    try:
        return d.is_dir() and any(d.iterdir())
    except OSError:
        return False


@router.get("/health", response_model=HealthOut, summary="키·규정 색인 설정 여부")
def health(settings: Settings = Depends(current_settings)):
    return HealthOut(
        llm_key=bool(settings.gms_key),
        data_go_kr_key=bool(settings.data_go_kr_key),
        fss_key=bool(settings.fss_finlife_key),
        ecos_key=bool(settings.ecos_key),
        rag_index=_index_ready(settings),
    )
