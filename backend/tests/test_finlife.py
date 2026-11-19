import pytest

from app.tools.base import Tool
from app.tools.finlife import FINLIFE_TOOL, get_jeonse_loan_products
from helpers import FakeResponse, finlife_json


def _base(co="0010001", cd="P1", name="테스트 전세대출", month="202610"):
    return {"dcls_month": month, "fin_co_no": co, "fin_prdt_cd": cd, "kor_co_nm": "테스트은행", "fin_prdt_nm": name,
            "join_way": "인터넷", "erly_rpay_fee": "", "loan_lmt": "최대 1억원"}


def _opt(co="0010001", cd="P1", rpay="S", rate="F", lo=3.0, hi=4.0):
    return {"fin_co_no": co, "fin_prdt_cd": cd, "rpay_type": rpay, "rpay_type_nm": "만기일시상환",
            "lend_rate_type": rate, "lend_rate_type_nm": "고정금리", "lend_rate_min": lo, "lend_rate_max": hi}


def _patch(monkeypatch, handler):
    monkeypatch.setenv("FSS_FINLIFE_KEY", "K")
    monkeypatch.setattr("requests.get", lambda url, params=None, timeout=None, **kw: handler(params))


def _patch_text(monkeypatch, text, status=200):
    _patch(monkeypatch, lambda params: FakeResponse(text, status))


@pytest.fixture
def fake_timeout(monkeypatch):
    import requests

    monkeypatch.setenv("FSS_FINLIFE_KEY", "TESTKEY")

    def boom(url, params=None, timeout=None, **kw):
        raise requests.Timeout(f"Read timed out. url={url}?auth={params['auth']}")

    monkeypatch.setattr("requests.get", boom)


def test_products_flatten_options(fake_finlife):
    r = get_jeonse_loan_products()
    assert r["ok"]
    d = r["data"]
    assert d["fin_group"] == "bank" and d["disclosed_month"] == "202610" and d["excluded"] == []
    assert len(d["products"]) == 4                                   # optionList 1행 = product 1건
    assert d["products"][0] == {
        "product_id": "0010001:RH01:S:F", "company": "가나은행", "name": "가나 전세자금대출",
        "repay_type": "만기일시상환", "rate_type": "고정금리", "rate_min": 3.9, "rate_max": 4.8,
        "limit_text": "임차보증금의 80% 이내, 최대 2억원", "early_repay_fee": "대출 잔액의 0.7%(3년 이내)",
        "join_way": "영업점,인터넷",
    }
    assert {p["product_id"] for p in d["products"]} == {
        "0010001:RH01:S:F", "0010001:RH01:S:C", "0010002:RH02:D:C", "0010003:RH03:S:F"}


def test_empty_text_fields_become_none(fake_finlife):
    by = {p["product_id"]: p for p in get_jeonse_loan_products()["data"]["products"]}
    assert by["0010002:RH02:D:C"]["early_repay_fee"] is None        # 빈 문자열은 None
    assert by["0010003:RH03:S:F"]["join_way"] is None
    assert by["0010003:RH03:S:F"]["early_repay_fee"] == "없음"


def test_request_params_and_key_decoding(fake_finlife, monkeypatch):
    monkeypatch.setenv("FSS_FINLIFE_KEY", "ab%2Bcd%3D%3D")
    get_jeonse_loan_products()
    assert get_jeonse_loan_products("insurance")["data"]["fin_group"] == "insurance"
    a, b = fake_finlife.calls
    assert a["params"] == {"auth": "ab+cd==", "topFinGrpNo": "020000", "pageNo": 1} and a["timeout"] == 10
    assert a["url"].startswith("https://finlife.fss.or.kr/") and b["params"]["topFinGrpNo"] == "050000"


def test_option_without_max_rate_is_excluded_not_filled(fake_finlife_missing_rate):
    d = get_jeonse_loan_products()["data"]
    assert len(d["products"]) == 3
    assert "0010001:RH01:S:C" not in {p["product_id"] for p in d["products"]}
    assert all(p["rate_max"] is not None for p in d["products"])
    assert d["excluded"] == [{"name": "가나 전세자금대출", "reason_code": "NO_RATE"}]


@pytest.mark.parametrize("bad", ["", None, " ", "-", "n/a", 0, "0", -1.2])
def test_unusable_max_rate_values_are_excluded(monkeypatch, bad):
    opts = [_opt(hi=bad), _opt(rate="C", lo=3.1, hi=4.2)]
    _patch(monkeypatch, lambda params: FakeResponse(finlife_json([_base()], opts)))
    d = get_jeonse_loan_products()["data"]
    assert [p["rate_max"] for p in d["products"]] == [4.2]
    assert d["excluded"][0]["reason_code"] == "NO_RATE"


def test_all_options_without_rate_is_no_rate(monkeypatch):
    opts = [_opt(hi=""), _opt(rate="C", hi=None)]
    _patch(monkeypatch, lambda params: FakeResponse(finlife_json([_base()], opts)))
    r = get_jeonse_loan_products()
    assert r["ok"] is False and r["error"]["code"] == "NO_RATE"


