from datetime import date
from threading import Barrier

import pytest

from app.tools.base import Tool
from app.tools.molit import MOLIT_TOOL, search_jeonse_deals
from helpers import FakeResponse, molit_xml

TODAY = date(2026, 11, 19)


def test_jeonse_excludes_monthly_rent_and_caps_deposit(fake_molit):
    d = search_jeonse_deals("마포구", deposit_max_won=300_000_000, today=date(2026, 11, 19))["data"]
    assert all(x["deposit_won"] <= 300_000_000 for x in d["deals"])
    assert "실거래" in d["note"]


def test_deals_content_dedupe_and_order(fake_molit):
    r = search_jeonse_deals("마포구", today=TODAY)
    assert r["ok"]
    d = r["data"]
    assert d["gu"] == "마포구" and d["lawd_cd"] == "11440"
    assert d["period"] == ["202609", "202611"] and d["estimated"] is False
    assert "실거래 기준(현재 매물 아님)" in d["note"]
    names = [(x["apt_nm"], x["contract_date"]) for x in d["deals"]]
    # 최신순, 같은 (단지, 동, 면적)은 최신 1건: 마포래미안푸르지오는 11-05 한 건만
    assert names == [
        ("마포프레스티지자이", "2026-11-12"),
        ("마포래미안푸르지오", "2026-11-05"),
        ("래미안마포리버웰", "2026-10-02"),
        ("성산시영", "2026-09-25"),
        ("공덕자이", "2026-09-03"),  # 같은 키의 월세 건(11-10)은 제외되고 전세만 남는다
    ]
    by = {x["apt_nm"]: x for x in d["deals"]}
    assert by["마포래미안푸르지오"] == {
        "deal_id": "11440:마포래미안푸르지오:85.0:2026-11-05", "apt_nm": "마포래미안푸르지오", "umd_nm": "아현동",
        "area_m2": 85.0, "floor": 12, "deposit_won": 300_000_000, "contract_date": "2026-11-05", "build_year": 2015,
    }
    assert by["성산시영"]["deposit_won"] == 240_000_000 and by["성산시영"]["umd_nm"] == "성산동"  # 공백 패딩 제거
    assert by["래미안마포리버웰"]["floor"] is None and by["래미안마포리버웰"]["build_year"] is None
    assert "상암월드컵파크" not in by  # 보증금 빈 건


def test_filters_apply_after_dedupe(fake_molit):
    # 마포래미안푸르지오의 대표 계약은 3억(11-05)이다. 이전 계약(2.85억)이 되살아나면 안 된다.
    d = search_jeonse_deals("마포구", deposit_max_won=290_000_000, area_min=80, today=TODAY)
    assert d["error"]["code"] == "NO_DATA"
    d = search_jeonse_deals("마포구", area_min=80, today=TODAY)["data"]
    assert {x["apt_nm"] for x in d["deals"]} == {"마포프레스티지자이", "마포래미안푸르지오"}


def test_expanded_search_fetches_independent_months_concurrently(fake_molit, monkeypatch):
    workers = Barrier(3, timeout=1)

    def synchronize(url, params=None, **kwargs):
        if params["DEAL_YMD"] in {"202610", "202609", "202608"}:
            workers.wait()
        return fake_molit(url, params=params, **kwargs)

    monkeypatch.setattr("requests.get", synchronize)
    result = search_jeonse_deals("마포구", months=4, today=TODAY)

    assert result["ok"]
    assert result["data"]["period"] == ["202608", "202611"]
    assert sorted(call["params"]["DEAL_YMD"] for call in fake_molit.calls) == [
        "202608", "202609", "202610", "202611",
    ]


