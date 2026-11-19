"""POST /api/chat. 가짜 그래프만 쓴다 — LLM·네트워크 호출 없음."""
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import app.config  # noqa: F401  (.env 를 import 시점에 한 번 읽는다 — 테스트가 환경변수를 바꾸기 전에)
import pytest
from helpers import FakeGraph

from app.agent.respond import DISCLAIMER

KEY_MISSING = {"code": "LLM_KEY_MISSING", "message": "LLM API 키(GMS_KEY)가 설정되지 않았습니다. backend/.env를 확인하세요."}
INTERNAL = {"code": "INTERNAL", "message": "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요."}

ANSWER = {
    "text": "후보 1건입니다.", "recommendations": [{"apt_nm": "래미안", "deposit_won": 300_000_000}],
    "excluded": [{"apt_nm": "X", "reasons": ["limit"]}], "criteria": {"max_deposit_won": 310_000_000},
    "base_rate": {"month": "202611", "rate": 2.5, "changed_recently": False}, "evidence": [{"title": "근거"}],
    "data_notes": ["최근 6개월 실거래 기준"], "clarify": [], "clarify_questions": [], "stop_reason": None,
    "error_notice": None, "tool_errors": [], "disclaimer": DISCLAIMER,
}


def test_chat_returns_full_answer_and_generated_session(client_fake_graph, fake_graphs):
    fake_graphs.kwargs = {"answer": ANSWER, "replan_round": 2,
                          "script": [("replan", "judge", {"round": 1}), ("replan", "judge", {"round": 2})]}
    r = client_fake_graph.post("/api/chat", json={"message": "  마포구 전세 3억  "})
    assert r.status_code == 200
    b = r.json()
    assert re.fullmatch(r"[0-9a-f]{32}", b["session_id"])
    assert fake_graphs.graph.calls == [(b["session_id"], "마포구 전세 3억")]   # 공백은 다듬어 전달
    for key in ("text", "recommendations", "excluded", "criteria", "base_rate", "evidence", "data_notes",
                "clarify", "clarify_questions", "stop_reason", "error_notice", "tool_errors", "disclaimer"):
        assert b[key] == ANSWER[key], key
    assert b["conditions"] == {"gu": "마포구"} and b["replans"] == 2 and b["intent"] == "plan"
    assert b["sources"] == [] and b["error"] is None
    assert [(s["seq"], s["type"], s["round"]) for s in b["steps"]] == [(1, "replan", 1), (2, "replan", 2)]
    assert set(b) == {"session_id", "text", "recommendations", "excluded", "criteria", "base_rate", "evidence",
                      "data_notes", "clarify", "clarify_questions", "stop_reason", "error_notice", "tool_errors",
                      "disclaimer", "conditions", "steps", "replans", "intent", "error", "sources"}


def test_chat_returns_regulation_sources(client_fake_graph, fake_graphs):
    sources = [{"number": 2, "source_type": "법령 본문", "title": "은행업감독규정",
                "articles": "제28조의2", "url": "https://www.law.go.kr/행정규칙/은행업감독규정"}]
    fake_graphs.kwargs = {"answer": {"text": "답변 [근거 2]", "sources": sources}}

    response = client_fake_graph.post("/api/chat", json={"message": "중도상환수수료 규정이 있어?"})

    assert response.status_code == 200
    assert response.json()["sources"] == sources


def test_session_id_is_kept_and_graph_shared_across_requests(client_fake_graph, fake_graphs):
    for _ in range(2):
        r = client_fake_graph.post("/api/chat", json={"session_id": "abc_DEF-123", "message": "hi"})
        assert r.json()["session_id"] == "abc_DEF-123"
    assert fake_graphs.built == 1
    assert fake_graphs.graph.calls == [("abc_DEF-123", "hi")] * 2


@pytest.mark.parametrize("bad", ["a b", "a/b", "가나", "x" * 65, "", "../x"])
def test_bad_session_id_422(client_fake_graph, bad):
    assert client_fake_graph.post("/api/chat", json={"session_id": bad, "message": "hi"}).status_code == 422


def test_session_id_64_chars_ok(client_fake_graph):
    assert client_fake_graph.post("/api/chat", json={"session_id": "x" * 64, "message": "hi"}).status_code == 200


@pytest.mark.parametrize("message", ["", "   ", "\n\t", "가" * 501])
def test_bad_message_422(client_fake_graph, fake_graphs, message):
    assert client_fake_graph.post("/api/chat", json={"message": message}).status_code == 422
    assert fake_graphs.built == 0


