import json
from datetime import date

import pytest

from app.tools.base import Tool
from app.tools.ecos import ECOS_TOOL, get_base_rate
from helpers import FakeResponse, ecos_json

TODAY = date(2026, 11, 19)


def _row(month, value):
    return {"STAT_CODE": "722Y001", "ITEM_CODE1": "0101000", "TIME": month, "DATA_VALUE": value}


def _patch_text(monkeypatch, text, status=200):
    monkeypatch.setenv("ECOS_KEY", "K")
    monkeypatch.setattr("requests.get", lambda url, params=None, timeout=None, **kw: FakeResponse(text, status))


@pytest.fixture
def fake_timeout(monkeypatch):
    import requests

    monkeypatch.setenv("ECOS_KEY", "TESTKEY")

    def boom(url, params=None, timeout=None, **kw):
        raise requests.Timeout(f"Read timed out. url={url}")      # 키가 든 URL 이 예외 원문에 섞인다

    monkeypatch.setattr("requests.get", boom)


def test_base_rate_latest(fake_ecos):
    d = get_base_rate(today=TODAY)["data"]
    assert d["latest"] == {"month": "2026-11", "rate": 2.5}
    assert d["changed_recently"] is False


def test_series_is_ascending_and_formatted(fake_ecos):
    d = get_base_rate(months=12, today=TODAY)["data"]
    assert len(d["series"]) == 12
    assert d["series"][0] == {"month": "2025-12", "rate": 2.75}
    assert d["series"][-1] == {"month": "2026-11", "rate": 2.5}
    assert [s["month"] for s in d["series"]] == sorted(s["month"] for s in d["series"])


def test_request_url_and_key_decoding(fake_ecos, monkeypatch):
    monkeypatch.setenv("ECOS_KEY", "ab%2Bcd")
    get_base_rate(months=3, today=TODAY)
    c = fake_ecos.calls[0]
    assert c["url"] == "https://ecos.bok.or.kr/api/StatisticSearch/ab%2Bcd/json/kr/1/100/722Y001/M/202608/202611/0101000"  # 최소 4개월
    assert c["timeout"] == 10 and c["params"] is None


def test_changed_recently_looks_at_last_four_observations(fake_ecos):
    # 픽스처: 2026-02 까지 2.75, 2026-03 부터 2.50 (인하는 02→03 한 번)
    def changed(today, months=3):
        return get_base_rate(months=months, today=today)["data"]["changed_recently"]

    assert changed(date(2026, 4, 10)) is True      # 관측 01~04 안에 인하
    assert changed(date(2026, 5, 10)) is True      # 가장 오래된 변동(02→03)이 4개 관측(02~05)의 맨 앞 구간
    assert changed(date(2026, 6, 10)) is False     # 관측 03~06 은 모두 2.50
    assert changed(date(2026, 7, 10)) is False     # 인하가 5번째 관측(03)에서 일어남 → 범위 밖
    assert changed(TODAY, months=12) is False


def test_changed_recently_is_independent_of_months(fake_ecos):
    for months in (1, 2, 3, 6):
        d = get_base_rate(months=months, today=date(2026, 4, 10))["data"]
        assert d["changed_recently"] is True and len(d["series"]) == months
        assert d["latest"] == {"month": "2026-04", "rate": 2.5} and d["series"][-1] == d["latest"]
    d = get_base_rate(months=1, today=date(2026, 5, 10))["data"]
    assert d["series"] == [{"month": "2026-05", "rate": 2.5}] and d["changed_recently"] is True
    assert get_base_rate(months=1, today=date(2026, 6, 10))["data"]["changed_recently"] is False
    assert get_base_rate(months=2, today=date(2026, 7, 10))["data"]["changed_recently"] is False


def test_fetches_at_least_four_months_but_series_is_trimmed(fake_ecos):
    d = get_base_rate(months=1, today=TODAY)["data"]
    assert fake_ecos.calls[0]["url"].split("/")[-3:-1] == ["202608", "202611"]
    assert d["series"] == [{"month": "2026-11", "rate": 2.5}]


def test_single_observation_is_not_changed(monkeypatch):
    _patch_text(monkeypatch, ecos_json([_row("202611", "2.50")]))
    d = get_base_rate(months=1, today=TODAY)["data"]
    assert d["latest"] == {"month": "2026-11", "rate": 2.5} and d["changed_recently"] is False


def test_change_among_dropped_rows_uses_remaining_observations(monkeypatch):
    rows = [_row("202608", "2.75"), _row("202609", "2.75"), _row("202610", ""), _row("202611", "2.50")]
    _patch_text(monkeypatch, ecos_json(rows))
    assert get_base_rate(months=1, today=TODAY)["data"]["changed_recently"] is True


