import pytest

from app.agent.judge import evaluate, max_loan_for_cap, monthly_interest, parse_limit
from app.agent.state import Conditions

FIT_KEYS = {
    "deal_id", "apt_nm", "umd_nm", "area_m2", "deposit_won", "contract_date", "product_id", "company",
    "product_name", "rate_min", "rate_max", "loan_won", "monthly_interest_max_won",
    "monthly_interest_min_won", "limit_known",
}


def deal(deal_id, deposit, apt="래미안", area=59.9):
    return {"deal_id": deal_id, "apt_nm": apt, "umd_nm": "공덕동", "area_m2": area, "floor": 7,
            "deposit_won": deposit, "contract_date": "2026-10-05", "build_year": 2010}


def prod(pid, rate_max=4.8, rate_min=3.5, limit="심사 후 결정", repay="만기일시상환방식", name=None):
    return {"product_id": pid, "company": "테스트은행", "name": name or f"상품{pid}", "repay_type": repay,
            "rate_type": "고정금리", "rate_min": rate_min, "rate_max": rate_max, "limit_text": limit,
            "early_repay_fee": None, "join_way": None}


# ---------- 금액 계산 ----------

def test_interest_and_backcalc():
    assert monthly_interest(220_000_000, 4.8) == 880_000
    assert max_loan_for_cap(1_000_000, 4.8) == 250_000_000


def test_interest_rounds_half_up_at_exact_boundary():
    # 4000원 × 4.35% / 12 = 14.5 → 반올림 15 (float은 14.4999…가 될 수 있다)
    assert monthly_interest(4_000, 4.35) == 15
    assert monthly_interest(116_000, 4.35) == 421    # 420.5
    assert monthly_interest(3_999, 4.35) == 14       # 14.496…


def test_interest_large_loan_has_no_float_drift():
    assert monthly_interest(500_000_000, 4.35) == 1_812_500
    assert monthly_interest(499_999_999, 4.35) == 1_812_500   # 1,812,499.996… → 1,812,500
    assert monthly_interest(1_234_567_890, 3.77) == 3_878_601  # 3,878,600.78…


