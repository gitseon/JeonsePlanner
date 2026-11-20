"""금융감독원 응답에서 확인한 한도 표기 유형의 계산을 검증한다.

기대값은 문구마다 손으로 계산했다(코드 출력에서 베끼지 않았다). 억=1e8, 천만=1e7, 백만=1e6, 만=1e4.
읽을 수 없는 문구는 (None, None)으로 남아야 한다 — 한도를 지어내지 않는다.
"""
import pytest

from app.agent.judge import evaluate, parse_limit
from app.agent.state import Conditions
from tests.test_judge import deal, prod

M = 1_000_000

# 원본 데이터를 보관하지 않고 한도 표기 예문을 직접 구성한다.
LIMIT_EXAMPLES = {
    "- 최대:444백만원": (None, 444 * M),
    "- 최대:500백만원": (None, 500 * M),
    "200백만원": (None, 200 * M),
    "220백만원": (None, 220 * M),
    "2억원": (None, 200 * M),
    "4.44억원": (None, 444 * M),                    # 4.44 × 1억
    "400백만원": (None, 400 * M),
    "440백만원": (None, 440 * M),
    "444백만원": (None, 444 * M),
    "4억 44백만원": (None, 444 * M),                # 4억 + 44백만 = 400M + 44M
    "4억원": (None, 400 * M),
    "500백만원": (None, 500 * M),
    "5억원": (None, 500 * M),
    "임차보증금의 80% 범위내 최고 444백만원": (0.8, 444 * M),
    "임차보증금의 80%범위내": (0.8, None),           # 금액은 없다
    "보증기관이 발급한 보증서의 한도에 따름": (None, None),
    "최대 2.2억원": (None, 220 * M),
    "최대 4.44억원": (None, 444 * M),
    "최대 4.5억원": (None, 450 * M),
    "최대 444백만원": (None, 444 * M),
    "최대 4억 4,000만원": (None, 440 * M),          # 4억 + 4,000만 = 400M + 40M
    "최대 4억원": (None, 400 * M),
    "최대 500백만원": (None, 500 * M),
    "최대 5억원": (None, 500 * M),
    "최대4.44억원": (None, 444 * M),
    "최대400백만원": (None, 400 * M),
    "최대444백만원": (None, 444 * M),
    "최대4억원": (None, 400 * M),
    "최대500백만원": (None, 500 * M),
    "최대5억원": (None, 500 * M),
    "최저 5백만원, 최고 5억원 이내": (None, 500 * M),   # 최저는 하한이라 읽지 않는다
}


@pytest.mark.parametrize("text,expected", sorted(LIMIT_EXAMPLES.items()))
def test_limit_text_formats(text, expected):
    assert parse_limit(text) == expected


@pytest.mark.parametrize("text", [
    "금리 연 3% 이내",                      # 금리는 한도가 아니다
    "대출금리 연 3.5%",
    "최저 5백만원",                          # 최저는 하한
    "최저 3억원",
    "대출 수수료 2억원",                     # 수수료 문장 속 금액
    "최대 2억원, 최대 3억원",                # 서로 다른 값 → 추측하지 않는다
    "1억원 또는 2억원",                      # 절 전체가 하나의 금액이 아니다
    "심사 후 결정",
    "abc",
    "",
])
def test_unreadable_or_ambiguous_texts_stay_unknown(text):
    assert parse_limit(text) == (None, None)


def test_non_string_input_is_unknown():
    assert parse_limit(None) == (None, None)
    assert parse_limit(300) == (None, None)


@pytest.mark.parametrize("text,expected", [
    ("한도 2억원", (None, 200 * M)),
    ("최대 3억, 보증금의 80% 이내", (0.8, 300 * M)),     # 쉼표 앞 금액도 읽는다
    ("5억원 이내", (None, 500 * M)),
    ("최대 2억5천만원", (None, 250 * M)),
    ("최대 1억 2,000만원", (None, 120 * M)),
    ("5,000만원", (None, 50 * M)),
])
def test_other_amount_forms(text, expected):
    assert parse_limit(text) == expected


def test_a_product_whose_limit_is_below_the_loan_is_not_offered():
    """한도 '2억원'인 상품은 필요 대출액 2.5억원에 맞지 않아 빠지고, 한도 '5억원'인 상품이 남는다."""
    conditions = Conditions(gu="마포구", own_funds_won=50_000_000, monthly_cap_won=1_000_000)   # 보증금 3억 - 5천만 = 2.5억
    fits, excluded, _ = evaluate([deal("A", 300_000_000)],
                                 [prod("SMALL", limit="2억원", rate_max=4.0), prod("BIG", limit="5억원", rate_max=4.5)],
                                 conditions)
    assert [f["product_id"] for f in fits] == ["BIG"] and fits[0]["limit_known"] is True
    assert fits[0]["loan_won"] == 250 * M


def test_only_a_small_real_limit_gives_over_limit():
    conditions = Conditions(gu="마포구", own_funds_won=50_000_000, monthly_cap_won=1_000_000)
    fits, excluded, _ = evaluate([deal("A", 300_000_000)], [prod("SMALL", limit="2억원", rate_max=4.0)], conditions)
    assert fits == []
    assert [e["reason_code"] for e in excluded] == ["OVER_LIMIT"]
