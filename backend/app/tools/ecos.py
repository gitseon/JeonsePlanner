"""한국은행 ECOS 기준금리 Tool (StatisticSearch 722Y001, 월별).

인증키가 URL 경로에 들어간다 — URL을 메시지·로그·예외 문구에 절대 싣지 않는다.
응답 형식은 공개 문서 기준이다(실응답 확인은 scripts/check_apis.py).
"""
import json
import logging
import math
from datetime import date
from urllib.parse import quote, unquote

import requests

from app.config import get_settings
from app.tools.base import ErrorCode, Tool, fail, ok

logger = logging.getLogger(__name__)

ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100/722Y001/M/{start}/{end}/0101000"
TIMEOUT = 10
MAX_MONTHS = 36
RECENT_POINTS = 4       # 최근 4개 월 관측(월간 변동 3번) 안에서 금리가 달라졌는지 본다. 조회 개월 수와 무관하게 이만큼은 가져온다


def _month_range(today: date, months: int) -> tuple[str, str]:
    """이번 달 포함 months개월의 ('YYYYMM' 시작, 'YYYYMM' 끝)."""
    end = today.year * 12 + today.month - 1
    start = end - (months - 1)
    return f"{start // 12}{start % 12 + 1:02d}", f"{end // 12}{end % 12 + 1:02d}"


def _points(rows: list) -> list[dict]:
    """ECOS row → [{"month": "YYYY-MM", "rate": float}] 오름차순. 읽을 수 없는 행은 버린다(값을 채우지 않음)."""
    out: dict[str, float] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        t = str(r.get("TIME") or "").strip()
        try:
            v = float(str(r.get("DATA_VALUE") or "").strip())
        except ValueError:
            continue
        if len(t) == 6 and t.isdigit() and math.isfinite(v):
            out[f"{t[:4]}-{t[4:]}"] = v
    return [{"month": m, "rate": out[m]} for m in sorted(out)]


def get_base_rate(months: int = 12, today: date | None = None) -> dict:
    """한국은행 기준금리의 최근 months개월 추이를 조회한다. 예외를 던지지 않는다."""
    if not isinstance(months, int) or isinstance(months, bool) or not 1 <= months <= MAX_MONTHS:
        return fail(ErrorCode.BAD_ARGUMENT, f"조회 개월 수는 1~{MAX_MONTHS} 사이의 정수여야 합니다.")
    if today is not None and not isinstance(today, date):
        return fail(ErrorCode.BAD_ARGUMENT, "입력값이 규약과 다릅니다.")
    key = get_settings().ecos_key
    if not key:
        return fail(ErrorCode.INVALID_KEY, "ECOS_KEY가 설정되어 있지 않습니다.")

    start, end = _month_range(today or date.today(), max(months, RECENT_POINTS))
    try:
        resp = requests.get(
            ECOS_URL.format(key=quote(unquote(key), safe=""), start=start, end=end),   # 인코딩된 키도 한 번만 인코딩
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        data = json.loads(resp.text)
        if not isinstance(data, dict):
            raise ValueError
    except Exception as e:    # requests 예외 원문에는 키가 든 URL이 섞인다 — 메시지에 싣지 않는다
        logger.warning("tool get_base_rate failed: %s", type(e).__name__)   # 예외 종류만, 원문 금지
        return fail(ErrorCode.UPSTREAM_ERROR, "기준금리 API를 부르지 못했습니다. 잠시 후 다시 시도해 주세요.")

    result = data.get("RESULT")
    if isinstance(result, dict):
        code = str(result.get("CODE", "")).strip()
        if code == "INFO-100":
            return fail(ErrorCode.INVALID_KEY, "한국은행 ECOS 인증키가 올바르지 않습니다.")
        if code == "INFO-200":
            return fail(ErrorCode.NO_DATA, f"{start}~{end} 기준금리 데이터가 없습니다.")
        logger.warning("tool get_base_rate failed: ResultCode")
        return fail(ErrorCode.UPSTREAM_ERROR, "기준금리 API가 오류를 돌려주었습니다. 잠시 후 다시 시도해 주세요.")

    stat = data.get("StatisticSearch")
    rows = stat.get("row") if isinstance(stat, dict) else None
    if not isinstance(rows, list):
        logger.warning("tool get_base_rate failed: BadResponse")
        return fail(ErrorCode.UPSTREAM_ERROR, "기준금리 API 응답을 해석하지 못했습니다.")
    series = _points(rows)
    if not series:
        return fail(ErrorCode.NO_DATA, f"{start}~{end} 기준금리 데이터가 없습니다.")
    recent = [p["rate"] for p in series[-RECENT_POINTS:]]     # series 는 아래에서 months 개로 자르기 전의 전체
    return ok({
        "latest": series[-1],
        "series": series[-months:],
        "changed_recently": any(a != b for a, b in zip(recent, recent[1:])),   # 관측이 2개 미만이면 False
    })


ECOS_TOOL = Tool(
    name="get_base_rate",
    description=("한국은행 기준금리의 최근 추이와 최근 3개월 내 변동 여부(최근 4개 월 관측 기준)를 조회한다. 추천 결과와 함께 현재 금리 환경"
                 "(기준금리와 최근 변동)을 보여 줄 때 부른다. 개별 상품 금리를 알려 주지 않는다."),
    parameters={
        "type": "object",
        "properties": {
            "months": {"type": "integer", "description": f"이번 달 포함 조회 개월 수(1~{MAX_MONTHS}, 기본 12)"},
        },
        "required": [],
    },
    func=get_base_rate,
    kind="external",
)