def test_interest_zero_loan_and_bad_inputs():
    assert monthly_interest(0, 4.8) == 0
    with pytest.raises(ValueError):
        monthly_interest(-1, 4.8)
    for bad in (0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            monthly_interest(100, bad)
        with pytest.raises(ValueError):
            max_loan_for_cap(100, bad)


def test_max_loan_floors_and_is_consistent_with_interest():
    assert max_loan_for_cap(1_000_000, 4.35) == 275_862_068      # 275,862,068.96… → 내림
    loan = max_loan_for_cap(1_000_000, 4.35)
    assert monthly_interest(loan, 4.35) <= 1_000_000
    assert max_loan_for_cap(0, 4.8) == 0
    with pytest.raises(ValueError):
        max_loan_for_cap(-1, 4.8)


# ---------- parse_limit ----------

def test_parse_limit():
    assert parse_limit("임차보증금의 80% 이내, 최대 2억원") == (0.8, 200_000_000)
    assert parse_limit("심사 후 결정") == (None, None)


@pytest.mark.parametrize("text,expected", [
    ("최대 2억5천만원", (None, 250_000_000)),
    ("최대 2억 5천만 원", (None, 250_000_000)),
    ("최대 3억 원", (None, 300_000_000)),
    ("최대 5000만원", (None, 50_000_000)),
    ("한도 5,000만원", (None, 50_000_000)),
    ("최대 1억 2,000만원", (None, 120_000_000)),
    ("최대 1.5억원", (None, 150_000_000)),
    ("임차보증금의 90%", (0.9, None)),
    ("임차보증금의 최대 80%까지", (0.8, None)),
    ("전세보증금의 70.5% 이내", (0.705, None)),
    ("80% 이내", (0.8, None)),
    ("대출한도: 보증금의 80% 이내(최대 3억원)", (0.8, 300_000_000)),
])
def test_parse_limit_variants(text, expected):
    assert parse_limit(text) == expected


@pytest.mark.parametrize("text", [
    "대출금리 연 3%",                      # %가 보증금 한도 맥락이 아니다
    "금리 3% 인하, 심사 후 결정",
    "",
    "최대 80%",                            # 비율이지만 보증금 맥락이 없고 금액 단위도 없다
    "최대 1억 2,000",                       # 단위가 끝까지 안 읽힌다
    "최소 1,000만원 이상",                  # 최대/한도가 아니다
])
def test_parse_limit_unreadable(text):
    assert parse_limit(text) == (None, None)


@pytest.mark.parametrize("text,expected", [
    ("금리 연 3% 이내", (None, None)),
    ("대출금리는 연 3.5% 이하", (None, None)),
    ("우대금리 0.5% 까지", (None, None)),
    ("임차보증금의 80% 이내, 최대 2억원", (0.8, 200_000_000)),
    ("최대 2억원, 금리 연 4% 이내", (None, 200_000_000)),
    ("보증금의 70% 이내 (금리 연 3% 이내)", (0.7, None)),
    ("80% 이내", (0.8, None)),
    ("전세보증금 최대 80%", (0.8, None)),
    ("임차보증금의 80%", (0.8, None)),
    ("보증금의 80% 이내 / 금리 연 3% 이내", (0.8, None)),
    ("금리 보증금의 3% 가산", (None, None)),          # 같은 절에 금리 말이 있으면 보증금 맥락 분기도 막는다
])
def test_parse_limit_rate_is_never_a_deposit_ratio(text, expected):
    assert parse_limit(text) == expected


def test_rate_like_limit_text_is_not_over_limit_in_evaluate():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    fits, excl, _ = evaluate([deal("A", 300_000_000)], [prod("P1", limit="금리 연 3% 이내")], c)
    assert [f["deal_id"] for f in fits] == ["A"]
    assert fits[0]["limit_known"] is False
    assert excl == []


def test_parse_limit_conflicting_values_are_not_guessed():
    assert parse_limit("수도권 최대 3억원, 지방 최대 2억원") == (None, None)
    assert parse_limit("보증금의 80% 이내, 또는 보증금의 70% 이내") == (None, None)


def test_parse_limit_not_a_string():
    assert parse_limit(None) == (None, None)    # type: ignore[arg-type]


# ---------- evaluate ----------

def test_evaluate_fit_overcap_and_unknown_limit():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    deals = [deal("A", 300_000_000), deal("B", 500_000_000)]
    prods = [prod("P1", rate_max=4.8, limit="심사 후 결정")]
    fits, excl, crit = evaluate(deals, prods, c)
    assert [f["deal_id"] for f in fits] == ["A"] and fits[0]["limit_known"] is False
    assert excl[0]["reason_code"] == "OVER_CAP"
    assert crit["max_deposit_won"] == 80_000_000 + 250_000_000


def test_fit_values_and_exact_keys():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    fits, _, _ = evaluate([deal("A", 300_000_000)], [prod("P1", rate_max=4.8, rate_min=3.6)], c)
    f = fits[0]
    assert set(f) == FIT_KEYS
    assert f["loan_won"] == 220_000_000
    assert f["monthly_interest_max_won"] == 880_000
    assert f["monthly_interest_min_won"] == 660_000
    assert (f["product_id"], f["company"], f["product_name"]) == ("P1", "테스트은행", "상품P1")
    assert (f["rate_min"], f["rate_max"]) == (3.6, 4.8)
    assert (f["apt_nm"], f["umd_nm"], f["area_m2"], f["deposit_won"], f["contract_date"]) == \
        ("래미안", "공덕동", 59.9, 300_000_000, "2026-10-05")


def test_own_funds_cover_deposit_no_loan():
    fits, _, _ = evaluate([deal("A", 50_000_000)], [], Conditions(gu="마포구", own_funds_won=80_000_000))
    assert fits[0]["loan_won"] == 0


def test_no_loan_fit_has_no_product_and_never_negative():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    fits, excl, crit = evaluate([deal("A", 80_000_000), deal("B", 50_000_000)], [prod("P1")], c)
    assert excl == []
    assert len(fits) == 2
    for f in fits:
        assert set(f) == FIT_KEYS
        assert f["loan_won"] == 0
        assert f["monthly_interest_max_won"] == 0 and f["monthly_interest_min_won"] == 0
        assert f["product_id"] is None and f["company"] is None and f["product_name"] is None
        assert f["rate_min"] is None and f["rate_max"] is None
        assert f["limit_known"] is True
    assert crit["max_deposit_won"] == 80_000_000 + 250_000_000


def test_no_amount_is_ever_negative():
    c = Conditions(gu="마포구", own_funds_won=900_000_000, monthly_cap_won=500_000)
    fits, _, crit = evaluate([deal("A", 300_000_000), deal("B", 1_000_000_000)], [prod("P1")], c)
    for f in fits:
        assert f["loan_won"] >= 0 and f["monthly_interest_max_won"] >= 0
    assert {f["deal_id"]: f["loan_won"] for f in fits} == {"A": 0, "B": 100_000_000}
    assert crit["max_loan_at_best_rate_won"] >= 0


def test_loan_zero_sorts_first():
    c = Conditions(gu="마포구", own_funds_won=100_000_000)
    fits, _, _ = evaluate([deal("B", 200_000_000), deal("A", 90_000_000)], [prod("P1")], c)
    assert [f["deal_id"] for f in fits] == ["A", "B"]


def test_installment_product_excluded_no_term():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    prods = [prod("P1", repay="분할상환방식", name="분할상품")]
    fits, excl, crit = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits == []
    assert [e["reason_code"] for e in excl] == ["NO_TERM", "NO_TERM"]    # 매물 1건(요약) + 상품 1건
    assert excl[0]["target"] == "래미안 59.9㎡ 보증금 3억 원"
    assert excl[1]["target"] == "분할상품"
    assert crit["max_loan_at_best_rate_won"] is None and crit["max_deposit_won"] is None


def test_installment_excluded_once_per_product_not_per_deal():
    c = Conditions(gu="마포구", own_funds_won=10_000_000)
    deals = [deal("A", 300_000_000), deal("B", 310_000_000)]
    prods = [prod("P1", repay="분할상환방식", name="분할상품"), prod("P2", rate_max=5.0)]
    fits, excl, _ = evaluate(deals, prods, c)
    assert [f["product_id"] for f in fits] == ["P2", "P2"]
    assert [e["target"] for e in excl] == ["분할상품"]


def test_installment_does_not_hide_a_term_product():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    prods = [prod("P1", rate_max=3.0, repay="분할상환방식"), prod("P2", rate_max=4.8)]
    fits, _, crit = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits[0]["product_id"] == "P2"
    assert crit["max_loan_at_best_rate_won"] == 250_000_000      # 분할 상품 금리(3.0)는 기준이 아니다


def test_repay_type_filter_drops_other_type_silently():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, repay_type="만기일시상환")
    prods = [prod("P1", rate_max=3.0, repay="분할상환방식", name="분할상품"), prod("P2", rate_max=4.8)]
    fits, excl, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits[0]["product_id"] == "P2"
    assert excl == []


