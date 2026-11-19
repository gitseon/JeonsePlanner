"""F3020 통합 경로: 실제 EventBus + LoggingAgent(LogRepo) + build_graph(assess_run=agent.assess).

가짜 LLM·가짜 tool_runner 만 쓴다(네트워크·실제 LLM 없음). 그래프가 발행하는 실제 이벤트 모양이
저장소를 거쳐(JSON 왕복) 검사기에 닿아 판정이 나오는 전체 경로를 시험한다.
"""
import json
from types import SimpleNamespace

import pytest

from app.agent import graph as graph_mod
from app.agent.graph import build_graph, run_turn
from app.api import deps
from app.events.bus import EventBus
from app.logging_agent.agent import LoggingAgent
from app.logging_agent.inspector import inspect

from test_graph import TODAY, FakeLLM, deal, default_tools, plan_req

DIAGNOSIS_REPLY = "재계획이 상한까지 반복됐습니다. 조건과 탐색 범위를 점검하세요."


@pytest.fixture
def make_run(logs):
    """분석 결과·매물 → (graph, llm, calls, log_agent). 버스에는 LoggingAgent 하나만 붙는다.

    assess_run: "agent"(기본, agent.assess) | None | 직접 만든 함수."""

    def make(analysis, *, deals=None, max_replan=3, assess_run="agent", reply=DIAGNOSIS_REPLY):
        calls: list[dict] = []
        handler = default_tools(deals=deals)

        def tool_runner(name, args):
            calls.append({"tool": name, "args": json.loads(json.dumps(args))})
            return handler(name, args)

        llm = FakeLLM([analysis], reply=reply)
        bus = EventBus()
        agent = LoggingAgent(logs)
        agent.attach(bus)
        hook = agent.assess if assess_run == "agent" else assess_run
        g = build_graph(llm, llm, bus, SimpleNamespace(max_replan=max_replan), tool_runner=tool_runner,
                        today_fn=lambda: TODAY, assess_run=hook)
        return g, llm, calls, agent

    return make


def state_of(g, sid):
    return g.get_state({"configurable": {"thread_id": sid}}).values


# ---------- 행복 경로 ----------

def test_happy_path_is_normal_without_any_diagnosis_call(make_run, logs):
    g, llm, calls, agent = make_run(plan_req(), deals=[deal("A", 300_000_000)])
    res = run_turn(g, "s1", "마포구 전세 3억, 자기자금 8천, 월 100만")
    assert res["recommendations"] and res["stop_reason"] is None
    assert [c["tool"] for c in calls] == ["search_jeonse_deals", "get_jeonse_loan_products", "get_base_rate"]
    assert state_of(g, "s1")["run_verdict"] == {"verdict": "normal", "warnings": []}
    stored = logs.get_verdict("s1")
    assert stored["verdict"] == "normal" and stored["warnings"] == [] and stored["diagnosis"] is None
    assert llm.chat_prompts == []                        # 진단(일반 invoke)은 불리지 않았다 — 분석은 structured 호출
    assert agent.failures == 0


# ---------- 재계획 상한 ----------

def test_replan_limit_is_anomaly_with_exactly_one_diagnosis_call(make_run, logs):
    g, llm, calls, agent = make_run(plan_req(monthly_cap_won=100_000), deals="all_expensive")
    res = run_turn(g, "s1", "...")
    assert res["stop_reason"] == "REPLAN_LIMIT" and res["replans"] == 3
    verdict = state_of(g, "s1")["run_verdict"]
    assert verdict["verdict"] == "anomaly"
    assert [w["kind"] for w in verdict["warnings"]] == ["EXCESSIVE_REPLAN"]
    assert len(llm.chat_prompts) == 1                    # 진단 LLM 호출 정확히 1번
    assert "EXCESSIVE_REPLAN" in llm.chat_prompts[0]
    stored = logs.get_verdict("s1")
    assert stored["verdict"] == "anomaly" and stored["diagnosis"] == DIAGNOSIS_REPLY
    assert [w["kind"] for w in stored["warnings"]] == ["EXCESSIVE_REPLAN"]


def test_diagnosis_failure_keeps_rule_verdict_and_answer(make_run, logs):
    g, llm, _, _ = make_run(plan_req(monthly_cap_won=100_000), deals="all_expensive")
    llm.chat_error = RuntimeError("gateway down key=SECRET")
    res = run_turn(g, "s1", "...")
    assert res["stop_reason"] == "REPLAN_LIMIT"
    stored = logs.get_verdict("s1")
    assert stored["verdict"] == "anomaly" and stored["diagnosis"] is None


# ---------- assess_run 이 터져도 답은 나간다 ----------

def test_assess_run_that_raises_still_returns_an_answer(make_run, logs, caplog):
    def boom(session_id, max_replan, llm):
        raise RuntimeError("assessment broke key=SECRETKEY123")

    g, _, _, _ = make_run(plan_req(), deals=[deal("A", 300_000_000)], assess_run=boom)
    with caplog.at_level("WARNING"):
        res = run_turn(g, "s1", "마포구 전세")
    assert res["recommendations"] and res["disclaimer"]
    assert state_of(g, "s1")["run_verdict"] is None
    assert logs.get_verdict("s1") is None
    assert "RuntimeError" in caplog.text and "SECRETKEY123" not in caplog.text