def test_request_params_and_key_decoding(fake_molit, monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "ab%2Bcd%3D%3D")  # 포털이 주는 인코딩된 키
    search_jeonse_deals("마포구", months=2, today=TODAY)
    assert [c["params"]["DEAL_YMD"] for c in fake_molit.calls] == ["202611", "202610"]
    c = fake_molit.calls[0]
    assert c["timeout"] == 10 and c["params"]["LAWD_CD"] == "11440" and c["params"]["serviceKey"] == "ab+cd=="


def test_empty_current_month_is_estimated(fake_molit_current_month_empty):
    assert search_jeonse_deals("마포구", today=date(2026, 11, 19))["data"]["estimated"] is True


def test_estimated_note(fake_molit_current_month_empty):
    d = search_jeonse_deals("마포구", today=TODAY)["data"]
    assert "이번 달 신고분이 아직 없어 직전 달까지 조회했습니다" in d["note"] and "실거래 기준(현재 매물 아님)" in d["note"]
    assert all(x["contract_date"] < "2026-11-01" for x in d["deals"])


def test_cap_20_newest_first(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "K")
    items = [{"aptNm": f"단지{i:02d}", "umdNm": "동", "excluUseAr": "59.9", "deposit": "10,000", "monthlyRent": "0",
              "dealYear": "2026", "dealMonth": "11", "dealDay": str(i + 1)} for i in range(25)]
    monkeypatch.setattr("requests.get", lambda url, params=None, timeout=None, **kw:
                        FakeResponse(molit_xml(items if params["DEAL_YMD"] == "202611" else [])))
    deals = search_jeonse_deals("마포구", months=1, today=TODAY)["data"]["deals"]
    assert len(deals) == 20 and deals[0]["contract_date"] == "2026-11-25" and deals[-1]["contract_date"] == "2026-11-06"


def test_unknown_gu_and_missing_key(monkeypatch):
    assert search_jeonse_deals("판교구")["error"]["code"] == "BAD_ARGUMENT"
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    assert search_jeonse_deals("마포구")["error"]["code"] == "INVALID_KEY"


@pytest.mark.parametrize("months", [0, -1, 13])
def test_bad_months(fake_molit, months):
    assert search_jeonse_deals("마포구", months=months, today=TODAY)["error"]["code"] == "BAD_ARGUMENT"


def test_upstream_error_hides_url(fake_timeout):
    r = search_jeonse_deals("마포구")
    m = r["error"]["message"]
    assert "http" not in m and "serviceKey" not in m
    assert r["error"]["code"] == "UPSTREAM_ERROR"


def _patch_text(monkeypatch, text, status=200):
    monkeypatch.setenv("DATA_GO_KR_KEY", "K")
    monkeypatch.setattr("requests.get", lambda url, params=None, timeout=None, **kw: FakeResponse(text, status))


GATEWAY_30 = ("<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>"
              "<returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"
              "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")


def test_gateway_key_error_is_invalid_key(monkeypatch):
    _patch_text(monkeypatch, GATEWAY_30)
    r = search_jeonse_deals("마포구", today=TODAY)
    assert r["error"]["code"] == "INVALID_KEY" and "SERVICE_KEY" not in r["error"]["message"]


def test_http_401_is_invalid_key_and_500_is_upstream(monkeypatch):
    _patch_text(monkeypatch, "denied", 401)
    assert search_jeonse_deals("마포구", today=TODAY)["error"]["code"] == "INVALID_KEY"
    _patch_text(monkeypatch, "boom", 500)
    r = search_jeonse_deals("마포구", today=TODAY)
    assert r["error"]["code"] == "UPSTREAM_ERROR" and "SECRET" not in r["error"]["message"]


def test_garbage_and_bad_result_code_are_upstream_error(monkeypatch):
    _patch_text(monkeypatch, "<html>not xml but <b>")
    assert search_jeonse_deals("마포구", today=TODAY)["error"]["code"] == "UPSTREAM_ERROR"
    _patch_text(monkeypatch, "<response><header><resultCode>99</resultCode><resultMsg>ERR</resultMsg></header></response>")
    assert search_jeonse_deals("마포구", today=TODAY)["error"]["code"] == "UPSTREAM_ERROR"


