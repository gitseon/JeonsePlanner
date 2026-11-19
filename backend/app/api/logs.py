"""실행 로그 라우터. 조회와 세션 삭제만 있다 — 수정 경로는 일부러 없다(PUT/PATCH/POST → 405)."""
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import SessionLocks, get_log_repo, get_session_locks
from app.schemas import LogEventOut, LogSessionOut, LogVerdictOut
from app.store.logs import LogRepo

router = APIRouter(prefix="/api/logs", tags=["실행 로그"])
NOT_FOUND = "그런 세션 로그가 없습니다."


@router.get("", response_model=list[LogSessionOut], summary="로그가 있는 세션 목록")
def list_sessions(repo: LogRepo = Depends(get_log_repo)):
    return repo.list_sessions()


@router.get("/{session_id}", response_model=list[LogEventOut], summary="세션의 실행 이벤트(순서대로)")
def get_session(session_id: str, repo: LogRepo = Depends(get_log_repo)):
    events = repo.get_session(session_id)
    if not events:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return events


@router.delete("/{session_id}", status_code=204, summary="세션 로그 삭제")
def delete_session(session_id: str, repo: LogRepo = Depends(get_log_repo),
                   locks: SessionLocks = Depends(get_session_locks)):
    with locks.hold(session_id):
        if not repo.delete_session(session_id):
            raise HTTPException(status_code=404, detail=NOT_FOUND)


@router.get("/{session_id}/verdict", response_model=LogVerdictOut, summary="최근 실행 이상 징후 판정")
def get_verdict(session_id: str, repo: LogRepo = Depends(get_log_repo)):
    verdict = repo.get_verdict(session_id, include_unassessed=True)
    if verdict is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return verdict
