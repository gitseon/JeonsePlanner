from app.agent.planning import Step, build_plan
from app.agent.state import Conditions
from app.domain.regions import ADJACENT_GU


def test_plan_rounds():
    c = Conditions(gu="마포구", deposit_max_won=300_000_000)
    assert [s.tool for s in build_plan(c, 0)] == ["search_jeonse_deals", "get_jeonse_loan_products", "get_base_rate"]
    assert build_plan(c, 1)[0].args["months"] == 6
    assert {s.args["gu"] for s in build_plan(c, 2)} == set(ADJACENT_GU["마포구"])
    assert build_plan(c, 3)[-1].args == {"fin_group": "insurance"}
    assert "deposit_max_won" in build_plan(c, 0)[0].fixed


def test_round0_exact_steps_and_tool_arg_names():
    c = Conditions(gu="마포구", deposit_max_won=300_000_000, area_min_m2=59.0)
    search, products, rate = build_plan(c, 0)
    assert search == Step(
        tool="search_jeonse_deals",
        args={"gu": "마포구", "months": 3, "deposit_max_won": 300_000_000, "area_min": 59.0},
        fixed=["gu", "deposit_max_won", "area_min"],
    )
    assert products == Step(tool="get_jeonse_loan_products", args={"fin_group": "bank"}, fixed=[])
    assert rate == Step(tool="get_base_rate", args={}, fixed=[])


def test_none_conditions_are_not_passed():
    search = build_plan(Conditions(gu="마포구"), 0)[0]
    assert search.args == {"gu": "마포구", "months": 3}
    assert search.fixed == ["gu"]


def test_round1_only_widens_months():
    c = Conditions(gu="마포구", deposit_max_won=300_000_000, area_min_m2=59.0)
    steps = build_plan(c, 1)
    assert len(steps) == 1
    assert steps[0].tool == "search_jeonse_deals"
    assert steps[0].args == {"gu": "마포구", "months": 6, "deposit_max_won": 300_000_000, "area_min": 59.0}
    assert steps[0].fixed == ["gu", "deposit_max_won", "area_min"]


def test_round2_one_search_per_adjacent_gu_sorted_and_gu_not_fixed():
    c = Conditions(gu="마포구", deposit_max_won=300_000_000)
    steps = build_plan(c, 2)
    assert [s.args["gu"] for s in steps] == sorted(ADJACENT_GU["마포구"])
    assert len(steps) == len(ADJACENT_GU["마포구"])
    for s in steps:
        assert s.tool == "search_jeonse_deals"
        assert s.args["months"] == 6
        assert s.args["deposit_max_won"] == 300_000_000
        assert "area_min" not in s.args
        assert s.fixed == ["deposit_max_won"]    # 인접 구는 사용자가 말한 값이 아니다


def test_round3_only_insurance_products():
    steps = build_plan(Conditions(gu="마포구"), 3)
    assert steps == [Step(tool="get_jeonse_loan_products", args={"fin_group": "insurance"}, fixed=[])]


def test_round4_and_beyond_empty():
    c = Conditions(gu="마포구")
    assert build_plan(c, 4) == []
    assert build_plan(c, 9) == []


def test_no_gu_means_no_search_steps():
    c = Conditions()
    assert [s.tool for s in build_plan(c, 0)] == ["get_jeonse_loan_products", "get_base_rate"]
    assert build_plan(c, 1) == []
    assert build_plan(c, 2) == []


def test_unknown_gu_has_no_adjacent_searches():
    assert build_plan(Conditions(gu="판교구"), 2) == []


def test_plan_is_deterministic_and_does_not_share_args():
    c = Conditions(gu="마포구")
    a, b = build_plan(c, 0), build_plan(c, 0)
    assert a == b
    a[0].args["months"] = 99
    assert build_plan(c, 0)[0].args["months"] == 3
