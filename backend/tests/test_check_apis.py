import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_apis  # noqa: E402
from check_apis import parse_molit  # noqa: E402

GATEWAY_ERR = (
    "<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>"
    "<returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"
    "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"
)


def xml(code="000", items="<item><aptNm>A</aptNm></item>", total="250"):
    code_tag = f"<resultCode>{code}</resultCode>" if code is not None else ""
    return (f"<response><header>{code_tag}<resultMsg>OK</resultMsg></header>"
            f"<body><items>{items}</items><totalCount>{total}</totalCount></body></response>")


def test_gateway_error_fails():
    r = parse_molit(GATEWAY_ERR)
    assert not r["ok"] and "returnReasonCode" in r["msg"]


def test_normal_ok_and_reports_total_count():
    r = parse_molit(xml())
    assert r["ok"] and r["total"] == "250" and "totalCount=250" in r["msg"] and len(r["items"]) == 1


def test_missing_result_code_fails():
    assert not parse_molit(xml(code=None))["ok"]


def test_bad_result_code_fails():
    assert not parse_molit(xml(code="99"))["ok"]


def test_zero_items_fails():
    assert not parse_molit(xml(items="", total="0"))["ok"]


def test_json_ok_and_missing_code():
    ok = '{"response":{"header":{"resultCode":"000"},"body":{"items":{"item":[{"aptNm":"A"}]},"totalCount":7}}}'
    r = parse_molit(ok)
    assert r["ok"] and r["total"] == "7"
    bad = '{"response":{"header":{},"body":{"items":{"item":[{"aptNm":"A"}]},"totalCount":7}}}'
    assert not parse_molit(bad)["ok"]
    gw = '{"OpenAPI_ServiceResponse":{"cmmMsgHeader":{"returnReasonCode":"30"}}}'
    assert not parse_molit(gw)["ok"]


def test_finlife_diagnostics_do_not_store_or_print_product_data(monkeypatch, tmp_path, capsys):
    data = {"result": {"err_cd": "000", "baseList": [{"fin_prdt_nm": "sample-private-product"}],
                       "optionList": [{"lend_rate_max": 4}]}}
    response = SimpleNamespace(text="sample-private-product", json=lambda: data)
    monkeypatch.setattr(check_apis, "safe_get", lambda *args: response)
    monkeypatch.setattr(check_apis, "FIXTURES", tmp_path)

    check_apis.check_fss(SimpleNamespace(fss_finlife_key="test-key"))

    output = capsys.readouterr().out
    assert "baseList=1" in output and "optionList=1" in output
    assert "sample-private-product" not in output
    assert list(tmp_path.iterdir()) == []
