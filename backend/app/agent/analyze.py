"""요청 분석(LLM 구조화 출력)과 조건 병합."""
from datetime import date

from app.agent.state import Analysis, Conditions
from app.domain.regions import to_lawd_cd

_WEEKDAYS = "월화수목금토일"

_RULES = """\
당신은 전세자금 대출 플래너의 요청 분석기입니다. 사용자 메시지를 읽고 의도와 조건을 구조화해 돌려주세요.

규칙
- 사용자가 말하지 않은 값은 반드시 null 로 둡니다. 추측하거나 기본값을 채우지 않습니다.
- 금액은 원 단위 정수입니다. 3억 → 300000000, 8천만(8천) → 80000000, 월 100만 → 1000000.
- '20평'처럼 평수는 ㎡로 환산하지 않습니다(공급/전용 중 무엇인지 알 수 없음). area_min_m2 는 null 로 두고, 사용자가 말한 평수를 reason 에 적습니다.
- 서울 외 지역(예: 분당, 수원)이면 gu 는 null 로 두고 reason 에 지역을 적습니다. gu 는 서울 구 이름('마포구')입니다.
- intent 규칙
  - plan: 전세 대출·보증금·월 이자 계획을 요청.
  - regulation: 대출 관련 규정·제도·수수료·권리에 대한 질문. 이때 question 에 검색할 질문을 적습니다.
  - other: 인사, 사용법, 그 외.
- conditions 에는 이번 메시지에서 사용자가 새로 말했거나 바꾼 값만 넣습니다. 이전에 알려진 조건을 다시 적지 않습니다.
  예: 이전 조건이 마포구이고 메시지가 '서대문구로 바꿔줘'이면 conditions 는 gu=서대문구 하나뿐입니다."""


def _prev_text(prev: Conditions | None) -> str:
    if prev is None:
        return "없음"
    known = prev.model_dump(exclude_none=True)
    return ", ".join(f"{k}={v}" for k, v in known.items()) or "없음"


def build_prompt(message: str, prev: Conditions | None, today: date, pending_question: str | None = None) -> str:
    """pending_question 은 직전 턴에 사용자에게 되물은 질문(있을 때만). 짧은 답('8천만원')을 그 항목으로 읽게 한다."""
    pending = ""
    if pending_question:
        pending = (
            f"직전에 사용자에게 한 질문: {pending_question}\n"
            "사용자의 이번 메시지는 이 질문에 대한 답일 수 있습니다. 단위 없이 금액만 말했다면 그 질문이 묻는 항목"
            "(예: 자기자금)의 값으로 해석하고, 이 경우 intent는 plan으로 분류하세요.\n\n"
        )
    return (
        f"{_RULES}\n\n"
        f"오늘 날짜: {today.isoformat()} ({_WEEKDAYS[today.weekday()]}요일)\n"
        f"이전 조건(참고용, 이번 메시지에서 말한 것만 추출): {_prev_text(prev)}\n\n"
        f"{pending}"
        f"사용자 메시지:\n{message}"
    )


def analyze(message: str, prev: Conditions | None, llm, today: date | None = None,
            pending_question: str | None = None) -> Analysis:
    """llm 은 호출자가 빠른 모델(get_chat_model(settings, fast=True))로 넘긴다."""
    prompt = build_prompt(message, prev, today or date.today(), pending_question)
    result = llm.with_structured_output(Analysis).invoke(prompt)
    return result if isinstance(result, Analysis) else Analysis.model_validate(result)


def merge_conditions(prev: Conditions | None, new: Conditions) -> Conditions:
    """None 이 아닌 new 필드만 prev 위에 덮어쓴 새 Conditions. 입력은 바꾸지 않는다."""
    merged = prev.model_dump() if prev is not None else {}
    merged.update(new.model_dump(exclude_none=True))
    return Conditions(**merged)  # 다시 검증하므로 구 이름은 항상 정규화된 상태


def missing_for_plan(c: Conditions) -> list[str]:
    missing: list[str] = []
    if not c.gu:
        missing.append("gu")
    if c.monthly_cap_won is not None and c.own_funds_won is None:
        missing.append("own_funds_won")  # 월 상한만으로는 계산 시작점이 없다
    if c.gu and to_lawd_cd(c.gu) is None:
        missing.append("gu_unsupported")
    return missing
