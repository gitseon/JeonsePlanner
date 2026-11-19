"""답변 조합(compose_answer)·사용법 안내(usage_reply)·턴 요약(summarize_turn). 순수 함수 단위 테스트."""
from types import SimpleNamespace

from app.agent.respond import (DISCLAIMER, FALLBACK_USAGE, compose_answer, summarize_turn, usage_reply)

FIXED_DISCLAIMER = ("이 결과는 공개된 실거래·금융상품 공시 정보로 계산한 참고 자료입니다. 실제 대출 가능 여부와 금리·한도는 "
                    "금융회사 심사에 따라 달라지며, 금융 전문가의 상담을 대신하지 않습니다.")

COND = {"gu": "마포구", "area_min_m2": None, "apt_nm": None, "repay_type": None,
        "deposit_max_won": 300_000_000, "own_funds_won": 80_000_000, "monthly_cap_won": 1_000_000}


def fit(**over):
    row = {"deal_id": "d1", "apt_nm": "공덕자이", "umd_nm": "공덕동", "area_m2": 84.9, "deposit_won": 300_000_000,
           "contract_date": "2026-10-15", "product_id": "P1", "company": "우리은행", "product_name": "우리전세론",
           "rate_min": 3.5, "rate_max": 4.8, "loan_won": 220_000_000, "monthly_interest_max_won": 880_000,
           "monthly_interest_min_won": 641_667, "limit_known": True}
    row.update(over)
    return row


def criteria(max_deposit=330_000_000):
    return {"rate_basis": "공시 최고 금리", "own_funds_won": 80_000_000, "monthly_cap_won": 1_000_000,
            "max_loan_at_best_rate_won": 250_000_000, "max_deposit_won": max_deposit, "own_funds_assumed_zero": False}


def state(**over):
    s = {"intent": "plan", "conditions": COND, "missing": [], "fits": [fit()], "excluded": [],
         "criteria": criteria(), "base_rate": None, "evidence": [], "data_notes": [], "tool_errors": [],
         "stop_reason": None, "replan_round": 0, "reply_text": None}
    s.update(over)
    return s


def test_disclaimer_is_exact_fixed_text():
    assert DISCLAIMER == FIXED_DISCLAIMER


def test_answer_keys_and_recommendation_line():
    a = compose_answer(state())
    assert set(a) == {"text", "recommendations", "excluded", "criteria", "base_rate", "evidence", "data_notes",
                      "clarify", "clarify_questions", "stop_reason", "error_notice", "tool_errors", "disclaimer", "sources"}
    assert a["disclaimer"] == FIXED_DISCLAIMER and a["sources"] == []
    assert ("1. 공덕자이 84.9㎡(공덕동) 최근 전세 3억 원(2026-10-15 계약) — 우리은행 우리전세론, 대출 2억 2,000만 원, "
            "월 이자 최대 88만 원(최고 금리 4.8%)") in a["text"]
    assert a["recommendations"] == [fit()] and a["clarify"] == [] and a["clarify_questions"] == []


def test_limit_unknown_line_and_no_max_deposit_sentence():
    a = compose_answer(state(fits=[fit(limit_known=False)], criteria=criteria(max_deposit=None)))
    assert "월 이자 최대 88만 원(최고 금리 4.8%), 한도는 확인되지 않아 금융회사 심사가 필요합니다" in a["text"]
    assert "공시 최고 금리 기준으로 계산했고 개인 금리는 심사에 따라 달라집니다." in a["text"]
    assert "월 이자 상한 기준으로는" not in a["text"]


def test_data_notes_and_base_rate_in_text():
    note = "최근 3개월 실거래 기준(현재 매물 아님), 계약월 202609~202611."
    a = compose_answer(state(data_notes=[note], base_rate={"month": "2026-10", "rate": 2.5, "changed_recently": True}))
    assert a["data_notes"] == [note]
    assert note in a["text"]
    assert "참고로 한국은행 기준금리는 2.50%(2026-10 기준)이며 최근 3개월 사이 변동이 있었습니다." in a["text"]


def test_replan_limit_text_without_max_deposit():
    a = compose_answer(state(fits=[], stop_reason="REPLAN_LIMIT", replan_round=2, criteria=criteria(max_deposit=None)))
    assert a["text"].startswith("조건에 맞는 전세 후보를 찾지 못했습니다(재계획 2회).")
    assert "월 이자 상한 기준으로는" not in a["text"]
    assert "상한이나 자기자금, 지역을 조정해 볼까요?" in a["text"]


