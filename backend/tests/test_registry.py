import json

from app.tools.base import Tool
from app.tools.registry import TOOLS, catalog, main, run_tool

NAMES = {"search_jeonse_deals", "get_jeonse_loan_products", "get_base_rate", "search_regulations"}


def test_catalog_three_external_tools_and_one_local():
    assert {c["name"] for c in catalog()} == NAMES and len(TOOLS) == 4
    assert set(TOOLS) == NAMES and all(isinstance(t, Tool) for t in TOOLS.values())
    assert {n: t.kind for n, t in TOOLS.items()} == {
        "search_jeonse_deals": "external", "get_jeonse_loan_products": "external", "get_base_rate": "external",
        "search_regulations": "local"}


def test_catalog_shape_exposes_only_name_description_parameters():
    cat = catalog()
    json.dumps(cat, ensure_ascii=False)                       # JSON 직렬화 가능(함수 객체 없음)
    for c in cat:
        assert set(c) == {"name", "description", "parameters"}
        assert c["parameters"]["type"] == "object" and isinstance(c["parameters"]["properties"], dict)
        assert len(c["description"]) > 20                     # "언제 쓰는지" 가 적혀 있다
    by = {c["name"]: c for c in cat}
    assert by["search_jeonse_deals"]["parameters"]["required"] == ["gu"]
    assert by["get_jeonse_loan_products"]["parameters"]["properties"]["fin_group"]["enum"] == ["bank", "insurance"]
    assert by["search_regulations"]["parameters"]["required"] == ["question"]
    assert "기준금리" in by["get_base_rate"]["description"] and "개별 상품 금리" in by["get_base_rate"]["description"]


def test_run_unknown_tool():
    r = run_tool("nope", {})
    assert r["ok"] is False and r["error"]["code"] == "BAD_ARGUMENT"
    assert "nope" in r["error"]["message"]


def test_run_known_tools_with_args(fake_ecos, frozen_today):
    r = run_tool("get_base_rate", {"months": 3})        # 날짜 고정(2026-11-19)
    assert [p["month"] for p in r["data"]["series"]] == ["2026-09", "2026-10", "2026-11"]   # months 가 전달됐다
    assert fake_ecos.calls[0]["url"].split("/")[-3:-1] == ["202608", "202611"]
    assert run_tool("search_jeonse_deals", {"gu": "판교구"})["error"]["code"] == "BAD_ARGUMENT"


def test_run_loan_tool_via_registry(fake_finlife):
    r = run_tool("get_jeonse_loan_products", {"fin_group": "insurance"})
    assert r["ok"] and r["data"]["fin_group"] == "insurance"
    assert fake_finlife.calls[0]["params"]["topFinGrpNo"] == "050000"


def test_run_tool_bad_args_never_raise(fake_ecos, frozen_today):
    assert run_tool("get_base_rate", {"nope": 1})["error"]["code"] == "BAD_ARGUMENT"
    r = run_tool("get_base_rate", None)                                  # None 은 인자 없음 → 기본 12개월
    assert r["ok"] is True and len(r["data"]["series"]) == 12 and r["data"]["latest"]["month"] == "2026-11"
    assert run_tool("get_base_rate", "months=3")["error"]["code"] == "BAD_ARGUMENT"
    assert run_tool(None, {})["error"]["code"] == "BAD_ARGUMENT"


def test_main_prints_catalog_and_calls_without_keys(monkeypatch, capsys):
    for k in ("DATA_GO_KR_KEY", "FSS_FINLIFE_KEY", "ECOS_KEY"):
        monkeypatch.delenv(k, raising=False)
    main()
    out = capsys.readouterr().out
    for name in NAMES:
        assert name in out
    assert "INVALID_KEY" in out and "BAD_ARGUMENT" in out
    assert "search_regulations" in out
