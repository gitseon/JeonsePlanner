"""외부 API 실호출 확인 스크립트 (Task 1 기획 검증 게이트).

실행: cd backend; python scripts/check_apis.py
- 키 값과 키가 포함된 URL은 출력하지 않는다. 키가 없으면 `FAIL <name>: 키 없음 (<ENV>)`.
- 성공한 원본 응답은 키를 제거해 tests/fixtures/real_<name>.<xml|json>에 저장한다.
- 아래 엔드포인트·파라미터·필드명은 공개 문서 기준 — 실응답으로 확인 필요.
"""
import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import quote
import xml.etree.ElementTree as ET

import requests

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.config import get_settings  # noqa: E402

FIXTURES = BACKEND / "tests" / "fixtures"
TIMEOUT = 15

# 문서 기준 — 실응답으로 확인 필요
MOLIT_URL = "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
FSS_URL = "https://finlife.fss.or.kr/finlifeapi/rentHouseLoanProductsSearch.json"
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100/722Y001/M/{start}/{end}/0101000"

failures = 0


def report(ok: bool, name: str, msg: str) -> None:
    global failures
    if not ok:
        failures += 1
    print(f"{'OK  ' if ok else 'FAIL'} {name}: {msg}")


def scrub(text: str, *secrets: str | None) -> str:
    """응답 원문에서 키 값(원본·URL 인코딩)을 제거."""
    for s in secrets:
        if s:
            for variant in {s, quote(s, safe=""), quote(s)}:
                text = text.replace(variant, "***")
    return text


def save_fixture(name: str, ext: str, text: str, *secrets: str | None) -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / f"real_{name}.{ext}").write_text(scrub(text, *secrets), encoding="utf-8")


