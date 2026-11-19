from app.tools.base import ErrorCode, Tool, fail, ok


def test_ok_and_fail_shape():
    assert ok({"a": 1}) == {"ok": True, "data": {"a": 1}}
    assert fail("NO_DATA", "없음") == {"ok": False, "error": {"code": "NO_DATA", "message": "없음"}}
    assert fail(ErrorCode.NO_DATA, "없음")["error"]["code"] == "NO_DATA"  # Enum도 문자열로 나온다


def test_error_codes():
    names = {c.value for c in ErrorCode}
    assert names == {"BAD_ARGUMENT", "INVALID_KEY", "NOT_FOUND", "NO_DATA", "NO_RATE", "NO_INDEX", "UPSTREAM_ERROR"}
    assert ErrorCode.NO_DATA == "NO_DATA"


def test_tool_run_never_raises():
    t = Tool("x", "d", {}, lambda: 1 / 0, "external")
    assert t.run()["error"]["code"] == "UPSTREAM_ERROR"
    assert t.run(bad=1)["error"]["code"] == "BAD_ARGUMENT"


def test_tool_run_passes_through_result_and_hides_exception_text():
    assert Tool("x", "d", {}, lambda a: ok(a), "local").run(a=3) == {"ok": True, "data": 3}

    def leak():
        raise RuntimeError("https://x?serviceKey=SECRET")

    r = Tool("x", "d", {}, leak, "external").run()
    assert "SECRET" not in r["error"]["message"] and "http" not in r["error"]["message"]


def test_tool_failure_logs_exception_type_only(caplog):
    def leak():
        raise RuntimeError("https://x?serviceKey=SECRET")

    def bad_arg(a):
        return None + a  # 내부 버그로 난 TypeError도 종류가 남아야 한다

    with caplog.at_level("WARNING"):
        Tool("leaky", "d", {}, leak, "external").run()
        Tool("buggy", "d", {}, bad_arg, "local").run(a=1)
    assert "tool leaky failed: RuntimeError" in caplog.text
    assert "tool buggy failed: TypeError" in caplog.text
    assert "SECRET" not in caplog.text and "http" not in caplog.text
