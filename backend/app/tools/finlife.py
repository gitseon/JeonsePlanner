"""금융감독원 금융상품한눈에 전세자금대출 Tool (finlife rentHouseLoanProductsSearch).

공시 금리는 상품별 "범위"일 뿐 개인 금리가 아니다. 최고 금리(lend_rate_max)가 비어 있는 옵션은
값을 채우지 않고 excluded 로 돌려준다. 응답 필드명·형식은 공개 문서 기준이다(실응답 확인은 scripts/check_apis.py).
"""
import json
import logging
import math
from urllib.parse import unquote

import requests

from app.config import get_settings
from app.tools.base import ErrorCode, Tool, fail, ok

logger = logging.getLogger(__name__)

FINLIFE_URL = "https://finlife.fss.or.kr/finlifeapi/rentHouseLoanProductsSearch.json"
TIMEOUT = 10
MAX_PAGES = 10          # 은행 전세대출은 보통 한두 쪽이다. 상한을 둬 무한 순회를 막는다

FIN_GROUPS = {"bank": "020000", "insurance": "050000"}   # topFinGrpNo: 은행, 보험

_KEY_ERR_CODES = {"100"}      # err_cd 100 = 인증키 오류. 나머지 비정상 코드는 UPSTREAM_ERROR (실응답으로 코드표 확인 필요)


class _KeyError(Exception):
    pass


class _UpstreamError(Exception):
    pass


def _fetch_page(key: str, group_code: str, page: int) -> dict:
    resp = requests.get(
        FINLIFE_URL,
        params={"auth": key, "topFinGrpNo": group_code, "pageNo": page},
        timeout=TIMEOUT,
    )
    if resp.status_code in (401, 403):
        raise _KeyError
    resp.raise_for_status()
    try:
        result = json.loads(resp.text).get("result")
    except (ValueError, AttributeError):
        raise _UpstreamError from None
    if not isinstance(result, dict):
        raise _UpstreamError
    code = str(result.get("err_cd", "")).strip()
    if code in _KEY_ERR_CODES:
        raise _KeyError
    if code != "000":
        raise _UpstreamError
    return result


def _fetch_all(key: str, group_code: str) -> tuple[list[dict], list[dict]]:
    """전 페이지(최대 MAX_PAGES)의 (baseList, optionList)."""
    bases: list[dict] = []
    options: list[dict] = []
    page, last = 1, 1
    while page <= min(last, MAX_PAGES):
        result = _fetch_page(key, group_code, page)
        for src, dst in ((result.get("baseList"), bases), (result.get("optionList"), options)):
            if isinstance(src, list):
                dst.extend(x for x in src if isinstance(x, dict))
        try:
            last = int(result.get("max_page_no") or 1)
        except (TypeError, ValueError):
            last = 1
        page += 1
    return bases, options


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _rate(v) -> float | None:
    """금리 값 → float. 비었거나 숫자가 아니거나 0 이하이면 None(0%로 채우지 않는다)."""
    if isinstance(v, bool):
        return None
    try:
        x = float(_text(v))
    except ValueError:
        return None
    return x if math.isfinite(x) and x > 0 else None


def get_jeonse_loan_products(fin_group: str = "bank") -> dict:
    """은행/보험 전세자금대출 상품(옵션 1행 = 상품 1건)을 조회한다. 예외를 던지지 않는다."""
    if fin_group not in FIN_GROUPS:
        return fail(ErrorCode.BAD_ARGUMENT, "fin_group은 'bank'(은행) 또는 'insurance'(보험)여야 합니다.")
    key = get_settings().fss_finlife_key
    if not key:
        return fail(ErrorCode.INVALID_KEY, "FSS_FINLIFE_KEY가 설정되어 있지 않습니다.")
    key = unquote(key)    # 인코딩된 키를 넣어도 requests가 이중 인코딩하지 않게 한다

    try:
        bases, options = _fetch_all(key, FIN_GROUPS[fin_group])
    except _KeyError:
        return fail(ErrorCode.INVALID_KEY, "금융감독원 금융상품한눈에 인증키가 올바르지 않습니다.")
    except Exception as e:    # requests 예외 원문에는 키가 든 URL이 섞인다 — 메시지에 싣지 않는다
        logger.warning("tool get_jeonse_loan_products failed: %s", type(e).__name__)   # 예외 종류만, 원문 금지
        return fail(ErrorCode.UPSTREAM_ERROR, "금융상품 API를 부르지 못했습니다. 잠시 후 다시 시도해 주세요.")

    base_by = {(_text(b.get("fin_co_no")), _text(b.get("fin_prdt_cd"))): b for b in bases}
    products: list[dict] = []
    excluded: list[dict] = []
    for o in options:
        co, cd = _text(o.get("fin_co_no")), _text(o.get("fin_prdt_cd"))
        b = base_by.get((co, cd))
        if b is None:                       # 상품 정보 없이는 회사·상품명을 알 수 없다
            continue
        name = _text(b.get("fin_prdt_nm"))
        rate_max = _rate(o.get("lend_rate_max"))
        if rate_max is None:
            excluded.append({"name": name, "reason_code": ErrorCode.NO_RATE.value})
            continue
        products.append({
            "product_id": f"{co}:{cd}:{_text(o.get('rpay_type'))}:{_text(o.get('lend_rate_type'))}",
            "company": _text(b.get("kor_co_nm")),
            "name": name,
            "repay_type": _text(o.get("rpay_type_nm")),
            "rate_type": _text(o.get("lend_rate_type_nm")),
            "rate_min": _rate(o.get("lend_rate_min")),
            "rate_max": rate_max,
            "limit_text": _text(b.get("loan_lmt")),
            "early_repay_fee": _text(b.get("erly_rpay_fee")) or None,
            "join_way": _text(b.get("join_way")) or None,
        })

    label = "은행" if fin_group == "bank" else "보험"
    if not products:
        if excluded:
            return fail(ErrorCode.NO_RATE, f"{label} 전세자금대출 상품의 금리 정보가 모두 비어 있습니다.")
        return fail(ErrorCode.NO_DATA, f"{label} 전세자금대출 공시 상품이 없습니다.")
    months = [m for m in (_text(b.get("dcls_month")) for b in bases) if m]
    return ok({
        "fin_group": fin_group,
        "disclosed_month": max(months) if months else None,
        "products": products,
        "excluded": excluded,
    })


FINLIFE_TOOL = Tool(
    name="get_jeonse_loan_products",
    description=("금융감독원 공시 기준 전세자금대출 상품(은행 또는 보험)의 금리 범위·상환방식·한도 문구를 조회한다. "
                 "공시 금리 범위일 뿐 개인별 금리가 아니므로, 사용자가 '어떤 대출 상품이 있고 월 이자가 얼마나 될지' 알아볼 때 부른다."),
    parameters={
        "type": "object",
        "properties": {
            "fin_group": {"type": "string", "enum": ["bank", "insurance"],
                          "description": "금융권. bank=은행(기본), insurance=보험"},
        },
        "required": [],
    },
    func=get_jeonse_loan_products,
    kind="external",
)