def safe_get(url: str, params: dict | None) -> requests.Response:
    """예외 메시지에 키가 섞이지 않도록 URL을 가린다."""
    try:
        return requests.get(url, params=params, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise RuntimeError(f"요청 실패({type(e).__name__})") from None


def prev_month(today: date) -> str:
    return months_ago(today, 1)


def months_ago(today: date, n: int) -> str:
    idx = today.year * 12 + (today.month - 1) - n
    return f"{idx // 12}{idx % 12 + 1:02d}"


def detect_format(text: str) -> str:
    head = text.lstrip()[:1]
    return "XML" if head == "<" else "JSON" if head in ("{", "[") else "UNKNOWN"


GATEWAY_TAGS = ("returnReasonCode", "returnAuthMsg", "errMsg")


def _find_keys(obj, keys: tuple[str, ...], out: dict) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and not isinstance(v, (dict, list)):
                out[k] = "" if v is None else str(v)
            _find_keys(v, keys, out)
    elif isinstance(obj, list):
        for v in obj:
            _find_keys(v, keys, out)


def parse_molit(text: str) -> dict:
    """실거래가 응답을 판정한다(네트워크 없음). 반환: ok, fmt, items, total, msg.

    게이트웨이 오류(returnReasonCode 등), resultCode 누락/비정상, 0건은 모두 ok=False.
    """
    fmt = detect_format(text)
    res = {"ok": False, "fmt": fmt, "items": [], "total": None, "msg": ""}
    meta_keys = ("resultCode", "resultMsg", "totalCount") + GATEWAY_TAGS
    try:
        if fmt == "XML":
            root = ET.fromstring(text)
            meta = {c.tag: (c.text or "").strip() for c in root.iter() if c.tag in meta_keys}
            items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
        elif fmt == "JSON":
            data = json.loads(text)
            meta: dict = {}
            _find_keys(data, meta_keys, meta)
            raw = (data.get("response", {}).get("body", {}) or {}).get("items", {}) if isinstance(data, dict) else {}
            items = raw.get("item", []) if isinstance(raw, dict) else []
            items = [items] if isinstance(items, dict) else items
        else:
            res["msg"] = "알 수 없는 응답 형식"
            return res
    except (ET.ParseError, ValueError) as e:
        res["msg"] = f"파싱 실패({type(e).__name__})"
        return res
    res["total"] = meta.get("totalCount")
    gw = {k: meta[k] for k in GATEWAY_TAGS if k in meta}
    if gw:
        res["msg"] = f"게이트웨이 오류 {gw}"
    elif "resultCode" not in meta:
        res["msg"] = "resultCode 없음(비정상 응답)"
    elif meta["resultCode"] not in ("00", "000"):
        res["msg"] = f"resultCode={meta['resultCode']} {meta.get('resultMsg', '')}"
    elif not items:
        res["msg"] = f"건수=0 (totalCount={res['total']}) — 마포구 직전 달 0건은 비정상, 확인 필요"
    else:
        res["ok"] = True
        res["items"] = items
        res["msg"] = f"totalCount={res['total']}, 이번 페이지 {len(items)}건"
    return res


def err(e: Exception, *secrets: str | None) -> str:
    return f"{type(e).__name__}: {scrub(str(e)[:120], *secrets)}"


# 1. 실거래가 ------------------------------------------------------------
def check_molit(s) -> None:
    name = "molit"
    if not s.data_go_kr_key:
        return report(False, name, "키 없음 (DATA_GO_KR_KEY)")
    try:
        deal_ymd = prev_month(date.today())
        r = safe_get(MOLIT_URL, {"serviceKey": s.data_go_kr_key, "LAWD_CD": "11440", "DEAL_YMD": deal_ymd,
                                 "numOfRows": 100, "pageNo": 1})
        if r.status_code != 200:
            return report(False, name, f"HTTP {r.status_code}, 본문 앞부분: {scrub(r.text[:200], s.data_go_kr_key)!r}")
        parsed = parse_molit(r.text)
        if not parsed["ok"]:
            return report(False, name, f"형식={parsed['fmt']}, DEAL_YMD={deal_ymd}, {scrub(parsed['msg'], s.data_go_kr_key)}")
        save_fixture(name, "xml" if parsed["fmt"] == "XML" else "json", r.text, s.data_go_kr_key)
        first = parsed["items"][0]
        report(True, name, f"형식={parsed['fmt']}, DEAL_YMD={deal_ymd}, {parsed['msg']}, 필드명={sorted(first.keys())}")
        print("     첫 건:", {k: first.get(k) for k in ("aptNm", "deposit", "monthlyRent", "excluUseAr", "dealYear", "dealMonth", "dealDay")})
    except Exception as e:
        report(False, name, err(e, s.data_go_kr_key))


# 2. 금융감독원 ------------------------------------------------------------
def check_fss(s) -> None:
    name = "fss"
    if not s.fss_finlife_key:
        return report(False, name, "키 없음 (FSS_FINLIFE_KEY)")
    try:
        r = safe_get(FSS_URL, {"auth": s.fss_finlife_key, "topFinGrpNo": "020000", "pageNo": 1})
        data = r.json()
        save_fixture(name, "json", r.text, s.fss_finlife_key)
        res = data.get("result", {})
        if res.get("err_cd") not in (None, "000"):
            return report(False, name, f"err_cd={res.get('err_cd')} err_msg={res.get('err_msg')}")
        base, opts = res.get("baseList", []), res.get("optionList", [])
        if not base:
            return report(False, name, "baseList 비어 있음")
        report(True, name, f"baseList={len(base)}건, optionList={len(opts)}건")
        print("     상품:", {k: base[0].get(k) for k in ("kor_co_nm", "fin_prdt_nm", "loan_lmt")})
        if opts:
            print("     옵션:", {k: opts[0].get(k) for k in ("rpay_type_nm", "lend_rate_type_nm", "lend_rate_min", "lend_rate_max")})
    except Exception as e:
        report(False, name, err(e, s.fss_finlife_key))


# 3. ECOS ----------------------------------------------------------------
def check_ecos(s) -> None:
    name = "ecos"
    if not s.ecos_key:
        return report(False, name, "키 없음 (ECOS_KEY)")
    try:
        today = date.today()
        url = ECOS_URL.format(key=s.ecos_key, start=months_ago(today, 12), end=f"{today.year}{today.month:02d}")
        r = safe_get(url, None)
        data = r.json()
        save_fixture(name, "json", r.text, s.ecos_key)
        rows = data.get("StatisticSearch", {}).get("row", [])
        if not rows:
            return report(False, name, f"row 없음, 응답 키={list(data.keys())}, RESULT={data.get('RESULT')}")
        last = rows[-1]
        report(True, name, f"{len(rows)}건, 최신 기준금리={last.get('DATA_VALUE')}% (시점 {last.get('TIME')})")
    except Exception as e:
        report(False, name, err(e, s.ecos_key))


# 4. GMS LLM -------------------------------------------------------------
def check_llm(s) -> None:
    name = "gms_llm"
    if not s.gms_key:
        return report(False, name, "키 없음 (GMS_KEY)")
    try:
        from langchain_core.tools import tool

        from app.agent.llm import get_chat_model, is_claude

        @tool
        def get_weather(city: str) -> str:
            """도시의 날씨를 돌려준다."""
            return "맑음"

        if is_claude(s.fast_model):
            llm = get_chat_model(s, fast=True)       # GMS 의 Anthropic 경로
        else:
            from langchain_openai import ChatOpenAI
            # GMS의 OpenAI 경로 함수 호출 진단은 추론 수준을 명시적으로 끈다.
            llm = ChatOpenAI(model=s.fast_model, api_key=s.gms_key, base_url=s.gms_base_url, timeout=30,
                             reasoning_effort="none")
        pong = llm.invoke("ping")
        resp = llm.bind_tools([get_weather]).invoke("서울 날씨를 get_weather 도구로 알려줘")
        calls = [c.get("name") for c in resp.tool_calls]
        report(bool(calls), name, f"모델={s.fast_model}, 응답 길이={len(str(pong.content))}, tool_calls={calls}")
    except Exception as e:
        report(False, name, err(e, s.gms_key))


# 5. 빈 결과 케이스 --------------------------------------------------------
def check_empty(s) -> None:
    name = "empty_molit"
    if not s.data_go_kr_key:
        report(False, name, "키 없음 (DATA_GO_KR_KEY)")
    else:
        try:
            r = safe_get(MOLIT_URL, {"serviceKey": s.data_go_kr_key, "LAWD_CD": "99999",
                                     "DEAL_YMD": prev_month(date.today()), "numOfRows": 10, "pageNo": 1})
            print(f"INFO {name}: HTTP {r.status_code}, 형식={detect_format(r.text)}, 원문 앞부분(키 제거): {scrub(r.text[:400], s.data_go_kr_key)!r}")
        except Exception as e:
            report(False, name, err(e, s.data_go_kr_key))
    name = "empty_fss"
    if not s.fss_finlife_key:
        report(False, name, "키 없음 (FSS_FINLIFE_KEY)")
    else:
        try:
            r = safe_get(FSS_URL, {"auth": s.fss_finlife_key, "topFinGrpNo": "999999", "pageNo": 1})
            print(f"INFO {name}: HTTP {r.status_code}, 원문 앞부분(키 제거): {scrub(r.text[:400], s.fss_finlife_key)!r}")
        except Exception as e:
            report(False, name, err(e, s.fss_finlife_key))


def main() -> int:
    s = get_settings()
    for fn in (check_molit, check_fss, check_ecos, check_llm, check_empty):
        fn(s)
    print(f"\n실패 {failures}건")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
