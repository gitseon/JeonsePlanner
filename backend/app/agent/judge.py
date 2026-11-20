"""대출 제약 판단(순수 규칙). 금액은 원 단위 int, 계산은 Fraction/Decimal로 정확히 한다(float 곱셈 금지).

판단 기준은 금융감독원 공시 '최고 금리'이며 개인별 금리·한도는 계산하지 않는다.
월 이자 판단은 만기일시상환 상품만 한다(API가 분할상환 기간을 주지 않는다).
"""
import math
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from app.agent.state import Conditions
from app.domain.money import format_won

MAX_FITS = 5
MAX_EXCLUDED = 20
_CODE_ORDER = ["OVER_CAP", "OVER_LIMIT", "NO_TERM", "NO_PRODUCT"]    # 동률일 때 우선순위


# ---------- 금액 계산 ----------

def _rate_fraction(annual_rate_pct: float) -> Fraction:
    """금리(%)를 정확한 분수로. str()로 만든 Decimal을 거치므로 4.35가 4.3499…가 되지 않는다."""
    try:
        r = Fraction(Decimal(str(annual_rate_pct)))
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise ValueError(f"금리를 읽을 수 없습니다: {annual_rate_pct!r}") from None
    if r <= 0:
        raise ValueError(f"금리는 0보다 커야 합니다: {annual_rate_pct!r}")
    return r


def monthly_interest(loan_won: int, annual_rate_pct: float) -> int:
    """월 이자 = 대출금 × 연 금리(%) / 100 / 12 를 원 단위로 반올림(0.5는 올림)."""
    r = _rate_fraction(annual_rate_pct)
    if loan_won < 0:
        raise ValueError("대출금은 음수일 수 없습니다.")
    exact = Fraction(loan_won) * r / 1200
    return math.floor(exact + Fraction(1, 2))


def max_loan_for_cap(monthly_cap_won: int, annual_rate_pct: float) -> int:
    """월 이자 상한으로 감당 가능한 최대 대출금 = floor(상한 × 12 / (금리/100))."""
    r = _rate_fraction(annual_rate_pct)
    if monthly_cap_won < 0:
        raise ValueError("월 상한은 음수일 수 없습니다.")
    return math.floor(Fraction(monthly_cap_won) * 1200 / r)


# ---------- 한도 문구 읽기 ----------

_NUM = r"\d[\d,]*(?:\.\d+)?"
# 비율은 보증금 한도 맥락일 때만 읽는다("대출금리 연 3%"는 한도가 아니다)
_RATIO_AFTER_DEPOSIT = re.compile(rf"보증금(?:액)?\s*(?:의|대비)?\s*(?:최대\s*)?({_NUM})\s*%")
_RATIO_BEFORE_LIMIT = re.compile(rf"({_NUM})\s*%\s*(?:이내|이하|까지)")
# 한 절(clause) 안에 금리 관련 말이 있으면 그 절의 %는 금리이지 한도 비율이 아니다("금리 연 3% 이내")
# 절 경계: 쉼표·마침표(숫자 사이의 것은 제외)·; · / 줄바꿈·괄호
_CLAUSE_SPLIT = re.compile(r"(?<!\d)[,.]|[,.](?!\d)|[;·/\n()（）]")
_RATE_WORDS = re.compile(r"금리|이율|이자|수수료|가산|인하|우대|연\s*\d")
# 금액: 억·천만·백만·만의 조합. "4억 44백만원"(=4억+44백만)·"2억5천만원"·"1억 2,000만원"·"4.44억원"을 읽는다.
_AMOUNT = (rf"(?:(?P<eok>{_NUM})\s*억)?\s*(?:(?P<cheon>{_NUM})\s*천\s*만)?\s*"
           rf"(?:(?P<baek>{_NUM})\s*백\s*만)?\s*(?:(?P<man>{_NUM})\s*만)?")
_UNIT_WON = (("eok", 100_000_000), ("cheon", 10_000_000), ("baek", 1_000_000), ("man", 10_000))
# '최대/최고/한도' 뒤의 금액은 상한이다. '최저'는 하한이므로 일부러 읽지 않는다.
_MAX_AMOUNT = re.compile(
    rf"(?:최대|최고|한도)\s*(?:금액)?\s*[:：]?\s*(?:는|은)?\s*(?:약\s*)?{_AMOUNT}(?![\d.,]|\s*\d)"
)
# 절 전체가 금액뿐이면("2억원", "440백만원", "5억원 이내") 그 금액이 상한이다. 다른 말이 섞이면 읽지 않는다.
_BARE_AMOUNT = re.compile(rf"[-–•\s:：]*(?:약\s*)?{_AMOUNT}\s*원?\s*(?:이내|이하|까지)?\s*")


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def _amount_won(m: re.Match) -> int | None:
    """금액 정규식 매치를 원 단위 정수로. 아무 단위도 없거나 정수 원이 아니면 None."""
    parts = [(m.group(name), unit) for name, unit in _UNIT_WON if m.group(name)]
    if not parts:
        return None
    won = sum(_dec(num) * unit for num, unit in parts)
    return int(won) if won > 0 and won == won.to_integral_value() else None


