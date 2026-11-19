"""계획 라우터(저장·조회·수정·삭제). 시간이 겹치면 저장은 하되 겹친 계획을 함께 알려 준다."""
from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_plan_repo
from app.schemas import PlanIn, PlanOut, PlanSaved
from app.store.plans import PlanRepo

router = APIRouter(prefix="/api/plans", tags=["계획"])
NOT_FOUND = "그런 계획이 없습니다."


@router.post("", response_model=PlanSaved, status_code=201, summary="계획 저장")
def create_plan(plan: PlanIn, repo: PlanRepo = Depends(get_plan_repo)):
    saved, overlaps = repo.create(plan.model_dump(mode="json"))
    return {"plan": saved, "overlaps": overlaps}


@router.get("", response_model=list[PlanOut], summary="계획 목록")
def list_plans(repo: PlanRepo = Depends(get_plan_repo)):
    return repo.list()


@router.get("/{plan_id}", response_model=PlanOut, summary="계획 한 건 조회")
def get_plan(plan_id: str, repo: PlanRepo = Depends(get_plan_repo)):
    found = repo.get(plan_id)
    if found is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return found


@router.put("/{plan_id}", response_model=PlanSaved, summary="계획 수정(전체 교체)")
def update_plan(plan_id: str, plan: PlanIn, repo: PlanRepo = Depends(get_plan_repo)):
    saved, overlaps = repo.update(plan_id, plan.model_dump(mode="json"))
    if saved is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return {"plan": saved, "overlaps": overlaps}


@router.delete("/{plan_id}", status_code=204, summary="계획 삭제")
def delete_plan(plan_id: str, repo: PlanRepo = Depends(get_plan_repo)):
    if not repo.delete(plan_id):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
