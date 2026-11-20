"""국토교통부 아파트 전월세 실거래가 Tool (data.go.kr RTMSDataSvcAptRent).

실거래가는 이미 체결된 과거 계약 기록이다 — 지금 나와 있는 매물이 아니다.
응답 필드명·형식은 공개 문서 기준이며 XML/JSON 둘 다 읽는다(실응답 확인은 scripts/check_apis.py).
"""
import json
import logging
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial
from urllib.parse import unquote

import requests

from app.config import get_settings
from app.domain.money import manwon_to_won
from app.domain.regions import SEOUL_GU, to_lawd_cd
from app.tools.base import ErrorCode, Tool, fail, ok

logger = logging.getLogger(__name__)

MOLIT_URL = "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
TIMEOUT = 10
PAGE_SIZE = 1000
MAX_PAGES = 5          # 한 구·한 달 임대 신고는 보통 이 안에 들어온다
MAX_MONTHS = 12
MAX_DEALS = 20
MONTH_WORKERS = 3

BASE_NOTE = "실거래 기준(현재 매물 아님)"
ESTIMATED_NOTE = "이번 달 신고분이 아직 없어 직전 달까지 조회했습니다"

_KEY_REASON_CODES = {"20", "21", "30", "31", "32", "33"}   # 접근 거부·키 미등록/만료·IP 미등록·서명 오류
_GATEWAY_TAGS = ("returnReasonCode", "returnAuthMsg", "errMsg")
_META_TAGS = ("resultCode", "totalCount") + _GATEWAY_TAGS


class _KeyError(Exception):
    pass


class _UpstreamError(Exception):
    pass