def parse_limit(limit_text: str) -> tuple[float | None, int | None]:
    """한도 문구에서 (보증금 대비 비율, 최대 금액 원)을 읽는다. 확실히 읽히지 않는 값은 None.

    '임차보증금의 80% 이내, 최대 2억원' → (0.8, 200_000_000). 서로 다른 값이 여러 개면 추측하지 않고 None.
    금리·수수료 같은 말이 있는 절은 읽지 않고, '최저 N원'은 하한이라 읽지 않는다.
    """
    if not isinstance(limit_text, str):
        return None, None

    ratios: set[Decimal] = set()
    amounts: set[int] = set()
    for clause in _CLAUSE_SPLIT.split(limit_text):
        if _RATE_WORDS.search(clause):
            continue
        for rx in (_RATIO_AFTER_DEPOSIT, _RATIO_BEFORE_LIMIT):
            for m in rx.finditer(clause):
                pct = _dec(m.group(1))
                if 0 < pct <= 100:
                    ratios.add(pct)
        found = [_amount_won(m) for m in _MAX_AMOUNT.finditer(clause)]
        bare = _BARE_AMOUNT.fullmatch(clause)
        if bare:
            found.append(_amount_won(bare))
        amounts.update(won for won in found if won is not None)
    ratio = float(next(iter(ratios)) / 100) if len(ratios) == 1 else None
    max_won = next(iter(amounts)) if len(amounts) == 1 else None
    return ratio, max_won


# ---------- 판정 ----------

def _dedupe(rows: list[dict], key: str) -> list[dict]:
    seen: set = set()
    out = []
    for r in rows:
        k = r.get(key)
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def _is_term_type(product: dict) -> bool:
    return "만기일시" in (product.get("repay_type") or "")


