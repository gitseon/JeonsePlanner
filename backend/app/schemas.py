"""API 요청·응답 모델(Pydantic v2). 모든 라우터가 여기 모델만 쓴다."""
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"   # 0 으로 채운 HH:MM — 저장소가 문자열로 비교한다

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
HHMM = Annotated[str, Field(pattern=TIME_PATTERN)]
MAX_WON = 10_000_000_000_000   # 10조 원 — sqlite INTEGER(64비트)를 넘지 않는 현실적인 상한
Money = Annotated[int, Field(ge=0, le=MAX_WON)]


# ---------- chat ----------

class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, pattern=SESSION_ID_PATTERN)
    message: Message


class StepView(BaseModel):
    """이번 턴에 일어난 이벤트 하나. 해당 없는 필드는 null."""
    seq: int
    type: str
    step: str | None = None
    tool: str | None = None
    ok: bool | None = None
    error_code: str | None = None
    elapsed_ms: int | float | None = None
    round: int = 0


class ErrorView(BaseModel):
    code: str
    message: str


class ChatResponse(BaseModel):
    session_id: str
    text: str = ""
    recommendations: list[dict] = Field(default_factory=list)
    excluded: list[dict] = Field(default_factory=list)
    criteria: dict = Field(default_factory=dict)
    base_rate: dict | None = None
    evidence: list[dict] = Field(default_factory=list)
    data_notes: list[str] = Field(default_factory=list)
    clarify: list[str] = Field(default_factory=list)
    clarify_questions: list[str] = Field(default_factory=list)
    stop_reason: str | None = None
    error_notice: str | None = None
    tool_errors: list[dict] = Field(default_factory=list)
    disclaimer: str | None = None
    conditions: dict = Field(default_factory=dict)
    steps: list[StepView] = Field(default_factory=list)
    replans: int = 0
    intent: str | None = None
    error: ErrorView | None = None
    sources: list[dict] = Field(default_factory=list)   # 답변에 인용된 규정 출처


# ---------- plans ----------

class PlanIn(BaseModel):
    """계획 입력. 시각은 'HH:MM'(0 채움).

    시작·종료가 둘 다 있으면 시작 < 종료여야 한다(아니면 422). 둘 중 하나만 있는 것은 허용하지만,
    그 계획은 시간 겹침 검사 대상이 아니다(저장소가 양쪽 시각이 모두 있는 계획끼리만 비교한다).
    """
    title: Title
    gu: str | None = Field(default=None, max_length=50)
    apt_nm: str | None = Field(default=None, max_length=100)
    deal_id: str | None = Field(default=None, max_length=100)
    deposit_won: Money | None = None
    product_id: str | None = Field(default=None, max_length=100)
    product_name: str | None = Field(default=None, max_length=100)
    loan_won: Money | None = None
    monthly_interest_won: Money | None = None
    schedule_date: date
    start_time: HHMM | None = None
    end_time: HHMM | None = None
    memo: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _start_before_end(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValueError("시작 시각은 종료 시각보다 빨라야 합니다")
        return self


class PlanOut(PlanIn):
    # 저장된 값을 그대로 돌려주므로 입력 검증은 의미가 없다 — 입력 모델의 필드를 이어받기만 한다.
    id: str
    created_at: str
    updated_at: str


class PlanSaved(BaseModel):
    plan: PlanOut
    overlaps: list[PlanOut] = Field(default_factory=list)


# ---------- logs ----------

class LogSessionOut(BaseModel):
    session_id: str
    started_at: str
    ended_at: str
    event_count: int
    replans: int


class LogEventOut(BaseModel):
    seq: int
    ts: str
    type: str
    step: str | None = None
    payload: dict


class VerdictWarning(BaseModel):
    kind: str
    detail: str


class LogVerdictOut(BaseModel):
    session_id: str
    verdict: Literal["normal", "anomaly", "undetermined"]
    warnings: list[VerdictWarning] = Field(default_factory=list)
    diagnosis: str | None = None
    created_at: str | None = None


# ---------- health ----------

class HealthOut(BaseModel):
    llm_key: bool
    data_go_kr_key: bool
    fss_key: bool
    ecos_key: bool
    rag_index: bool