def test_tool_unavailable_notice_names_tool_not_key():
    a = compose_answer(state(fits=[], criteria={}, stop_reason="TOOL_UNAVAILABLE",
                             tool_errors=[{"tool": "get_jeonse_loan_products", "code": "INVALID_KEY"},
                                          {"tool": "get_base_rate", "code": "UPSTREAM_ERROR"}]))
    assert a["error_notice"].startswith("외부 데이터 API 키가 설정되지 않았거나")
    assert a["text"].startswith("전세자금대출 상품 정보를 가져오지 못해 계획을 세우지 못했습니다.")
    assert "KEY" not in a["text"] and a["recommendations"] == []


def test_other_intent_has_no_disclaimer_and_uses_reply():
    a = compose_answer(state(intent="other", fits=[], criteria={}, reply_text="사용법 안내"))
    assert a["disclaimer"] is None and a["text"] == "사용법 안내"
    assert compose_answer(state(intent="other", fits=[], criteria={}))["text"] == FALLBACK_USAGE


def test_usage_reply_caps_and_falls_back():
    class LLM:
        def __init__(self, content=None, error=None):
            self.content, self.error, self.prompt = content, error, None

        def invoke(self, prompt):
            self.prompt = prompt
            if self.error:
                raise self.error
            return SimpleNamespace(content=self.content)

    assert usage_reply(LLM(content="  안녕하세요  "), "hi") == "안녕하세요"
    assert len(usage_reply(LLM(content="가" * 400), "hi")) == 300
    assert usage_reply(LLM(error=TimeoutError("x")), "hi") == FALLBACK_USAGE
    assert usage_reply(LLM(content=""), "hi") == FALLBACK_USAGE
    assert usage_reply(LLM(content=None), "hi") == FALLBACK_USAGE


def test_summarize_turn_clarify_and_other():
    s = state(fits=[], missing=["own_funds_won"], conditions={**COND, "own_funds_won": None})
    assert summarize_turn(s) == ("의도 plan; 조건 gu=마포구, deposit_max_won=300000000, monthly_cap_won=1000000; "
                                 "추가 정보 요청 own_funds_won")
    assert summarize_turn(state(intent="other", conditions={}, fits=[])) == "의도 other; 조건 없음"
    s2 = state(fits=[], stop_reason="REPLAN_LIMIT")
    assert summarize_turn(s2).endswith("; 적합 0건; 중단 REPLAN_LIMIT")


# ---------- 규정 답변(rag) 조합 ----------

def test_cited_numbers_uses_reglens_pattern():
    from app.agent.respond import CITE_PATTERN, cited_numbers

    assert CITE_PATTERN.pattern == r"\[근거\s*([\d,\s]+)\]"
    assert cited_numbers("a [근거 1] b [근거2, 3] c [근거 4,5 ,6] [근거] [근거 x] 근거 7") == {1, 2, 3, 4, 5, 6}
    assert cited_numbers("") == set() and cited_numbers(None) == set()


def test_strip_dangling_keeps_valid_numbers_in_group():
    from app.agent.respond import strip_dangling

    assert strip_dangling("가 [근거 1, 5, 2] 나", {1, 2}) == "가 [근거 1, 2] 나"
    assert strip_dangling("가 [근거 5] 나. 다 [근거 6].", {1}) == "가 나. 다."
    assert strip_dangling("가 [근거 1]", {1}) == "가 [근거 1]"
    assert strip_dangling("가 [근거 0] [근거 99999999999999999999]", {1}) == "가"


def test_compose_regulation_answer_carries_sources_notice_and_disclaimer():
    cited = [{"number": 2, "source_type": "법령 본문", "title": "T", "url": "https://www.law.go.kr/x", "articles": "제1조"}]
    a = compose_answer({"intent": "regulation", "reply_text": "답 [근거 2]", "sources": cited,
                        "rag_notice": "안내"})
    assert a["text"] == "답 [근거 2]" and a["sources"] == cited and a["error_notice"] == "안내"
    assert a["disclaimer"] == FIXED_DISCLAIMER and a["recommendations"] == []
    assert compose_answer({"intent": "regulation"})["text"] == "규정 답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요."


def test_other_intents_have_empty_sources():
    assert compose_answer({"intent": "other", "reply_text": "x", "sources": [{"number": 1}]})["sources"] == []
    assert compose_answer({"intent": "plan", "missing": ["gu"], "sources": [{"number": 1}]})["sources"] == []
    assert compose_answer({"intent": "plan", "missing": ["gu"]})["error_notice"] is None