def _collect_json(obj, out: dict) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _META_TAGS and not isinstance(v, (dict, list)):
                out[k] = "" if v is None else str(v).strip()
            _collect_json(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_json(v, out)


def _parse(text: str) -> tuple[list[dict], int | None]:
    """응답 본문 → (item dict 목록, totalCount). 키 오류는 _KeyError, 그 밖의 비정상은 _UpstreamError."""
    head = text.lstrip()[:1]
    meta: dict = {}
    try:
        if head == "<":
            root = ET.fromstring(text)
            for el in root.iter():
                if el.tag in _META_TAGS:
                    meta[el.tag] = (el.text or "").strip()
            items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
        elif head in ("{", "["):
            data = json.loads(text)
            _collect_json(data, meta)
            raw = ((data.get("response") or {}).get("body") or {}).get("items") if isinstance(data, dict) else None
            raw = raw.get("item", []) if isinstance(raw, dict) else []   # 0건이면 items 가 "" 로 온다
            raw = [raw] if isinstance(raw, dict) else raw
            items = [{k: "" if v is None else str(v).strip() for k, v in it.items()} for it in raw]
        else:
            raise _UpstreamError
    except (ET.ParseError, ValueError, AttributeError):
        raise _UpstreamError from None

    if any(t in meta for t in _GATEWAY_TAGS):       # 게이트웨이 오류(HTTP 200으로 오기도 한다)
        raise _KeyError if meta.get("returnReasonCode") in _KEY_REASON_CODES else _UpstreamError
    code = meta.get("resultCode")
    if code is None:
        raise _UpstreamError
    if code == "03":                                # NODATA
        return [], 0
    if code not in ("00", "000"):
        raise _UpstreamError
    total = meta.get("totalCount", "")
    return items, int(total) if total.isdigit() else None


def _fetch_month(key: str, lawd_cd: str, ymd: str) -> list[dict]:
    items: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        resp = requests.get(
            MOLIT_URL,
            params={"serviceKey": key, "LAWD_CD": lawd_cd, "DEAL_YMD": ymd, "numOfRows": PAGE_SIZE, "pageNo": page},
            timeout=TIMEOUT,
        )
        if resp.status_code in (401, 403):
            raise _KeyError
        resp.raise_for_status()
        got, total = _parse(resp.text)
        items.extend(got)
        if not got or total is None or len(items) >= total:
            break
    return items


def _int_or_none(text: str | None) -> int | None:
    s = (text or "").strip()
    return int(s) if s.isdigit() else None


def _to_deal(it: dict, lawd_cd: str) -> dict | None:
    """전세 1건으로 변환. 월세·보증금 없음·필수값 오류는 None."""
    rent = manwon_to_won(it.get("monthlyRent"))
    if rent:                                          # 월세 > 0 은 전세가 아니다
        return None
    deposit = manwon_to_won(it.get("deposit"))
    apt = (it.get("aptNm") or "").strip()
    if not deposit or not apt:                        # 비어 있는 보증금은 0으로 채우지 않고 제외
        return None
    try:
        area = float(it["excluUseAr"].strip())
        contract = date(int(it["dealYear"]), int(it["dealMonth"]), int(it["dealDay"]))
    except (KeyError, ValueError, AttributeError):
        return None
    area_m2 = round(area, 1)
    contract_date = contract.isoformat()
    return {
        "deal_id": f"{lawd_cd}:{apt}:{area_m2}:{contract_date}",
        "apt_nm": apt,
        "umd_nm": (it.get("umdNm") or "").strip(),
        "area_m2": area_m2,
        "floor": _int_or_none(it.get("floor")),
        "deposit_won": deposit,
        "contract_date": contract_date,
        "build_year": _int_or_none(it.get("buildYear")),
        "_area_raw": area,
    }


def _month_list(today: date, months: int) -> list[str]:
    """이번 달부터 거슬러 올라간 months개 'YYYYMM' (최신 → 과거)."""
    base = today.year * 12 + today.month - 1
    return [f"{(base - i) // 12}{(base - i) % 12 + 1:02d}" for i in range(months)]


def search_jeonse_deals(gu: str, months: int = 3, deposit_max_won: int | None = None,
                        area_min: float | None = None, today: date | None = None) -> dict:
    """서울 구의 최근 months개월 아파트 전세 실거래를 조회한다. 예외를 던지지 않는다."""
    if not isinstance(gu, str) or not isinstance(months, int) or isinstance(months, bool):
        return fail(ErrorCode.BAD_ARGUMENT, "입력값이 규약과 다릅니다.")
    lawd_cd = to_lawd_cd(gu)
    if not lawd_cd:
        return fail(ErrorCode.BAD_ARGUMENT, f"'{gu}'은(는) 서울 25개 구 이름이 아닙니다. 예: 마포구")
    if not 1 <= months <= MAX_MONTHS:
        return fail(ErrorCode.BAD_ARGUMENT, f"조회 개월 수는 1~{MAX_MONTHS} 사이여야 합니다.")
    gu_name = next(n for n, c in SEOUL_GU.items() if c == lawd_cd)    # '마포' → '마포구'
    key = get_settings().data_go_kr_key
    if not key:
        return fail(ErrorCode.INVALID_KEY, "DATA_GO_KR_KEY가 설정되어 있지 않습니다.")
    key = unquote(key)    # 포털의 '인코딩된 키'를 넣어도 requests가 이중 인코딩하지 않게 한다

    yms = _month_list(today or date.today(), months)
    try:
        fetch = partial(_fetch_month, key, lawd_cd)
        if months <= MONTH_WORKERS:
            raw = [item for ym in yms for item in fetch(ym)]
        else:
            # 첫 달로 인증을 확인한 뒤, 서로 독립적인 나머지 달을 겹쳐 조회한다.
            raw = fetch(yms[0])
            with ThreadPoolExecutor(max_workers=MONTH_WORKERS) as pool:
                for items in pool.map(fetch, yms[1:]):
                    raw.extend(items)
    except _KeyError:
        return fail(ErrorCode.INVALID_KEY, "공공데이터포털 키가 올바르지 않거나 승인되지 않았습니다.")
    except Exception as e:    # requests 예외 원문에는 키가 든 URL이 섞인다 — 메시지에 싣지 않는다
        logger.warning("tool search_jeonse_deals failed: %s", type(e).__name__)   # 예외 종류만, 원문 금지
        return fail(ErrorCode.UPSTREAM_ERROR, "실거래가 API를 부르지 못했습니다. 잠시 후 다시 시도해 주세요.")

    deals = [d for d in (_to_deal(it, lawd_cd) for it in raw) if d]
    estimated = not any(d["contract_date"].startswith(f"{yms[0][:4]}-{yms[0][4:]}") for d in deals)

    latest: dict[tuple, dict] = {}      # 같은 (단지, 동, 면적)은 최신 계약 1건
    for d in deals:
        k = (d["apt_nm"], d["umd_nm"], d["area_m2"])
        if k not in latest or d["contract_date"] > latest[k]["contract_date"]:
            latest[k] = d
    picked = sorted(latest.values(), key=lambda d: (d["contract_date"], d["apt_nm"]), reverse=True)
    if deposit_max_won is not None:
        picked = [d for d in picked if d["deposit_won"] <= deposit_max_won]
    if area_min is not None:
        picked = [d for d in picked if d["_area_raw"] >= area_min]

    period = [yms[-1], yms[0]]
    if not picked:
        what = "전세 실거래 신고가 없습니다" if not deals else "조건(보증금 상한·최소 면적)에 맞는 전세 실거래가 없습니다"
        return fail(ErrorCode.NO_DATA, f"{gu_name} {period[0]}~{period[1]} 계약 기준 {what}.")
    note = f"최근 {months}개월 {BASE_NOTE}, 계약월 {period[0]}~{period[1]}."
    if estimated:
        note += f" {ESTIMATED_NOTE}."
    return ok({
        "gu": gu_name,
        "lawd_cd": lawd_cd,
        "period": period,
        "estimated": estimated,
        "note": note,
        "deals": [{k: v for k, v in d.items() if not k.startswith("_")} for d in picked[:MAX_DEALS]],
    })


MOLIT_TOOL = Tool(
    name="search_jeonse_deals",
    description=("서울 구의 최근 아파트 전세 실거래(이미 체결된 계약)를 조회한다. 보증금 상한·최소 전용면적으로 거를 수 있다. "
                 "현재 나와 있는 매물이 아니라 과거 계약 기록이므로, 사용자가 '어느 동네·가격대가 가능한지' 알아볼 때 부른다."),
    parameters={
        "type": "object",
        "properties": {
            "gu": {"type": "string", "description": "서울 구 이름. 예: 마포구, 마포"},
            "months": {"type": "integer", "description": "이번 달 포함 조회 개월 수(1~12, 기본 3)"},
            "deposit_max_won": {"type": "integer", "description": "보증금 상한(원 단위)"},
            "area_min": {"type": "number", "description": "최소 전용면적(㎡)"},
        },
        "required": ["gu"],
    },
    func=search_jeonse_deals,
    kind="external",
)
