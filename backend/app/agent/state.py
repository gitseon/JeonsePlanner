"""에이전트가 공유하는 데이터 모델.

Conditions·Analysis는 LLM 호출 코드(analyze.py/llm.py)와 분리해 여기에 둔다 — 이후 단계(계획 그래프 등)가
LLM 의존성을 끌어오지 않고 모델만 import 할 수 있도록. 금액은 항상 원 단위 int.
"""
from typing import Literal, TypedDict

from pydantic import BaseModel, Field, field_validator

from app.domain.regions import normalize_gu


class Conditions(BaseModel):
    # 기준
    gu: str | None = None  # 서울 구 이름. 서울 구로 읽히면 '마포구'처럼 정규화, 아니면 입력 그대로(미지원 판정용)
    # 선호
    area_min_m2: float | None = None
    apt_nm: str | None = None
    repay_type: Literal["만기일시상환", "분할상환"] | None = None
    # 제약
    deposit_max_won: int | None = None
    own_funds_won: int | None = None
    monthly_cap_won: int | None = None

    @field_validator("gu", "apt_nm", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("gu")
    @classmethod
    def _canonical_gu(cls, v: str | None) -> str | None:
        return normalize_gu(v) or v

    @field_validator("area_min_m2", "deposit_max_won", "own_funds_won", "monthly_cap_won", mode="after")
    @classmethod
    def _non_positive_to_none(cls, v):
        # LLM 출력이 0·음수여도 검증 오류로 터뜨리지 않고 '말하지 않은 값'으로 취급한다
        return v if v is None or v > 0 else None


class Analysis(BaseModel):
    intent: Literal["plan", "regulation", "other"]
    reason: str
    conditions: Conditions = Field(default_factory=Conditions)  # 이번 메시지에서 새로 말한 값만
    question: str | None = None  # regulation 일 때 검색할 질문


class PlannerState(TypedDict, total=False):
    """LangGraph 메인 루프 상태. 체크포인트(thread_id=session_id)로 턴을 넘어 남는 것은 conditions·history 뿐이고
    나머지는 매 턴 analyze 노드가 비운다. Tool 원본 응답(tool_cache·deals·products·base_rate)은 respond 노드가
    턴 끝에 비우므로 체크포인트에 남지 않는다(F3010: 요약만 보관).
    """
    # 턴 입력
    session_id: str
    message: str
    # 턴을 넘어 유지
    conditions: dict                 # Conditions.model_dump()
    history: list[dict]              # 최근 5턴 {"user", "summary"} — Tool 원본 미보관
    # 턴마다 초기화
    intent: str
    intent_reason: str
    missing: list[str]
    plan: list[dict]                 # 이번 라운드 계획 [{"tool","args","fixed"}]
    tool_cache: dict[str, dict]      # f"{tool}:{json.dumps(args, sort_keys=True, ensure_ascii=False)}" → 응답
    deals: list[dict]                # 라운드 누적(deal_id 기준 합집합)
    products: list[dict]             # 라운드 누적(product_id 기준 합집합)
    base_rate: dict | None
    fits: list[dict]
    excluded: list[dict]
    criteria: dict
    replan_round: int
    stop_reason: str | None          # None | "REPLAN_LIMIT" | "TOOL_UNAVAILABLE"
    tool_errors: list[dict]          # 이번 턴 실패한 호출 [{"tool","code"}]
    evidence: list[dict]             # 이번 턴 실제 호출 [{"tool","summary"}]
    data_notes: list[str]            # 실거래 Tool 의 note(중복 제거)
    reply_text: str | None           # other(사용법 안내)·regulation(rag) 답변 문장
    regulation_question: str | None
    rag_notice: str | None
    sources: list[dict]              # 인용된 출처의 메타데이터
    run_verdict: dict | None
    answer: dict