# ---------- 실제 그래프 이벤트 모양을 검사기에 ----------

def test_inspector_on_real_happy_path_events(make_run, logs):
    g, _, _, _ = make_run(plan_req(), deals=[deal("A", 300_000_000)], assess_run=None)
    run_turn(g, "s1", "마포구 전세")
    events = logs.get_session("s1", latest_turn=True)
    plan_end = next(e for e in events if e["type"] == "step_end" and e["step"] == "plan")
    assert plan_end["payload"]["steps"][0]["args"] == {"gu": "마포구", "months": 3, "deposit_max_won": 300_000_000}
    assert all(e["payload"]["planned"] is True for e in events if e["type"] == "tool_call")
    assert inspect(events, 3) == {"verdict": "normal", "warnings": []}


def test_inspector_on_real_replan_events_has_no_false_positives(make_run, logs):
    g, _, calls, _ = make_run(plan_req(monthly_cap_won=100_000), deals="all_expensive", assess_run=None)
    run_turn(g, "s1", "...")
    events = logs.get_session("s1", latest_turn=True)
    verdict = inspect(events, 3)
    kinds = [w["kind"] for w in verdict["warnings"]]
    assert verdict["verdict"] == "anomaly" and kinds == ["EXCESSIVE_REPLAN"]    # UNPLANNED_CALL·REPEATED_CALL 오탐 없음
    keys = [json.dumps(c, sort_keys=True) for c in calls]
    assert len(keys) == len(set(keys))                                         # 라운드마다 인자가 달랐다
    assert inspect(events, 4) == {"verdict": "normal", "warnings": []}          # 상한이 더 크면 같은 이벤트가 정상


# ---------- 운영 배선 ----------

def test_default_graph_factory_passes_assess_run(monkeypatch):
    import app.agent.llm as llm_mod

    seen = {}

    def fake_build(llm_fast, llm_chat, bus, settings, **kwargs):
        seen.update(llm_fast=llm_fast, llm_chat=llm_chat, bus=bus, settings=settings, kwargs=kwargs)
        return "GRAPH"

    monkeypatch.setattr(graph_mod, "build_graph", fake_build)
    monkeypatch.setattr(llm_mod, "get_chat_model", lambda settings, fast=False: "llm-fast" if fast else "llm-chat")
    sentinel, bus, settings = object(), EventBus(), object()
    assert deps.default_graph_factory(bus, settings, assess_run=sentinel) == "GRAPH"
    assert seen["kwargs"] == {"assess_run": sentinel}
    assert seen["bus"] is bus and seen["settings"] is settings
    assert (seen["llm_fast"], seen["llm_chat"]) == ("llm-fast", "llm-chat")
    assert deps.default_graph_factory(bus, settings) == "GRAPH" and seen["kwargs"] == {"assess_run": None}


def test_create_app_default_factory_is_wired_to_its_logging_agent(make_client, monkeypatch):
    import app.agent.llm as llm_mod

    seen = {}

    def fake_build(llm_fast, llm_chat, bus, settings, **kwargs):
        seen.update(assess_run=kwargs.get("assess_run"), bus=bus)
        return "GRAPH"

    monkeypatch.setattr(graph_mod, "build_graph", fake_build)
    monkeypatch.setattr(llm_mod, "get_chat_model", lambda settings, fast=False: object())
    client = make_client(graph_factory=None)          # create_app(db_path=":memory:", graph_factory=None)
    assert client.app.state.graph_provider.get() == "GRAPH"
    hook = seen["assess_run"]
    assert getattr(hook, "__func__", None) is LoggingAgent.assess            # 로깅 Agent 의 assess 가 묶여 있다
    assert isinstance(hook.__self__, LoggingAgent)
    assert seen["bus"] is client.app.state.bus


def test_default_wiring_end_to_end_stores_verdict(make_client, monkeypatch):
    """POST /api/chat → 기본 공장 → 실제 build_graph(가짜 LLM·Tool) → 로깅 Agent 판정이 /api/logs/{id}/verdict 에 나온다."""
    import app.agent.llm as llm_mod

    handler = default_tools(deals="all_expensive")
    llm = FakeLLM([plan_req(monthly_cap_won=100_000)], reply=DIAGNOSIS_REPLY)
    real_build = graph_mod.build_graph
    monkeypatch.setattr(graph_mod, "build_graph", lambda *a, **kw: real_build(
        *a, **kw, tool_runner=lambda name, args: handler(name, args), today_fn=lambda: TODAY))
    monkeypatch.setattr(llm_mod, "get_chat_model", lambda settings, fast=False: llm)
    settings = SimpleNamespace(max_replan=3, db_path=":memory:", diagnosis_timeout_sec=5)
    client = make_client(graph_factory=None, settings=settings)
    r = client.post("/api/chat", json={"session_id": "e2e", "message": "마포구 전세"})
    assert r.status_code == 200 and r.json()["stop_reason"] == "REPLAN_LIMIT"
    v = client.get("/api/logs/e2e/verdict").json()
    assert v["verdict"] == "anomaly" and v["diagnosis"] == DIAGNOSIS_REPLY
    assert [w["kind"] for w in v["warnings"]] == ["EXCESSIVE_REPLAN"]
    assert len(llm.chat_prompts) == 1
