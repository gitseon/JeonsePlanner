"""LangGraph 메인 Agent 루프: analyze → plan → execute → judge → (재계획 | respond).

- 매 노드는 진입·종료를 step_start/step_end 로, Tool 호출은 tool_call/tool_result 로, 흐름을 바꾸는 판단은 decision 으로
  발행한다(F3012). 발행하는 쪽은 구독자를 모른다 — 로깅 Agent·저장소를 import 하지 않는다.
- 대화 기억은 체크포인터(thread_id=session_id)에 conditions·history 만 남긴다. Tool 원본은 respond 가 비운다(F3010).
"""
import copy
import logging
from dataclasses import asdict
from datetime import date

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agent.analyze import analyze, merge_conditions, missing_for_plan
from app.agent.executor import REGULATIONS, call_tool, execute_steps, is_unavailable
from app.agent.judge import evaluate
from app.agent.planning import build_plan
from app.agent.respond import (
    INSUFFICIENT, NO_INDEX_TEXT, RAG_FAILED_TEXT, RAG_NOTICE, build_rag_prompt, compose_answer,
    finish_regulation_answer, summarize_turn, usage_reply,
)
from app.agent.state import Conditions, PlannerState
from app.events.bus import Event, EventBus
from app.tools.registry import run_tool
from app.tools.regulation import MAX_QUESTION_CHARS

logger = logging.getLogger(__name__)

HISTORY_TURNS = 5
REPLAN_REASON = "조건을 충족하는 후보가 없음"
STRATEGIES = {1: "기간 확대(6개월)", 2: "인접 구 탐색", 3: "금융권 확대(보험)"}
RECURSION_LIMIT = 100


def publish(bus: EventBus, session_id: str, type_: str, step: str | None, payload: dict | None = None) -> None:
    """payload 를 깊은 복사해 발행한다 — 발행 뒤 상태가 바뀌어도 이미 발행한 사실은 바뀌지 않는다."""
    bus.publish(Event.now(session_id, type_, step, copy.deepcopy(payload) if payload else {}))


def _fresh_turn() -> dict:
    """턴마다 초기화하는 값(conditions·history 는 여기 없다 — 턴을 넘어 유지)."""
    return {"plan": [], "tool_cache": {}, "deals": [], "products": [], "base_rate": None, "fits": [], "excluded": [],
            "criteria": {}, "replan_round": 0, "stop_reason": None, "missing": [], "tool_errors": [],
            "evidence": [], "data_notes": [], "reply_text": None, "answer": {},
            "regulation_question": None, "rag_notice": None, "sources": [], "run_verdict": None}


def _conditions(state: dict) -> Conditions:
    return Conditions(**(state.get("conditions") or {}))


def _pending_question(state: dict) -> str | None:
    """직전 턴이 되묻기로 끝났으면 그 질문들(" / "로 연결). 초기화 전 상태(직전 턴의 answer)에서 읽는다.

    직전 턴이 정상 답변이었거나 오류로 끝나 answer 가 비어 있으면 None — 오래된 질문을 다시 보내지 않는다.
    """
    answer = state.get("answer") or {}
    questions = answer.get("clarify_questions") or []
    if not answer.get("clarify") or not questions:
        return None
    return " / ".join(questions)