def test_repay_type_installment_requested_is_no_term():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, repay_type="분할상환")
    prods = [prod("P1", repay="분할상환방식", name="분할상품"), prod("P2", repay="만기일시상환방식")]
    fits, excl, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits == []
    assert [e["reason_code"] for e in excl] == ["NO_TERM", "NO_TERM"]
    assert excl[1]["target"] == "분할상품"


def test_over_limit_ratio():
    # loan 2.6억(보증금 3억, 자기자금 4천만), 한도 보증금의 80% = 2.4억 → OVER_LIMIT
    c = Conditions(gu="마포구", own_funds_won=40_000_000)
    prods = [prod("P1", limit="임차보증금의 80% 이내")]
    fits, excl, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits == []
    assert excl[0]["reason_code"] == "OVER_LIMIT"
    assert excl[0]["target"] == "래미안 59.9㎡ 보증금 3억 원"


def test_ratio_limit_boundary_is_inclusive():
    c = Conditions(gu="마포구", own_funds_won=60_000_000)     # loan 2.4억 == 3억 × 0.8
    fits, excl, _ = evaluate([deal("A", 300_000_000)], [prod("P1", limit="임차보증금의 80% 이내")], c)
    assert [f["deal_id"] for f in fits] == ["A"] and fits[0]["limit_known"] is True
    assert excl == []