def test_message_500_chars_ok_and_missing_message_422(client_fake_graph):
    assert client_fake_graph.post("/api/chat", json={"message": "가" * 500}).status_code == 200
    assert client_fake_graph.post("/api/chat", json={}).status_code == 422


def test_steps_map_events_with_round_across_replan(client_fake_graph, fake_graphs):
    fake_graphs.kwargs = {"replan_round": 2, "script": [
        ("step_start", "plan", {}),
        ("tool_call", "execute", {"tool": "molit_rent", "planned": True}),
        ("tool_result", "execute",
         {"tool": "molit_rent", "ok": False, "error_code": "UPSTREAM_ERROR", "elapsed_ms": 30}),
        ("replan", "judge", {"round": 1, "reason": "r", "strategy": "widen"}),
        ("tool_call", "execute", {"tool": "finlife", "planned": False}),
        ("tool_result", "execute", {"tool": "finlife", "ok": True, "error_code": None, "elapsed_ms": 7}),
        ("replan", "judge", {"round": 2, "reason": "r", "strategy": "adjacent"}),
        ("decision", "judge", {"what": "replan", "choice": "stop"}),
    ]}
    b = client_fake_graph.post("/api/chat", json={"message": "x"}).json()
    steps = b["steps"]
    assert [s["seq"] for s in steps] == list(range(1, 9))
    assert [s["type"] for s in steps] == ["step_start", "tool_call", "tool_result", "replan", "tool_call",
                                          "tool_result", "replan", "decision"]
    assert [s["round"] for s in steps] == [0, 0, 0, 1, 1, 1, 2, 2]
    assert [s["step"] for s in steps][:3] == ["plan", "execute", "execute"]
    assert steps[0] == {"seq": 1, "type": "step_start", "step": "plan", "tool": None, "ok": None,
                        "error_code": None, "elapsed_ms": None, "round": 0}
    assert steps[1]["tool"] == "molit_rent" and steps[1]["ok"] is None
    assert steps[2] == {"seq": 3, "type": "tool_result", "step": "execute", "tool": "molit_rent", "ok": False,
                        "error_code": "UPSTREAM_ERROR", "elapsed_ms": 30, "round": 0}
    assert steps[5]["tool"] == "finlife" and steps[5]["ok"] is True and steps[5]["elapsed_ms"] == 7
    assert steps[3]["tool"] is None and steps[7]["tool"] is None
    assert b["replans"] == 2


def test_replans_counts_replan_events_of_this_turn(client_fake_graph, fake_graphs):
    fake_graphs.kwargs = {"script": [("replan", "judge", {"round": 1}), ("replan", "judge", {"round": 2})]}
    assert client_fake_graph.post("/api/chat", json={"message": "x"}).json()["replans"] == 2


def test_steps_do_not_cross_between_concurrent_sessions(make_client, fake_graphs):
    """두 세션 요청이 동시에 진행 중일 때(배리어로 겹침 보장) 각자 자기 이벤트만 받는다."""
    barrier = threading.Barrier(2)
    fake_graphs.kwargs = {"barrier": barrier, "script": [
        ("step_start", "analyze", {}),
        ("tool_call", "execute", {"tool": "t", "planned": True}),
        ("step_end", "respond", {}),
    ]}
    c = make_client(graph_factory=fake_graphs)

    def go(sid):
        return c.post("/api/chat", json={"session_id": sid, "message": "m"}).json()

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(go, ["sess-a", "sess-b"])
    for body, sid in ((a, "sess-a"), (b, "sess-b")):
        assert body["session_id"] == sid
        assert [s["seq"] for s in body["steps"]] == [1, 2, 3]
        assert [s["type"] for s in body["steps"]] == ["step_start", "tool_call", "step_end"]
    for sid in ("sess-a", "sess-b"):                     # 로그도 세션별로 섞이지 않는다
        assert len(c.get(f"/api/logs/{sid}").json()) == 3


def test_other_session_events_do_not_leak_into_steps_or_replans(make_client, fake_graphs):
    from app.events import Event

    fake_graphs.kwargs = {"script": [("step_start", "analyze", {})]}
    c = make_client(graph_factory=fake_graphs)
    c.post("/api/chat", json={"session_id": "warm", "message": "x"})   # 그래프 생성
    graph = fake_graphs.graph
    original = graph.invoke

    def noisy(inp, config=None, **kw):
        graph.bus.publish(Event.now("intruder", "replan", "judge", {"round": 5}))
        graph.bus.publish(Event.now("intruder", "tool_call", "execute", {"tool": "zzz"}))
        return original(inp, config, **kw)

    graph.invoke = noisy
    b = c.post("/api/chat", json={"session_id": "mine", "message": "x"}).json()
    assert [s["type"] for s in b["steps"]] == ["step_start"]
    assert b["steps"][0]["round"] == 0 and b["replans"] == 0