def _valid_rate(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _deal_target(d: dict) -> str:
    area = d.get("area_m2")
    area_text = f" {area:g}㎡" if isinstance(area, (int, float)) and not isinstance(area, bool) else ""
    return f"{d.get('apt_nm')}{area_text} 보증금 {format_won(d['deposit_won'])}"


def _pick_code(codes: list[str]) -> str:
    counts = Counter(codes)
    return min(counts, key=lambda k: (-counts[k], _CODE_ORDER.index(k)))


def _fit_row(d: dict, loan: int, p: dict | None, interest_max: int, interest_min: int | None, limit_known: bool) -> dict:
    return {
        "deal_id": d.get("deal_id"), "apt_nm": d.get("apt_nm"), "umd_nm": d.get("umd_nm"),
        "area_m2": d.get("area_m2"), "deposit_won": d["deposit_won"], "contract_date": d.get("contract_date"),
        "product_id": p["product_id"] if p else None,
        "company": p.get("company") if p else None,
        "product_name": p.get("name") if p else None,
        "rate_min": p.get("rate_min") if p else None,
        "rate_max": p["rate_max"] if p else None,
        "loan_won": loan,
        "monthly_interest_max_won": interest_max,
        "monthly_interest_min_won": interest_min,
        "limit_known": limit_known,
    }


def evaluate(deals: list[dict], products: list[dict], c: Conditions) -> tuple[list[dict], list[dict], dict]:
    """지금까지 모은 매물·상품 전체(합집합)를 (fits, excluded, criteria)로 판정한다.

    deal_id/product_id 중복은 스스로 제거한다. 대출 필요액 = max(0, 보증금 - 자기자금); 자기자금이 없으면 0으로
    가정(criteria.own_funds_assumed_zero). 매물에서 대출 필요액이 0이면 상품 없이 '대출 불필요' fit.
    매물이 어떤 상품과도 맞지 않으면 excluded에 상품별 실패 사유 중 가장 흔한 것(동률이면
    OVER_CAP > OVER_LIMIT > NO_TERM > NO_PRODUCT)을 남긴다. 월 이자 판단이 가능한(만기일시) 상품이 하나라도 있으면
    그 상품들의 사유만 센다.
    """
    deals = [d for d in _dedupe(deals, "deal_id")
             if isinstance(d.get("deposit_won"), int) and not isinstance(d.get("deposit_won"), bool) and d["deposit_won"] > 0]
    products = _dedupe(products, "product_id")

    own = c.own_funds_won
    cap = c.monthly_cap_won
    deal_rows: list[dict] = []
    product_rows: list[dict] = []

    # 상품 분류: 유형 필터 → 금리 확인 → 월 이자 판단 가능 여부
    term_products: list[dict] = []     # 만기일시상환, 판단 대상
    no_term_products: list[dict] = []
    for p in products:
        if c.repay_type and c.repay_type not in (p.get("repay_type") or ""):
            continue
        if not _valid_rate(p.get("rate_max")):
            product_rows.append({"target": p.get("name") or str(p.get("product_id")), "reason_code": "NO_RATE",
                                 "reason": "공시 금리 정보가 없어 월 이자를 계산하지 못했습니다."})
            continue
        if _is_term_type(p):
            term_products.append(p)
        else:
            no_term_products.append(p)
            product_rows.append({"target": p.get("name") or str(p.get("product_id")), "reason_code": "NO_TERM",
                                 "reason": "상환 기간 정보를 공시에서 알 수 없어 월 이자를 계산하지 않았습니다(만기일시상환만 판단)."})

    limits = {p["product_id"]: parse_limit(p.get("limit_text")) for p in term_products}

    fits: list[dict] = []
    for d in deals:
        deposit = d["deposit_won"]
        loan = max(0, deposit - (own or 0))
        if loan == 0:
            fits.append(_fit_row(d, 0, None, 0, 0, True))
            continue

        best: tuple | None = None       # (월 이자(최고), rate_max, product_id) 순으로 가장 작은 후보
        best_row: dict | None = None
        codes: list[str] = []
        cap_interests: list[int] = []
        for p in term_products:
            ratio, max_won = limits[p["product_id"]]
            limit_known = ratio is not None or max_won is not None
            if ratio is not None and Fraction(loan) > Fraction(str(ratio)) * deposit:
                codes.append("OVER_LIMIT")
                continue
            if max_won is not None and loan > max_won:
                codes.append("OVER_LIMIT")
                continue
            interest_max = monthly_interest(loan, p["rate_max"])
            if cap is not None and interest_max > cap:
                codes.append("OVER_CAP")
                cap_interests.append(interest_max)
                continue
            key = (interest_max, p["rate_max"], p["product_id"])
            if best is None or key < best:
                best = key
                rate_min = p.get("rate_min")
                interest_min = monthly_interest(loan, rate_min) if _valid_rate(rate_min) else None
                best_row = _fit_row(d, loan, p, interest_max, interest_min, limit_known)
        if best_row is not None:
            fits.append(best_row)
            continue

        if term_products:
            code = _pick_code(codes)
        elif no_term_products:
            code = "NO_TERM"
        else:
            code = "NO_PRODUCT"
        deal_rows.append({"target": _deal_target(d), "reason_code": code,
                          "reason": _deal_reason(code, loan, cap, cap_interests)})

    fits.sort(key=lambda f: (f["monthly_interest_max_won"], f["deposit_won"], str(f["deal_id"])))
    fits = fits[:MAX_FITS]

    excluded: list[dict] = []
    seen: set = set()
    for row in deal_rows + product_rows:
        k = (row["target"], row["reason_code"])
        if k not in seen:
            seen.add(k)
            excluded.append(row)
    excluded = excluded[:MAX_EXCLUDED]

    best_rate = min((p["rate_max"] for p in term_products), default=None)
    max_loan = max_deposit = None
    if cap is not None and best_rate is not None:
        max_loan = max_loan_for_cap(cap, best_rate)
        max_deposit = (own or 0) + max_loan
    criteria = {
        "rate_basis": "공시 최고 금리",
        "own_funds_won": own,
        "monthly_cap_won": cap,
        "max_loan_at_best_rate_won": max_loan,
        "max_deposit_won": max_deposit,
        "own_funds_assumed_zero": own is None,
    }
    return fits, excluded, criteria


def _deal_reason(code: str, loan: int, cap: int | None, cap_interests: list[int]) -> str:
    if code == "OVER_CAP" and cap is not None and cap_interests:
        return (f"대출 필요액 {format_won(loan)}의 월 이자가 공시 최고 금리 기준 최소 {format_won(min(cap_interests))}으로 "
                f"월 상한 {format_won(cap)}을 넘습니다.")
    if code == "OVER_LIMIT":
        return f"대출 필요액 {format_won(loan)}이 공시된 한도(보증금 비율 또는 최대액)를 넘습니다."
    if code == "NO_TERM":
        return "상환 기간 정보를 알 수 없는 상품뿐이라 월 이자를 판단하지 못했습니다."
    return "조회된 전세자금대출 상품이 없어 판단하지 못했습니다."
