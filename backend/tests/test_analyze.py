from datetime import date

import pytest

from app.agent.analyze import analyze, build_prompt, merge_conditions, missing_for_plan
from app.agent.llm import LLMKeyMissing, get_chat_model
from app.agent.state import Analysis, Conditions
from app.config import get_settings  # 최상단 import: .env 로딩이 monkeypatch.delenv 보다 먼저 끝나야 한다

TODAY = date(2026, 11, 19)  # 목요일


class FakeStructuredLLM:
    """with_structured_output(스키마)로 얻은 객체가 invoke 되면 미리 정한 결과를 돌려준다. 네트워크 없음."""

    def __init__(self, result):
        self.result = result
        self.schema = None
        self.prompts: list = []

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, prompt):
        self.prompts.append(prompt)
        return self.result


# ---- merge_conditions ----

def test_merge_keeps_unchanged():
    prev = Conditions(gu="마포구", deposit_max_won=300_000_000, own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    m = merge_conditions(prev, Conditions(gu="서대문구"))
    assert m.gu == "서대문구" and m.deposit_max_won == 300_000_000
    assert m.own_funds_won == 80_000_000 and m.monthly_cap_won == 1_000_000


def test_merge_is_pure_and_returns_new_object():
    prev = Conditions(gu="마포구", deposit_max_won=300_000_000)
    new = Conditions(gu="서대문구", area_min_m2=59.0)
    m = merge_conditions(prev, new)
    assert m is not prev and m is not new
    assert prev == Conditions(gu="마포구", deposit_max_won=300_000_000)
    assert new == Conditions(gu="서대문구", area_min_m2=59.0)
    assert m == Conditions(gu="서대문구", area_min_m2=59.0, deposit_max_won=300_000_000)


def test_merge_with_no_prev_and_empty_new():
    only_new = merge_conditions(None, Conditions(gu="마포구", repay_type="분할상환"))
    assert only_new == Conditions(gu="마포구", repay_type="분할상환")
    prev = Conditions(gu="마포구")
    same = merge_conditions(prev, Conditions())
    assert same == prev and same is not prev


def test_merge_stores_canonical_gu():
    assert merge_conditions(Conditions(gu="마포구"), Conditions(gu="서대문")).gu == "서대문구"
    # 모르는 이름은 그대로 남아야 missing_for_plan 이 gu_unsupported 로 알려줄 수 있다
    assert merge_conditions(None, Conditions(gu="분당구")).gu == "분당구"


# ---- Conditions 검증 ----

def test_conditions_converts_non_positive_to_none_instead_of_raising():
    c = Conditions(deposit_max_won=-300_000_000, own_funds_won=0, monthly_cap_won=-1, area_min_m2=0)
    assert c.deposit_max_won is None and c.own_funds_won is None
    assert c.monthly_cap_won is None and c.area_min_m2 is None
    ok = Conditions(deposit_max_won=1, area_min_m2=0.5)
    assert ok.deposit_max_won == 1 and ok.area_min_m2 == 0.5


def test_conditions_blank_text_becomes_none_and_gu_canonical():
    c = Conditions(gu="  ", apt_nm="")
    assert c.gu is None and c.apt_nm is None
    assert Conditions(gu="마포").gu == "마포구"
    assert Conditions(gu="분당구").gu == "분당구"
    assert Conditions(apt_nm=" 래미안 ").apt_nm == "래미안"


def test_analysis_normalizes_nested_conditions():
    a = Analysis.model_validate({"intent": "plan", "reason": "r", "conditions": {"gu": "강남", "own_funds_won": -5}})
    assert a.conditions.gu == "강남구" and a.conditions.own_funds_won is None and a.question is None


def test_analysis_rejects_unknown_intent():
    with pytest.raises(ValueError):
        Analysis(intent="chitchat", reason="x", conditions=Conditions())


# ---- missing_for_plan ----

def test_cap_without_own_funds_needs_clarify():
    assert missing_for_plan(Conditions(gu="마포구", monthly_cap_won=1_000_000)) == ["own_funds_won"]


def test_non_seoul_unsupported():
    assert "gu_unsupported" in missing_for_plan(Conditions(gu="분당구"))


def test_missing_gu_and_complete_cases():
    assert missing_for_plan(Conditions()) == ["gu"]
    assert missing_for_plan(Conditions(gu="마포구")) == []
    assert missing_for_plan(Conditions(gu="마포구", monthly_cap_won=1_000_000, own_funds_won=80_000_000)) == []
    # 자기자금만 있고 월 상한이 없으면 되묻지 않는다
    assert missing_for_plan(Conditions(gu="마포구", own_funds_won=80_000_000)) == []


def test_missing_order_follows_brief():
    assert missing_for_plan(Conditions(monthly_cap_won=1_000_000)) == ["gu", "own_funds_won"]
    assert missing_for_plan(Conditions(gu="분당구", monthly_cap_won=1_000_000)) == ["own_funds_won", "gu_unsupported"]


def test_missing_accepts_gu_without_suffix_when_resolvable():
    # model_construct 는 검증(정규화)을 건너뛴다 — 접미사 없는 값이 직접 들어와도 지원 구로 본다
    assert missing_for_plan(Conditions.model_construct(gu="마포")) == []
    assert missing_for_plan(Conditions.model_construct(gu="중")) == ["gu_unsupported"]


# ---- build_prompt / analyze ----

def test_build_prompt_has_date_weekday_and_prev_conditions():
    prev = Conditions(gu="마포구", deposit_max_won=300_000_000, own_funds_won=80_000_000)
    p = build_prompt("서대문구로 바꿔줘", prev, TODAY)
    assert "2026-11-19" in p and "목요일" in p
    assert "마포구" in p and "300000000" in p and "80000000" in p
    assert "서대문구로 바꿔줘" in p
    assert "이번 메시지" in p  # 바꾸거나 더한 값만 뽑으라는 후속 질문 규칙


def test_build_prompt_states_rules():
    p = build_prompt("x", None, TODAY)
    assert "null" in p and "300000000" in p and "80000000" in p and "1000000" in p
    assert "평" in p and "area_min_m2" in p and "reason" in p  # 평수는 환산하지 않는다
    assert "gu" in p and "서울" in p
    assert "plan" in p and "regulation" in p and "other" in p
    assert "이전 조건" in p and "없음" in p  # prev=None 이면 알려진 조건 없음


def test_analyze_uses_structured_output():
    llm = FakeStructuredLLM(Analysis(intent="plan", reason="전세 대출 계획", conditions=Conditions(gu="마포구")))
    out = analyze("마포구 전세", None, llm, today=TODAY)
    assert out.intent == "plan" and out.conditions.gu == "마포구"
    assert llm.schema is Analysis
    assert "마포구 전세" in llm.prompts[0] and "2026-11-19" in llm.prompts[0]


def test_analyze_default_today_and_prev_in_prompt(monkeypatch):
    llm = FakeStructuredLLM(Analysis(intent="other", reason="인사", conditions=Conditions()))
    analyze("안녕", Conditions(gu="강남구"), llm)
    assert date.today().isoformat() in llm.prompts[0] and "강남구" in llm.prompts[0]


def test_analyze_accepts_dict_result_from_llm():
    llm = FakeStructuredLLM({"intent": "regulation", "reason": "규정", "conditions": {}, "question": "중도상환수수료?"})
    out = analyze("중도상환수수료가 뭐야", None, llm, today=TODAY)
    assert isinstance(out, Analysis) and out.question == "중도상환수수료?"


# ---- get_chat_model ----

def test_get_chat_model_without_key_raises_without_leaking(monkeypatch):
    monkeypatch.delenv("GMS_KEY", raising=False)

    with pytest.raises(LLMKeyMissing) as ei:
        get_chat_model(get_settings())
    assert "GMS_KEY" in str(ei.value)


def test_get_chat_model_picks_model_by_fast_flag(monkeypatch):
    monkeypatch.setenv("GMS_KEY", "TESTKEY-not-real")
    monkeypatch.setenv("CHAT_MODEL", "chat-x")
    monkeypatch.setenv("FAST_MODEL", "fast-y")

    s = get_settings()
    assert get_chat_model(s).model_name == "chat-x"
    assert get_chat_model(s).request_timeout == 30 and get_chat_model(s).max_retries == 1   # 실제 클래스가 받는지
    assert get_chat_model(s, fast=True).model_name == "fast-y"


@pytest.mark.parametrize(("model", "adapter"), [("gpt-test", "ChatOpenAI"), ("claude-test", "ChatAnthropic")])
def test_get_chat_model_passes_timeout_and_retries(monkeypatch, model, adapter):
    import app.agent.llm as llm_mod

    seen = []

    class RecordingChat:
        def __init__(self, **kwargs):
            seen.append(kwargs)

    monkeypatch.setattr(llm_mod, adapter, RecordingChat)
    monkeypatch.setenv("GMS_KEY", "TESTKEY-not-real")
    monkeypatch.setenv("CHAT_MODEL", model)
    monkeypatch.setenv("FAST_MODEL", model)
    monkeypatch.setenv("LLM_TIMEOUT_SEC", "7")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    get_chat_model(get_settings())
    get_chat_model(get_settings(), fast=True)
    assert len(seen) == 2
    assert all(kw["timeout"] == 7 and kw["max_retries"] == 2 for kw in seen)


def test_build_prompt_pending_question_only_when_given():
    q = "월 이자 상한을 계산하려면 자기자금(보유 현금)이 필요해요. 얼마나 있으신가요?"
    p = build_prompt("8천만원", Conditions(gu="마포구"), TODAY, pending_question=q)
    assert f"직전에 사용자에게 한 질문: {q}" in p
    assert "단위 없이 금액만 말했다면 그 질문이 묻는 항목(예: 자기자금)의 값으로 해석" in p
    # 사용자 메시지 블록은 맨 끝에 그대로, 질문 블록과 섞이지 않는다
    assert p.endswith("사용자 메시지:\n8천만원")
    assert p.index("직전에 사용자에게 한 질문") < p.index("사용자 메시지:\n")
    plain = build_prompt("8천만원", Conditions(gu="마포구"), TODAY)
    assert "직전" not in plain and q not in plain
    assert build_prompt("8천만원", None, TODAY, None) == build_prompt("8천만원", None, TODAY)


def test_analyze_passes_pending_question_to_prompt():
    llm = FakeStructuredLLM(Analysis(intent="plan", reason="자기자금 답변"))
    analyze("8천만원", Conditions(gu="마포구"), llm, today=TODAY, pending_question="얼마나 있으신가요?")
    assert "직전에 사용자에게 한 질문: 얼마나 있으신가요?" in llm.prompts[0]
