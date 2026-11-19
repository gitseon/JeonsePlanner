"""작업 계획(규칙 기반). LLM 없이 라운드 번호만으로 이번에 새로 부를 Tool 호출을 정한다.

라운드별 새 호출(앞 라운드와 같은 호출은 넣지 않는다):
  0: search_jeonse_deals(gu, months=3), get_jeonse_loan_products(bank), get_base_rate()
  1: search_jeonse_deals(gu, months=6)                       — 기간 확대
  2: 인접 구마다 search_jeonse_deals(months=6)                 — 지역 확대
  3: get_jeonse_loan_products(insurance)                      — 금융권 확대
  4~: 없음
"""
from dataclasses import dataclass, field

from app.agent.state import Conditions
from app.domain.regions import ADJACENT_GU


@dataclass
class Step:
    tool: str
    args: dict = field(default_factory=dict)       # Tool의 실제 인자 이름(deposit_max_won, area_min …)
    fixed: list[str] = field(default_factory=list)  # args 중 사용자가 말한 조건에서 온 인자 이름


def _search_step(gu: str, months: int, c: Conditions, gu_from_user: bool) -> Step:
    args: dict = {"gu": gu, "months": months}
    fixed: list[str] = ["gu"] if gu_from_user else []
    if c.deposit_max_won is not None:
        args["deposit_max_won"] = c.deposit_max_won
        fixed.append("deposit_max_won")
    if c.area_min_m2 is not None:
        args["area_min"] = c.area_min_m2
        fixed.append("area_min")
    return Step("search_jeonse_deals", args, fixed)


def build_plan(c: Conditions, round: int) -> list[Step]:
    """이 라운드에서 '새로' 부를 호출만 돌려준다(순수 함수 — 캐시를 보지 못한다).

    같은 호출 중복 제거와 지난 라운드 결과 누적(deals·products 합집합)은 실행기(executor)의 몫이다.
    조건이 None이면 그 인자는 넣지 않는다. gu가 없으면 실거래 조회 단계는 만들지 않는다(analyze 단계가 되묻는다).
    """
    steps: list[Step] = []
    if round == 0:
        if c.gu:
            steps.append(_search_step(c.gu, 3, c, True))
        steps.append(Step("get_jeonse_loan_products", {"fin_group": "bank"}))
        steps.append(Step("get_base_rate", {}))
    elif round == 1:
        if c.gu:
            steps.append(_search_step(c.gu, 6, c, True))
    elif round == 2:
        for gu in sorted(ADJACENT_GU.get(c.gu or "", [])):
            steps.append(_search_step(gu, 6, c, False))     # 인접 구는 사용자가 말한 값이 아니다
    elif round == 3:
        steps.append(Step("get_jeonse_loan_products", {"fin_group": "insurance"}))
    return steps
