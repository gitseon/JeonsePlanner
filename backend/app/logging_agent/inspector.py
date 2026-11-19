"""실행 이벤트로 이상 징후를 판정하고 경고가 있는 실행을 진단한다."""
import logging
import re
import threading

from app.agent.executor import cache_key

logger = logging.getLogger(__name__)


def inspect(events: list[dict], max_replan: int) -> dict:
    planned: set[str] = set()
    has_plan = False
    seen: set[str] = set()
    repeated = unplanned = replans = 0
    for event in events:
        kind, step, payload = event["type"], event["step"], event["payload"]
        if kind == "step_end" and step == "plan":
            steps = payload.get("steps") or []
            planned = {cache_key(item["tool"], item.get("args") or {}) for item in steps}
            has_plan |= bool(planned)
        elif kind == "replan":
            replans += 1
        elif kind == "tool_call":
            key = cache_key(payload["tool"], payload.get("args") or {})
            repeated += key in seen
            unplanned += payload.get("planned") is False or key not in planned
            seen.add(key)

    if not has_plan:
        return {"verdict": "undetermined", "warnings": []}
    warnings = []
    if repeated:
        warnings.append({"kind": "REPEATED_CALL", "detail": f"같은 Tool과 인자를 다시 호출한 횟수 {repeated}회"})
    if replans and replans >= max_replan:
        warnings.append({"kind": "EXCESSIVE_REPLAN", "detail": f"재계획 {replans}회, 설정 상한 {max_replan}회"})
    if unplanned:
        warnings.append({"kind": "UNPLANNED_CALL", "detail": f"계획에 없는 Tool 호출 {unplanned}회"})
    verdict = "anomaly" if warnings else "normal" if seen else "undetermined"
    return {"verdict": verdict, "warnings": warnings}


def _event_facts(events: list[dict]) -> str:
    """진단에 필요한 단계와 Tool 식별자만 추린다."""
    facts = []
    for event in events:
        kind, step, payload = event["type"], event["step"], event["payload"]
        if kind == "step_end" and step == "plan":
            tools = ", ".join(item["tool"] for item in payload.get("steps") or [])
            facts.append(f"plan / 라운드 {payload.get('round', 0)} / 예정 Tool: {tools}")
        elif kind == "tool_call":
            facts.append(f"{step} / 호출 {payload['tool']} / 계획 표시 {payload.get('planned')}")
        elif kind == "tool_result":
            outcome = payload.get("error_code") or ("성공" if payload.get("ok") else "실패")
            facts.append(f"{step} / 결과 {payload['tool']} / {outcome}")
        elif kind == "replan":
            facts.append(f"{step} / 재계획 라운드 {payload.get('round')}")
        elif kind == "error":
            facts.append(f"{step} / 실행 오류")
    return "\n".join(facts[-40:])


def _invoke_bounded(llm, prompt: str, timeout: float | None):
    """llm.invoke 를 timeout 초까지만 기다린다. 넘으면 TimeoutError(호출 스레드는 데몬이라 종료를 막지 않는다).

    실제 클라이언트의 제한 시간(LLM_TIMEOUT_SEC)이 남은 스레드를 결국 끝낸다. 호출한 쪽은 기다리지 않는다.
    """
    if timeout is None:
        return llm.invoke(prompt)
    box: dict = {}

    def run() -> None:
        try:
            box["reply"] = llm.invoke(prompt)
        except BaseException as exc:  # noqa: BLE001 - 호출한 스레드로 그대로 넘긴다
            box["error"] = exc

    worker = threading.Thread(target=run, name="log-diagnosis", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError("diagnosis exceeded its time bound")
    if "error" in box:
        raise box["error"]
    return box["reply"]


def diagnose(events: list[dict], warnings: list[dict], llm, timeout: float | None = None) -> str | None:
    """경고가 있는 실행의 원인 후보를 LLM 에게 묻는다. 실패·시간 초과는 None(규칙 판정은 그대로 둔다)."""
    if not warnings:
        return None
    details = "\n".join(f"{warning['kind']} {warning['detail']}" for warning in warnings)
    prompt = ("전세 플래너의 이상 징후에 대해 어느 단계에서 문제가 생겼고 무엇을 점검할지 "
              "한국어 세 문장 이내로 알려 주세요. 확인되지 않은 원인은 단정하지 마세요.\n"
              f"규칙 판정:\n{details}\n실행 단계와 Tool 이력:\n{_event_facts(events)}")
    try:
        reply = _invoke_bounded(llm, prompt, timeout)
        raw = reply.content
        if isinstance(raw, list):
            raw = getattr(reply, "text", None)
        if isinstance(raw, str):
            sentences = re.split(r"(?<=[.!?。！？])\s*|\n+", raw.strip()[:1200])
            sentences = [sentence.strip() for sentence in sentences if sentence.strip()]
            return " ".join(sentences[:3]) or None
    except Exception as exc:
        logger.warning("log diagnosis failed: %s", type(exc).__name__)
    return None
