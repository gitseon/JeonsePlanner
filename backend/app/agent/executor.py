"""계획 실행(execute 노드의 본체). 캐시 재사용·라운드 누적·호출 이벤트 발행·실패 기록을 맡는다.

이벤트에는 Tool 원본 응답을 싣지 않고 짧은 요약 문자열만 싣는다(F3012·F3010).
"""
import copy
import json
import time
import uuid
from collections.abc import Callable

SEARCH = "search_jeonse_deals"
PRODUCTS = "get_jeonse_loan_products"
BASE_RATE = "get_base_rate"
REGULATIONS = "search_regulations"
UNAVAILABLE_CODES = ("INVALID_KEY", "UPSTREAM_ERROR")   # 다시 해도 결과가 같은 실패 → 재계획하지 않는다

Emit = Callable[[str, dict], None]


def cache_key(tool: str, args: dict) -> str:
    return f"{tool}:{json.dumps(args, sort_keys=True, ensure_ascii=False)}"


def merge_by_id(acc: list[dict], new: list[dict], key: str) -> list[dict]:
    """acc 뒤에 new 중 처음 보는 id 만 덧붙인 새 목록(같은 매물·상품을 두 번 세지 않는다)."""
    seen = {r.get(key) for r in acc}
    out = list(acc)
    for r in new:
        if isinstance(r, dict) and r.get(key) not in seen:
            seen.add(r.get(key))
            out.append(r)
    return out


def _error_code(result) -> str:
    err = result.get("error") if isinstance(result, dict) else None
    code = err.get("code") if isinstance(err, dict) else None
    return code if isinstance(code, str) and code else "UPSTREAM_ERROR"


def summarize_result(tool: str, result: dict) -> str:
    """tool_result 이벤트·근거 목록에 싣는 짧은 요약. 실패면 오류 코드만."""
    if not (isinstance(result, dict) and result.get("ok") is True):
        return _error_code(result)
    data = result.get("data") or {}
    if tool == SEARCH:
        return f"전세 {len(data.get('deals') or [])}건"
    if tool == PRODUCTS:
        return f"대출 상품 {len(data.get('products') or [])}건"
    if tool == BASE_RATE:
        latest = data.get("latest") or {}
        rate = latest.get("rate")
        return f"기준금리 {rate:.2f}%" if isinstance(rate, (int, float)) else "기준금리 확인"
    if tool == REGULATIONS:
        return f"근거 {len(data.get('sources') or [])}건 ({data.get('coverage')})"
    return "성공"


def call_tool(tool: str, args: dict, tool_runner, emit: Emit) -> tuple[dict, str | None, str]:
    """Tool을 호출하고 원본 응답 대신 결과 요약만 이벤트에 남긴다."""
    call_id = uuid.uuid4().hex[:12]
    emit("tool_call", {"tool": tool, "args": args, "call_id": call_id, "planned": True})
    started = time.perf_counter()
    result = tool_runner(tool, copy.deepcopy(args))
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    ok = isinstance(result, dict) and result.get("ok") is True
    summary = summarize_result(tool, result)
    code = None if ok else summary
    emit("tool_result", {"tool": tool, "call_id": call_id, "ok": ok, "error_code": code,
                         "elapsed_ms": elapsed_ms, "summary": summary})
    return result, code, summary


def _compact_base_rate(data: dict) -> dict | None:
    latest = data.get("latest") if isinstance(data, dict) else None
    if not isinstance(latest, dict) or "rate" not in latest or "month" not in latest:
        return None
    return {"month": latest["month"], "rate": latest["rate"], "changed_recently": bool(data.get("changed_recently"))}


def execute_steps(steps: list[dict], state: dict, tool_runner, emit: Emit) -> tuple[dict, dict]:
    """steps 를 차례로 실행하고 (상태 갱신, step_end 요약)을 돌려준다.

    캐시에 같은 호출이 있으면 부르지 않고 decision 이벤트만 남긴다. 실패는 기록하고 다음 단계로 진행한다(F3007).
    tool_runner 자체가 던진 예외는 잡지 않는다(노드가 error 이벤트를 남기고 다시 던진다).
    """
    cache = dict(state.get("tool_cache") or {})
    deals = list(state.get("deals") or [])
    products = list(state.get("products") or [])
    base_rate = state.get("base_rate")
    errors = list(state.get("tool_errors") or [])
    evidence = list(state.get("evidence") or [])
    notes = list(state.get("data_notes") or [])
    calls = reused = 0
    round_errors: list[dict] = []

    for step in steps:
        tool, args = step["tool"], step.get("args") or {}
        key = cache_key(tool, args)
        if key in cache:
            reused += 1
            emit("decision", {"what": "reuse_cached_tool_result", "choice": tool,
                              "reason": "이미 조회한 결과 재사용", "by": "rule"})
            continue
        calls += 1
        result, code, summary = call_tool(tool, args, tool_runner, emit)
        cache[key] = result
        evidence.append({"tool": tool, "summary": summary})
        if code is not None:
            errors.append({"tool": tool, "code": code})
            round_errors.append({"tool": tool, "code": code})
            continue
        data = result.get("data") or {}
        if tool == SEARCH:
            deals = merge_by_id(deals, data.get("deals") or [], "deal_id")
            note = data.get("note")
            if isinstance(note, str) and note and note not in notes:
                notes.append(note)
        elif tool == PRODUCTS:
            products = merge_by_id(products, data.get("products") or [], "product_id")
        elif tool == BASE_RATE:
            base_rate = _compact_base_rate(data) or base_rate

    update = {"tool_cache": cache, "deals": deals, "products": products, "base_rate": base_rate,
              "tool_errors": errors, "evidence": evidence, "data_notes": notes}
    stats = {"calls": calls, "reused": reused, "errors": round_errors}
    return update, stats


def is_unavailable(update: dict) -> bool:
    """필수 데이터가 하나도 없고 그 Tool 이 키 오류·외부 오류로 실패했으면 True(재계획해도 결과가 같다)."""
    failed = {(e["tool"], e["code"]) for e in update.get("tool_errors") or []}

    def down(tool: str) -> bool:
        return any((tool, c) in failed for c in UNAVAILABLE_CODES)

    return (not update.get("deals") and down(SEARCH)) or (not update.get("products") and down(PRODUCTS))