def test_rate_strings_are_parsed_and_missing_min_is_not_filled(monkeypatch):
    opts = [_opt(lo="", hi="4.25"), _opt(rate="C", lo="3.5", hi=" 4.5 ")]
    _patch(monkeypatch, lambda params: FakeResponse(finlife_json([_base()], opts)))
    ps = get_jeonse_loan_products()["data"]["products"]
    assert [(p["rate_min"], p["rate_max"]) for p in ps] == [(None, 4.25), (3.5, 4.5)]


def test_pagination_collects_all_pages(monkeypatch):
    pages = {
        1: finlife_json([_base(co="1", cd="A")], [_opt(co="1", cd="A")], page=1, max_page=2),
        2: finlife_json([_base(co="2", cd="B")], [_opt(co="2", cd="B", hi=5.0)], page=2, max_page=2),
    }
    calls = []

    def handler(params):
        calls.append(params["pageNo"])
        return FakeResponse(pages[params["pageNo"]])

    _patch(monkeypatch, handler)
    d = get_jeonse_loan_products()["data"]
    assert calls == [1, 2]
    assert [p["product_id"] for p in d["products"]] == ["1:A:S:F", "2:B:S:F"]


def test_pagination_stops_at_max_pages(monkeypatch):
    from app.tools import finlife

    calls = []

    def handler(params):
        n = params["pageNo"]
        calls.append(n)
        return FakeResponse(finlife_json([_base(co=str(n))], [_opt(co=str(n))], page=n, max_page=999))   # 늘 더 있다고 주장

    _patch(monkeypatch, handler)
    r = get_jeonse_loan_products()
    assert calls == list(range(1, finlife.MAX_PAGES + 1))
    assert r["ok"] and len(r["data"]["products"]) == finlife.MAX_PAGES


def test_option_without_base_product_is_skipped(monkeypatch):
    _patch(monkeypatch, lambda params: FakeResponse(finlife_json([_base()], [_opt(), _opt(co="9", cd="Z")])))
    assert [p["product_id"] for p in get_jeonse_loan_products()["data"]["products"]] == ["0010001:P1:S:F"]


def test_no_options_is_no_data(monkeypatch):
    _patch_text(monkeypatch, finlife_json([], []))
    assert get_jeonse_loan_products()["error"]["code"] == "NO_DATA"


def test_bad_fin_group_and_missing_key(monkeypatch):
    assert get_jeonse_loan_products("저축은행")["error"]["code"] == "BAD_ARGUMENT"
    assert get_jeonse_loan_products(fin_group=3)["error"]["code"] == "BAD_ARGUMENT"
    monkeypatch.delenv("FSS_FINLIFE_KEY", raising=False)
    r = get_jeonse_loan_products()
    assert r["error"]["code"] == "INVALID_KEY" and "FSS_FINLIFE_KEY" in r["error"]["message"]


def test_err_cd_invalid_key_vs_upstream(monkeypatch):
    _patch_text(monkeypatch, finlife_json([], [], err_cd="100", err_msg="인증키 오류 SECRETMSG"))
    r = get_jeonse_loan_products()
    assert r["error"]["code"] == "INVALID_KEY" and "SECRETMSG" not in r["error"]["message"]
    _patch_text(monkeypatch, finlife_json([], [], err_cd="900", err_msg="서버 오류 SECRETMSG"))
    r = get_jeonse_loan_products()
    assert r["error"]["code"] == "UPSTREAM_ERROR" and "SECRETMSG" not in r["error"]["message"]


def test_http_401_is_invalid_key_and_500_is_upstream(monkeypatch):
    _patch_text(monkeypatch, "denied", 401)
    assert get_jeonse_loan_products()["error"]["code"] == "INVALID_KEY"
    _patch_text(monkeypatch, "boom", 500)
    r = get_jeonse_loan_products()
    assert r["error"]["code"] == "UPSTREAM_ERROR" and "SECRET" not in r["error"]["message"]


@pytest.mark.parametrize("text", ["<html>not json", "[]", '{"result": "x"}', '{"nope": 1}'])
def test_garbage_is_upstream_error(monkeypatch, text):
    _patch_text(monkeypatch, text)
    assert get_jeonse_loan_products()["error"]["code"] == "UPSTREAM_ERROR"


def test_upstream_error_hides_url_and_key(fake_timeout):
    r = get_jeonse_loan_products()
    m = r["error"]["message"]
    assert r["error"]["code"] == "UPSTREAM_ERROR"
    assert "http" not in m and "auth" not in m and "TESTKEY" not in m


def test_upstream_failure_logs_type_not_message(fake_timeout, caplog):
    with caplog.at_level("WARNING"):
        get_jeonse_loan_products()
    assert "get_jeonse_loan_products failed: Timeout" in caplog.text
    assert "auth" not in caplog.text and "TESTKEY" not in caplog.text and "http" not in caplog.text


def test_tool_registration_and_run(fake_finlife):
    assert isinstance(FINLIFE_TOOL, Tool) and FINLIFE_TOOL.kind == "external"
    assert FINLIFE_TOOL.name == "get_jeonse_loan_products"
    assert FINLIFE_TOOL.parameters["properties"]["fin_group"]["enum"] == ["bank", "insurance"]
    assert FINLIFE_TOOL.run()["ok"] is True
    assert FINLIFE_TOOL.run(nope=1)["error"]["code"] == "BAD_ARGUMENT"