def test_collector_unsubscribes_after_success_and_failure(client_fake_graph, fake_graphs):
    fake_graphs.kwargs = {"script": [("step_start", "analyze", {})]}
    bus = client_fake_graph.app.state.bus
    assert len(bus._subscribers) == 1                    # 로깅 Agent 만
    client_fake_graph.post("/api/chat", json={"message": "x"})
    assert len(bus._subscribers) == 1
    fake_graphs.graph.error = RuntimeError("x")
    assert client_fake_graph.post("/api/chat", json={"message": "x"}).json()["error"] == INTERNAL
    assert len(bus._subscribers) == 1                    # 실패한 턴 뒤에도 해제된다


def _assert_key_missing_body(r):
    assert r.status_code == 200
    b = r.json()
    assert b["error"] == KEY_MISSING
    assert b["text"] == "" and b["recommendations"] == [] and b["steps"] == [] and b["replans"] == 0
    assert b["disclaimer"] is None and len(b["session_id"]) == 32


def test_chat_without_llm_key(client):
    """공용 client 는 그래프 공장이 LLMKeyMissing 을 던진다(환경의 키와 무관)."""
    _assert_key_missing_body(client.post("/api/chat", json={"message": "hi"}))


def test_default_client_never_reaches_real_llm_even_if_key_is_set(client, monkeypatch):
    monkeypatch.setenv("GMS_KEY", "x-not-a-real-key")
    monkeypatch.setenv("GMS_BASE_URL", "http://127.0.0.1:9/never-called/")
    _assert_key_missing_body(client.post("/api/chat", json={"message": "hi"}))


def test_default_factory_without_llm_key(make_client, monkeypatch):
    """기본 공장(실제 LLM 공장)을 쓰되 키를 지워서, 네트워크 전에 LLM_KEY_MISSING 으로 끝나는 경로를 확인한다."""
    monkeypatch.delenv("GMS_KEY", raising=False)
    _assert_key_missing_body(make_client().post("/api/chat", json={"message": "hi"}))


# ---------- 같은 세션의 턴은 직렬화된다 ----------

class GatedGraph(FakeGraph):
    """invoke 의 시작·끝을 순서대로 기록한다. 첫 호출은 release 가 풀릴 때까지 안에서 기다린다."""

    def __init__(self, bus, **kw):
        super().__init__(bus, **kw)
        self.order: list[tuple[str, str]] = []
        self._order_lock = threading.Lock()
        self.first_inside = threading.Event()
        self.release = threading.Event()

    def invoke(self, inp, config=None, **kw):
        msg = inp["message"]
        with self._order_lock:
            self.order.append(("start", msg))
        if msg == "first":
            self.first_inside.set()
            assert self.release.wait(10)
        try:
            return super().invoke(inp, config, **kw)
        finally:
            with self._order_lock:
                self.order.append(("end", msg))