def test_over_limit_max_amount():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)     # loan 2.2억 > 최대 2억
    fits, excl, _ = evaluate([deal("A", 300_000_000)], [prod("P1", limit="최대 2억원")], c)
    assert fits == [] and excl[0]["reason_code"] == "OVER_LIMIT"


def test_limit_failure_falls_back_to_other_product_that_passes():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    prods = [prod("P1", rate_max=3.0, limit="최대 1억원"), prod("P2", rate_max=4.8, limit="최대 3억원")]
    fits, excl, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits[0]["product_id"] == "P2" and fits[0]["limit_known"] is True
    assert excl == []


def test_own_funds_missing_assumed_zero():
    fits, _, crit = evaluate([deal("A", 300_000_000)], [prod("P1")], Conditions(gu="마포구"))
    assert fits[0]["loan_won"] == 300_000_000
    assert crit["own_funds_assumed_zero"] is True
    assert crit["own_funds_won"] is None


def test_best_product_per_deal_lowest_interest_then_rate_then_id():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    prods = [prod("P3", rate_max=4.0), prod("P1", rate_max=4.5), prod("P2", rate_max=4.0)]
    fits, _, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert len(fits) == 1
    assert fits[0]["product_id"] == "P2"        # 같은 금리 → product_id 순


def test_tie_on_interest_prefers_lower_rate_max():
    # 대출 12원: 월 이자가 4.0%/4.4% 모두 반올림으로 0원 → 낮은 금리 우선
    c = Conditions(gu="마포구", own_funds_won=88)
    prods = [prod("P1", rate_max=4.4), prod("P2", rate_max=4.0)]
    fits, _, _ = evaluate([deal("A", 100)], prods, c)
    assert fits[0]["monthly_interest_max_won"] == 0
    assert fits[0]["product_id"] == "P2"


def test_fits_sorted_by_interest_and_capped_at_five():
    c = Conditions(gu="마포구", own_funds_won=1)
    deals = [deal(f"D{i}", 100_000_000 * (8 - i)) for i in range(7)]       # D0 비쌈 ... D6 쌈
    fits, _, _ = evaluate(deals, [prod("P1")], c)
    assert [f["deal_id"] for f in fits] == ["D6", "D5", "D4", "D3", "D2"]
    interests = [f["monthly_interest_max_won"] for f in fits]
    assert interests == sorted(interests)


def test_duplicate_inputs_are_deduped():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    deals = [deal("A", 300_000_000), deal("A", 300_000_000), deal("B", 500_000_000), deal("B", 500_000_000)]
    inst = prod("P2", repay="분할상환방식", name="분할")
    prods = [prod("P1"), prod("P1"), inst, dict(inst)]
    fits, excl, _ = evaluate(deals, prods, c)
    assert [f["deal_id"] for f in fits] == ["A"]
    assert len(excl) == len({(e["target"], e["reason_code"]) for e in excl})
    assert sum(1 for e in excl if e["target"] == "분할") == 1
    assert sum(1 for e in excl if e["reason_code"] == "OVER_CAP") == 1