def test_all_months_empty_is_no_data(monkeypatch):
    _patch_text(monkeypatch, molit_xml([]))
    assert search_jeonse_deals("마포구", today=TODAY)["error"]["code"] == "NO_DATA"


def test_json_response_format(monkeypatch):
    body = ('{"response":{"header":{"resultCode":"000","resultMsg":"OK"},"body":{"items":{"item":'
            '{"aptNm":"테스트","umdNm":"동","excluUseAr":59.9,"deposit":" 20,000","monthlyRent":0,'
            '"dealYear":2026,"dealMonth":11,"dealDay":3}},"totalCount":1}}}')
    _patch_text(monkeypatch, body)
    d = search_jeonse_deals("마포구", months=1, today=TODAY)["data"]
    assert d["deals"][0]["deposit_won"] == 200_000_000 and d["deals"][0]["contract_date"] == "2026-11-03"


def test_year_boundary_months(fake_molit):
    r = search_jeonse_deals("마포구", months=3, today=date(2027, 1, 5))
    assert [c["params"]["DEAL_YMD"] for c in fake_molit.calls] == ["202701", "202612", "202611"]
    assert r["data"]["period"] == ["202611", "202701"] and r["data"]["estimated"] is True  # 이번 달(2027-01) 0건


def test_tool_registration_and_run(fake_molit):
    assert isinstance(MOLIT_TOOL, Tool) and MOLIT_TOOL.kind == "external" and MOLIT_TOOL.name == "search_jeonse_deals"
    assert MOLIT_TOOL.parameters["required"] == ["gu"]
    assert isinstance(MOLIT_TOOL.run(gu="마포구")["ok"], bool)  # 실제 today 로도 예외 없이 동작
    assert MOLIT_TOOL.run(nope=1)["error"]["code"] == "BAD_ARGUMENT"


def _item(name, day):
    return {"aptNm": name, "umdNm": "동", "excluUseAr": "59.9", "deposit": "10,000", "monthlyRent": "0",
            "dealYear": "2026", "dealMonth": "11", "dealDay": str(day)}


def test_pagination_collects_all_pages(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "K")
    pages = {1: [_item("가", 1), _item("나", 2)], 2: [_item("다", 3)]}
    calls = []

    def fake(url, params=None, timeout=None, **kw):
        calls.append(params["pageNo"])
        return FakeResponse(molit_xml(pages.get(params["pageNo"], []), total=3))

    monkeypatch.setattr("requests.get", fake)
    deals = search_jeonse_deals("마포구", months=1, today=TODAY)["data"]["deals"]
    assert calls == [1, 2]  # 3건을 다 받으면 3쪽은 부르지 않는다
    assert {d["apt_nm"] for d in deals} == {"가", "나", "다"}


def test_pagination_stops_at_max_pages(monkeypatch):
    from app.tools import molit

    monkeypatch.setenv("DATA_GO_KR_KEY", "K")
    calls = []

    def fake(url, params=None, timeout=None, **kw):
        calls.append(params["pageNo"])
        return FakeResponse(molit_xml([_item(f"단지{params['pageNo']}", params["pageNo"])], total=9999))  # 늘 더 있다고 주장

    monkeypatch.setattr("requests.get", fake)
    r = search_jeonse_deals("마포구", months=1, today=TODAY)
    assert calls == list(range(1, molit.MAX_PAGES + 1))
    assert r["ok"] and len(r["data"]["deals"]) == molit.MAX_PAGES


def test_upstream_failure_logs_type_not_message(fake_timeout, caplog):
    with caplog.at_level("WARNING"):
        search_jeonse_deals("마포구")
    assert "search_jeonse_deals failed: Timeout" in caplog.text
    assert "serviceKey" not in caplog.text and "TESTKEY" not in caplog.text and "http" not in caplog.text