def build_graph(llm_fast, llm_chat, bus: EventBus, settings, tool_runner=run_tool, checkpointer=None,
                today_fn=date.today, *, assess_run=None):
    """컴파일된 그래프. checkpointer가 없으면 메모리 체크포인터를 사용한다."""

    def node(name: str):
        def deco(fn):
            def wrapped(state: PlannerState) -> dict:
                sid = state.get("session_id")

                def emit(type_: str, payload: dict) -> None:
                    publish(bus, sid, type_, name, payload)

                emit("step_start", {})
                try:
                    update, end_payload = fn(state, emit)
                except Exception as e:
                    emit("error", {"node": name, "type": type(e).__name__})    # 종류만 — 메시지에 키·URL 이 섞일 수 있다
                    raise
                emit("step_end", end_payload)
                return update

            wrapped.__name__ = name
            return wrapped

        return deco

    @node("analyze")
    def analyze_node(state, emit):
        prev = _conditions(state) if state.get("conditions") else None
        analysis = analyze(state["message"], prev, llm_fast, today_fn(), _pending_question(state))
        if analysis.intent == "plan":
            merged = merge_conditions(prev, analysis.conditions)
            missing = missing_for_plan(merged)
        else:   # 규정 질문·인사는 계획 조건을 바꾸지 않는다
            merged = prev or Conditions()
            missing = []
        cond = merged.model_dump()
        emit("decision", {"what": "intent", "choice": analysis.intent, "reason": analysis.reason, "by": "llm"})
        update = {**_fresh_turn(), "conditions": cond, "intent": analysis.intent,
                  "intent_reason": analysis.reason, "missing": missing}
        if analysis.intent == "regulation":
            question = (analysis.question or "").strip() or state["message"].strip()
            update["regulation_question"] = question[:MAX_QUESTION_CHARS]
        return update, {"intent": analysis.intent, "reason": analysis.reason, "conditions": cond, "missing": missing}

    @node("plan")
    def plan_node(state, emit):
        rnd = state.get("replan_round", 0)
        steps = [asdict(s) for s in build_plan(_conditions(state), rnd)]
        return {"plan": steps}, {"round": rnd, "steps": steps}

    @node("execute")
    def execute_node(state, emit):
        update, stats = execute_steps(state.get("plan") or [], state, tool_runner, emit)
        if is_unavailable(update):
            update["stop_reason"] = "TOOL_UNAVAILABLE"
            emit("decision", {"what": "replan", "choice": "stop",
                              "reason": "외부 데이터 조회 불가(재시도해도 같은 결과)", "by": "rule"})
        return update, {"round": state.get("replan_round", 0), **stats}

    @node("judge")
    def judge_node(state, emit):
        c = _conditions(state)
        fits, excluded, criteria = evaluate(state.get("deals") or [], state.get("products") or [], c)
        update = {"fits": fits, "excluded": excluded, "criteria": criteria}
        rnd = state.get("replan_round", 0)
        if not fits:
            nxt = rnd + 1
            if rnd < settings.max_replan and build_plan(c, nxt):
                strategy = STRATEGIES.get(nxt, "탐색 범위 확대")
                emit("replan", {"round": nxt, "reason": REPLAN_REASON, "strategy": strategy})
                emit("decision", {"what": "replan", "choice": "replan", "reason": REPLAN_REASON, "by": "rule"})
                update["replan_round"] = nxt
            else:
                reason = "재계획 상한 도달" if rnd >= settings.max_replan else "더 시도할 탐색 전략 없음"
                emit("decision", {"what": "replan", "choice": "stop", "reason": reason, "by": "rule"})
                update["stop_reason"] = "REPLAN_LIMIT"
        return update, {"round": rnd, "fits": len(fits), "excluded": len(excluded)}

    @node("rag")
    def rag_node(state, emit):
        question = state["regulation_question"]
        result, code, summary = call_tool(REGULATIONS, {"question": question}, tool_runner, emit)
        update = {"evidence": [{"tool": REGULATIONS, "summary": summary}], "regulation_question": None}
        if code is not None:
            notice = RAG_NOTICE.get(code, RAG_NOTICE["UPSTREAM_ERROR"])
            update.update(reply_text=NO_INDEX_TEXT if code == "NO_INDEX" else notice, rag_notice=notice,
                          tool_errors=[{"tool": REGULATIONS, "code": code}])
            return update, {"available": False, "error_code": code}

        data = result["data"]
        sources = data["sources"]
        coverage = data["coverage"]
        text, cited = INSUFFICIENT, []
        if sources:
            try:
                reply = llm_chat.invoke(build_rag_prompt(question, sources))
                raw = reply.content
                if isinstance(raw, list):
                    raw = getattr(reply, "text", None)
                text, cited = finish_regulation_answer(raw, sources, coverage)
            except Exception as e:
                logger.warning("regulation answer failed: %s", type(e).__name__)
                text = RAG_FAILED_TEXT
        update.update(reply_text=text, sources=cited)
        return update, {"available": True, "coverage": coverage, "cited_sources": len(cited)}

    @node("respond")
    def respond_node(state, emit):
        s = dict(state)
        if assess_run is not None:
            try:
                s["run_verdict"] = assess_run(s["session_id"], settings.max_replan, llm_chat)
            except Exception as exc:
                logger.warning("log assessment failed: %s", type(exc).__name__)
        if s.get("intent") == "other":
            s["reply_text"] = usage_reply(llm_fast, s.get("message") or "")
        answer = compose_answer(s)
        history = list(state.get("history") or [])
        history.append({"user": state.get("message") or "", "summary": summarize_turn(s)})
        update = {"answer": answer, "history": history[-HISTORY_TURNS:], "reply_text": s.get("reply_text"),
                  "run_verdict": s.get("run_verdict"),
                  # 원본 Tool 응답은 턴이 끝나면 버린다(답변에는 요약·판정 결과만 남아 있다)
                  "tool_cache": {}, "deals": [], "products": [], "base_rate": None}
        return update, {"stop_reason": answer["stop_reason"], "recommendations": len(answer["recommendations"])}

    def after_analyze(state) -> str:
        intent = state.get("intent")
        if intent == "regulation":
            return "rag"
        if intent != "plan" or state.get("missing"):
            return "respond"
        return "plan"

    def after_execute(state) -> str:
        return "respond" if state.get("stop_reason") else "judge"

    def after_judge(state) -> str:
        return "respond" if state.get("fits") or state.get("stop_reason") else "plan"

    g = StateGraph(PlannerState)
    g.add_node("analyze", analyze_node)
    g.add_node("plan", plan_node)
    g.add_node("execute", execute_node)
    g.add_node("judge", judge_node)
    g.add_node("rag", rag_node)
    g.add_node("respond", respond_node)
    g.add_edge(START, "analyze")
    g.add_conditional_edges("analyze", after_analyze, {"plan": "plan", "rag": "rag", "respond": "respond"})
    g.add_edge("plan", "execute")
    g.add_conditional_edges("execute", after_execute, {"judge": "judge", "respond": "respond"})
    g.add_conditional_edges("judge", after_judge, {"plan": "plan", "respond": "respond"})
    g.add_edge("rag", "respond")
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer if checkpointer is not None else MemorySaver())


def run_turn(graph, session_id: str, message: str) -> dict:
    """한 턴 실행. 체크포인트는 턴이 끝날 때만 저장해(durability='exit') 중간 Tool 원본이 기록에 남지 않게 한다."""
    config = {"configurable": {"thread_id": session_id}, "recursion_limit": RECURSION_LIMIT}
    final = graph.invoke({"session_id": session_id, "message": message}, config, durability="exit")
    answer = final.get("answer") or {}
    return {**answer, "conditions": dict(final.get("conditions") or {}),
            "replans": final.get("replan_round", 0), "intent": final.get("intent")}