def test_no_products_at_all_gives_no_product():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    fits, excl, crit = evaluate([deal("A", 300_000_000)], [], c)
    assert fits == []
    assert [e["reason_code"] for e in excl] == ["NO_PRODUCT"]
    assert crit["max_loan_at_best_rate_won"] is None


def test_no_deals_returns_criteria_only():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    fits, excl, crit = evaluate([], [prod("P1")], c)
    assert fits == [] and excl == []
    assert crit["max_deposit_won"] == 330_000_000


def test_excluded_reason_is_most_common_failure_ties_prefer_over_cap():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    # P1: 한도 초과, P2: 월 부담 초과 → 1:1 동률 → OVER_CAP 우선
    prods = [prod("P1", rate_max=3.0, limit="최대 1억원"), prod("P2", rate_max=9.0)]
    fits, excl, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert fits == []
    assert [e["reason_code"] for e in excl] == ["OVER_CAP"]
    # 한도 초과 2 : 월 부담 초과 1 → OVER_LIMIT
    prods = [prod("P1", rate_max=3.0, limit="최대 1억원"), prod("P3", rate_max=3.1, limit="최대 1억원"),
             prod("P2", rate_max=9.0)]
    _, excl, _ = evaluate([deal("A", 300_000_000)], prods, c)
    assert [e["reason_code"] for e in excl] == ["OVER_LIMIT"]


def test_excluded_is_capped_at_20_and_deduped():
    c = Conditions(gu="마포구", own_funds_won=1_000_000, monthly_cap_won=100_000)
    deals = [deal(f"D{i}", 300_000_000 + i, apt=f"아파트{i}") for i in range(30)]
    _, excl, _ = evaluate(deals, [prod("P1")], c)
    assert len(excl) == 20
    assert all(e["reason_code"] == "OVER_CAP" for e in excl)
    assert len({e["target"] for e in excl}) == 20
    assert set(excl[0]) == {"target", "reason_code", "reason"} and excl[0]["reason"]


def test_missing_rate_product_is_no_rate_and_not_a_candidate():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    bad = prod("P0", rate_max=None, name="금리없음")
    fits, excl, _ = evaluate([deal("A", 300_000_000)], [bad, prod("P1")], c)
    assert fits[0]["product_id"] == "P1"
    assert [(e["target"], e["reason_code"]) for e in excl] == [("금리없음", "NO_RATE")]


def test_criteria_values():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=1_000_000)
    prods = [prod("P1", rate_max=4.8), prod("P2", rate_max=4.0), prod("P3", rate_max=2.0, repay="분할상환방식")]
    _, _, crit = evaluate([deal("A", 300_000_000)], prods, c)
    assert crit == {
        "rate_basis": "공시 최고 금리",
        "own_funds_won": 80_000_000,
        "monthly_cap_won": 1_000_000,
        "max_loan_at_best_rate_won": 300_000_000,        # 1,000,000 × 12 / 0.04
        "max_deposit_won": 380_000_000,
        "own_funds_assumed_zero": False,
    }


def test_criteria_none_without_cap():
    c = Conditions(gu="마포구", own_funds_won=80_000_000)
    _, _, crit = evaluate([deal("A", 300_000_000)], [prod("P1")], c)
    assert crit["monthly_cap_won"] is None
    assert crit["max_loan_at_best_rate_won"] is None and crit["max_deposit_won"] is None


def test_criteria_without_own_funds_uses_zero_base():
    c = Conditions(gu="마포구", monthly_cap_won=1_000_000)
    _, _, crit = evaluate([deal("A", 200_000_000)], [prod("P1")], c)
    assert crit["own_funds_assumed_zero"] is True
    assert crit["max_deposit_won"] == 250_000_000


def test_cap_boundary_inclusive():
    c = Conditions(gu="마포구", own_funds_won=80_000_000, monthly_cap_won=880_000)   # 월 이자 정확히 88만
    fits, excl, _ = evaluate([deal("A", 300_000_000)], [prod("P1", rate_max=4.8)], c)
    assert [f["deal_id"] for f in fits] == ["A"] and excl == []