def _wait_until(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


def test_same_session_turns_run_one_at_a_time(make_client):
    graphs: list[GatedGraph] = []

    def factory(bus, settings):
        g = GatedGraph(bus, script=[("step_start", "analyze", {}), ("replan", "judge", {"round": 1})],
                       replan_round=1)
        graphs.append(g)
        return g

    c = make_client(graph_factory=factory)
    locks = c.app.state.session_locks

    def go(msg):
        return c.post("/api/chat", json={"session_id": "same", "message": msg}).json()

    with ThreadPoolExecutor(2) as pool:
        f1 = pool.submit(go, "first")
        assert graphs or _wait_until(lambda: graphs)
        assert graphs[0].first_inside.wait(10)
        f2 = pool.submit(go, "second")
        # 두 번째 요청이 잠금 앞에서 기다리는 것이 관찰될 때까지(= 요청 2 개가 이 세션에 걸려 있다) 기다린다
        assert _wait_until(lambda: locks.pending("same") == 2)
        assert graphs[0].order == [("start", "first")]       # 첫 턴이 끝나기 전에는 두 번째가 시작하지 않는다
        graphs[0].release.set()
        r1, r2 = f1.result(timeout=10), f2.result(timeout=10)

    assert graphs[0].order == [("start", "first"), ("end", "first"), ("start", "second"), ("end", "second")]
    for r in (r1, r2):
        assert r["error"] is None
        assert [(s["seq"], s["type"]) for s in r["steps"]] == [(1, "step_start"), (2, "replan")]
        assert r["replans"] == 1
    # 로그 seq 도 턴별로 이어진다(섞이지 않는다)
    events = c.get("/api/logs/same").json()
    assert [e["type"] for e in events] == ["step_start", "replan", "step_start", "replan"]
    assert [e["seq"] for e in events] == [1, 2, 3, 4]
    assert len(locks) == 0


def test_different_sessions_do_not_block_each_other(make_client, fake_graphs):
    barrier = threading.Barrier(2)       # 두 요청이 동시에 그래프 안에 있어야만 통과 — 직렬화되면 BrokenBarrierError
    fake_graphs.kwargs = {"barrier": barrier, "script": [("step_start", "analyze", {})]}
    c = make_client(graph_factory=fake_graphs)

    def go(sid):
        return c.post("/api/chat", json={"session_id": sid, "message": "m"}).json()

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(go, ["one", "two"]))
    assert [r["error"] for r in results] == [None, None]
    assert [len(r["steps"]) for r in results] == [1, 1]
    assert len(c.app.state.session_locks) == 0


def test_session_lock_registry_empty_after_requests_and_lock_released_on_error(make_client, fake_graphs):
    fake_graphs.kwargs = {"script": [("step_start", "analyze", {})], "error": RuntimeError("boom")}
    c = make_client(graph_factory=fake_graphs)
    locks = c.app.state.session_locks
    assert c.post("/api/chat", json={"session_id": "e", "message": "x"}).json()["error"] == INTERNAL
    assert len(locks) == 0 and locks.pending("e") == 0
    fake_graphs.graph.error = None                       # 같은 세션의 다음 요청이 막히지 않고 처리된다
    r = c.post("/api/chat", json={"session_id": "e", "message": "x"})
    assert r.json()["error"] is None and len(r.json()["steps"]) == 1
    assert len(locks) == 0


def test_session_locks_unit():
    from app.api.deps import SessionLocks

    locks = SessionLocks()
    with locks.hold("a"):
        with locks.hold("b"):                            # 다른 세션은 막지 않는다
            assert len(locks) == 2 and locks.pending("a") == 1
    assert len(locks) == 0
    with pytest.raises(ValueError):
        with locks.hold("a"):
            raise ValueError("x")
    assert len(locks) == 0


def test_internal_error_not_leaked(make_client, fake_graphs, caplog):
    fake_graphs.kwargs = {"error": RuntimeError("SECRET serviceKey=abc http://x"),
                          "script": [("step_start", "analyze", {}), ("tool_call", "execute", {"tool": "molit_rent"})]}
    c = make_client(graph_factory=fake_graphs)
    caplog.set_level(logging.DEBUG)
    r = c.post("/api/chat", json={"message": "x"})
    assert r.status_code == 200
    b = r.json()
    assert b["error"] == INTERNAL and b["text"] == ""
    assert [s["type"] for s in b["steps"]] == ["step_start", "tool_call"]   # 거기까지의 단계는 돌려준다
    for leak in ("SECRET", "serviceKey", "http", "Traceback", "RuntimeError"):
        assert leak not in r.text, leak
    app_logs = [rec for rec in caplog.records if rec.name.startswith("app")]
    assert [rec.getMessage() for rec in app_logs if rec.levelno >= logging.WARNING] == ["chat failed: RuntimeError"]
    for rec in app_logs:
        assert "SECRET" not in rec.getMessage() and "serviceKey" not in rec.getMessage()
        assert rec.exc_info is None


def test_malformed_graph_result_is_internal_error(make_client, fake_graphs):
    fake_graphs.kwargs = {"answer": {"text": "ok", "recommendations": "not-a-list"}}
    c = make_client(graph_factory=fake_graphs)
    assert c.post("/api/chat", json={"message": "x"}).json()["error"] == INTERNAL


def test_graph_factory_unexpected_error_is_internal(make_client):
    def factory(bus, settings):
        raise RuntimeError("SECRET")

    r = make_client(graph_factory=factory).post("/api/chat", json={"message": "x"})
    assert r.status_code == 200 and r.json()["error"] == INTERNAL and "SECRET" not in r.text