def test_unparsable_rows_are_dropped_not_filled(monkeypatch):
    rows = [_row("202609", "2.75"), _row("202610", ""), _row("202611", "2.50"), _row("bad", "9.9")]
    _patch_text(monkeypatch, ecos_json(rows))
    d = get_base_rate(months=3, today=TODAY)["data"]
    assert [s["month"] for s in d["series"]] == ["2026-09", "2026-11"]


def test_all_rows_unparsable_is_no_data(monkeypatch):
    _patch_text(monkeypatch, ecos_json([_row("202611", "")]))
    assert get_base_rate(today=TODAY)["error"]["code"] == "NO_DATA"


def test_info_200_is_no_data(monkeypatch):
    _patch_text(monkeypatch, json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}))
    r = get_base_rate(today=TODAY)
    assert r["ok"] is False and r["error"]["code"] == "NO_DATA"


def test_info_100_is_invalid_key_and_key_not_in_message(monkeypatch):
    monkeypatch.setenv("ECOS_KEY", "MYSECRETKEY")
    msg = "인증키가 유효하지 않습니다. MYSECRETKEY"
    monkeypatch.setattr("requests.get", lambda url, params=None, timeout=None, **kw:
                        FakeResponse(json.dumps({"RESULT": {"CODE": "INFO-100", "MESSAGE": msg}})))
    r = get_base_rate(today=TODAY)
    assert r["error"]["code"] == "INVALID_KEY" and "MYSECRETKEY" not in json.dumps(r, ensure_ascii=False)


def test_other_result_code_is_upstream_error(monkeypatch):
    _patch_text(monkeypatch, json.dumps({"RESULT": {"CODE": "ERROR-500", "MESSAGE": "서버 오류 K"}}))
    r = get_base_rate(today=TODAY)
    assert r["error"]["code"] == "UPSTREAM_ERROR" and "서버 오류" not in r["error"]["message"]


def test_missing_key_and_bad_months(monkeypatch):
    monkeypatch.delenv("ECOS_KEY", raising=False)
    r = get_base_rate(today=TODAY)
    assert r["error"]["code"] == "INVALID_KEY" and "ECOS_KEY" in r["error"]["message"]
    for months in (0, -1, 37, "12", True, 1.5):
        assert get_base_rate(months=months, today=TODAY)["error"]["code"] == "BAD_ARGUMENT"
    assert get_base_rate(today="2026-11-19")["error"]["code"] == "BAD_ARGUMENT"


def test_http_500_and_garbage_are_upstream_error(monkeypatch):
    _patch_text(monkeypatch, "boom", 500)
    r = get_base_rate(today=TODAY)
    assert r["error"]["code"] == "UPSTREAM_ERROR" and "SECRET" not in r["error"]["message"]
    for text in ("<html>nope", "[]", '{"x": 1}', '{"StatisticSearch": {"row": "x"}}'):
        _patch_text(monkeypatch, text)
        assert get_base_rate(today=TODAY)["error"]["code"] == "UPSTREAM_ERROR"


def test_year_boundary_range(fake_ecos):
    get_base_rate(months=3, today=date(2027, 1, 5))
    assert fake_ecos.calls[0]["url"].split("/")[-3:-1] == ["202610", "202701"]    # 4개월 창
    get_base_rate(months=6, today=date(2027, 1, 5))
    assert fake_ecos.calls[1]["url"].split("/")[-3:-1] == ["202608", "202701"]
    get_base_rate(months=1, today=date(2026, 2, 5))
    assert fake_ecos.calls[2]["url"].split("/")[-3:-1] == ["202511", "202602"]


def test_upstream_error_hides_url_and_key(fake_timeout):
    r = get_base_rate(today=TODAY)
    m = r["error"]["message"]
    assert r["error"]["code"] == "UPSTREAM_ERROR"
    assert "http" not in m and "TESTKEY" not in m and "ecos.bok.or.kr" not in m


def test_upstream_failure_logs_type_not_message(fake_timeout, caplog):
    with caplog.at_level("WARNING"):
        get_base_rate(today=TODAY)
    assert "get_base_rate failed: Timeout" in caplog.text
    assert "TESTKEY" not in caplog.text and "http" not in caplog.text and "ecos.bok.or.kr" not in caplog.text


def test_tool_registration_and_run(fake_ecos, frozen_today):
    assert isinstance(ECOS_TOOL, Tool) and ECOS_TOOL.kind == "external" and ECOS_TOOL.name == "get_base_rate"
    assert ECOS_TOOL.parameters["properties"]["months"]["type"] == "integer"
    r = ECOS_TOOL.run(months=2)                          # 날짜 고정(2026-11-19)
    assert [p["month"] for p in r["data"]["series"]] == ["2026-10", "2026-11"] and r["data"]["latest"]["rate"] == 2.5
    assert fake_ecos.calls[0]["url"].split("/")[-3:-1] == ["202608", "202611"]
    assert ECOS_TOOL.run(nope=1)["error"]["code"] == "BAD_ARGUMENT"
