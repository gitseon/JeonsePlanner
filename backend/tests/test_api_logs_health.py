"""로그·헬스·수명주기·CORS·오류 처리 API 테스트."""
from concurrent.futures import ThreadPoolExecutor

import app.config  # noqa: F401  (.env 를 import 시점에 한 번 읽는다 — 테스트가 환경변수를 바꾸기 전에)
import pytest
from test_regulation import build_index

SCRIPT = [
    ("step_start", "analyze", {}),
    ("tool_call", "execute", {"tool": "molit_rent", "planned": True}),
    ("tool_result", "execute", {"tool": "molit_rent", "ok": True, "error_code": None, "elapsed_ms": 12}),
    ("replan", "judge", {"round": 1, "reason": "후보 없음", "strategy": "widen"}),
    ("step_end", "respond", {}),
]


# ---------- logs ----------

def test_chat_creates_session_log_via_real_logging_agent(client_fake_graph, fake_graphs):
    fake_graphs.kwargs = {"script": SCRIPT}
    sid = client_fake_graph.post("/api/chat", json={"session_id": "s-log1", "message": "마포"}).json()["session_id"]
    assert sid == "s-log1"

    events = client_fake_graph.get("/api/logs/s-log1").json()
    assert [e["seq"] for e in events] == [1, 2, 3, 4, 5]
    assert [e["type"] for e in events] == [s[0] for s in SCRIPT]
    assert events[1]["payload"] == {"tool": "molit_rent", "planned": True} and events[1]["step"] == "execute"
    assert set(events[0]) == {"seq", "ts", "type", "step", "payload"}

    sessions = client_fake_graph.get("/api/logs").json()
    assert len(sessions) == 1
    s = sessions[0]
    assert s["session_id"] == "s-log1" and s["event_count"] == 5 and s["replans"] == 1
    assert s["started_at"] and s["ended_at"]
    assert set(s) == {"session_id", "started_at", "ended_at", "event_count", "replans"}


def test_logs_delete_and_404s(client_fake_graph, fake_graphs):
    fake_graphs.kwargs = {"script": SCRIPT}
    client_fake_graph.post("/api/chat", json={"session_id": "gone", "message": "x"})
    assert client_fake_graph.delete("/api/logs/gone").status_code == 204
    assert client_fake_graph.get("/api/logs/gone").status_code == 404
    assert client_fake_graph.get("/api/logs").json() == []
    assert client_fake_graph.delete("/api/logs/gone").status_code == 404
    assert client_fake_graph.get("/api/logs/never").status_code == 404


def test_logs_no_update_route(client):
    assert client.put("/api/logs/s1", json={}).status_code == 405
    assert client.patch("/api/logs/s1", json={}).status_code == 405
    assert client.post("/api/logs/s1", json={}).status_code == 405
    assert client.put("/api/logs", json={}).status_code == 405
    assert client.patch("/api/logs", json={}).status_code == 405
    assert client.post("/api/logs", json={}).status_code == 405
    assert client.delete("/api/logs").status_code == 405


# ---------- health ----------

def test_health_has_no_values(client, monkeypatch, tmp_path):
    for name, value in (("GMS_KEY", "SECRET-LLM-1"), ("DATA_GO_KR_KEY", "SECRET-DATA-2"),
                        ("FSS_FINLIFE_KEY", "SECRET-FSS-3"), ("ECOS_KEY", "SECRET-ECOS-4")):
        monkeypatch.setenv(name, value)
    chroma = build_index(tmp_path / "chroma")                 # 실제 Chroma(메타데이터 컬렉션에 항목 있음)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(chroma))
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"llm_key": True, "data_go_kr_key": True, "fss_key": True, "ecos_key": True, "rag_index": True}
    assert "SECRET" not in r.text and str(tmp_path) not in r.text


def test_health_reports_missing_keys_and_index(client, monkeypatch, tmp_path):
    for name in ("GMS_KEY", "DATA_GO_KR_KEY", "FSS_FINLIFE_KEY", "ECOS_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(tmp_path / "absent"))
    expected = {"llm_key": False, "data_go_kr_key": False, "fss_key": False, "ecos_key": False, "rag_index": False}
    assert client.get("/api/health").json() == expected
    (tmp_path / "absent").mkdir()                      # 있어도 비어 있으면 색인 없음
    assert client.get("/api/health").json() == expected
    monkeypatch.setenv("GMS_KEY", "k")
    assert client.get("/api/health").json()["llm_key"] is True


def _rag_index(client, monkeypatch, path) -> bool:
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    return client.get("/api/health").json()["rag_index"]


def _tool_says_no_index(monkeypatch, path) -> bool:
    from app.tools.regulation import search_regulations

    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    result = search_regulations("중도상환수수료")        # 색인이 있으면 임베딩 단계에서 키 오류(INVALID_KEY)가 난다
    return result["ok"] is False and result["error"]["code"] == "NO_INDEX"


def test_health_rag_index_false_for_empty_dir(client, monkeypatch, tmp_path):
    (tmp_path / "chroma").mkdir()
    assert _rag_index(client, monkeypatch, tmp_path / "chroma") is False
    assert _tool_says_no_index(monkeypatch, tmp_path / "chroma")


def test_health_rag_index_false_for_dir_with_only_seed_subfolder(client, monkeypatch, tmp_path):
    chroma = tmp_path / "chroma"
    (chroma / "seed").mkdir(parents=True)                       # seed_reglens.py 가 만드는 하위 폴더 — 색인이 아니다
    (chroma / "seed" / "note.txt").write_text("x")
    assert _rag_index(client, monkeypatch, chroma) is False
    assert _tool_says_no_index(monkeypatch, chroma)


def test_health_rag_index_false_for_unreadable_sqlite_file(client, monkeypatch, tmp_path):
    chroma = tmp_path / "chroma"
    chroma.mkdir()
    (chroma / "chroma.sqlite3").write_bytes(b"not a database")
    assert _rag_index(client, monkeypatch, chroma) is False


def test_health_rag_index_false_when_meta_collection_is_empty(client, monkeypatch, tmp_path):
    chroma = build_index(tmp_path / "chroma", meta=[])
    assert _rag_index(client, monkeypatch, chroma) is False
    assert _tool_says_no_index(monkeypatch, chroma)


def test_health_rag_index_true_for_populated_meta_collection_and_tool_agrees(client, monkeypatch, tmp_path):
    chroma = build_index(tmp_path / "chroma")
    assert _rag_index(client, monkeypatch, chroma) is True
    assert not _tool_says_no_index(monkeypatch, chroma)
    assert client.get("/api/health").json()["rag_index"] is True      # 읽기만 한다 — 두 번 불러도 같다


# ---------- lifespan ----------

def test_lifespan_creates_parent_dir_and_db_persists_between_apps(make_client, tmp_path):
    db = tmp_path / "nested" / "deeper" / "planner.db"
    assert not db.parent.exists()
    c1 = make_client(db_path=str(db))
    assert db.parent.is_dir()
    saved = c1.post("/api/plans", json={"title": "유지", "schedule_date": "2026-12-01"}).json()["plan"]
    c1.__exit__(None, None, None)
    c2 = make_client(db_path=str(db))
    assert [p["id"] for p in c2.get("/api/plans").json()] == [saved["id"]]


def test_importing_main_does_not_open_db_or_build_graph():
    import app.main as m

    assert not hasattr(m.app.state, "conn")
    assert not hasattr(m.app.state, "graph_provider")


def test_graph_built_lazily_cached_and_retried_after_key_missing(make_client, fake_graphs):
    from app.agent.llm import LLMKeyMissing

    attempts = {"n": 0}

    def factory(bus, settings):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise LLMKeyMissing("no key")
        return fake_graphs(bus, settings)

    c = make_client(graph_factory=factory)
    c.get("/api/health")
    assert attempts["n"] == 0                           # 채팅이 아닌 요청은 그래프를 만들지 않는다
    first = c.post("/api/chat", json={"message": "hi"}).json()
    assert first["error"]["code"] == "LLM_KEY_MISSING" and attempts["n"] == 1
    assert c.post("/api/chat", json={"message": "hi"}).json()["error"] is None and attempts["n"] == 2
    c.post("/api/chat", json={"message": "hi again"})
    assert attempts["n"] == 2 and fake_graphs.built == 1  # 성공 뒤에는 캐시


# ---------- CORS ----------

@pytest.mark.parametrize("origin", ["http://localhost:5500", "http://127.0.0.1:5500"])
def test_cors_preflight_allows_frontend_origins(client, origin):
    r = client.options("/api/plans", headers={"Origin": origin, "Access-Control-Request-Method": "PUT",
                                                "Access-Control-Request-Headers": "Content-Type"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origin
    assert "PUT" in r.headers["access-control-allow-methods"] and "DELETE" in r.headers["access-control-allow-methods"]
    assert "content-type" in r.headers["access-control-allow-headers"].lower()


def test_cors_rejects_other_origins(client):
    r = client.options("/api/plans", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers
    r = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


# ---------- 500 처리 ----------

def test_unhandled_error_returns_generic_500(client, monkeypatch):
    def boom(self):
        raise RuntimeError("SECRET serviceKey=abc http://x")

    monkeypatch.setattr("app.store.plans.PlanRepo.list", boom)
    r = client.get("/api/plans")
    assert r.status_code == 500
    assert r.json() == {"detail": "서버 오류가 발생했습니다."}
    assert "SECRET" not in r.text and "Traceback" not in r.text


def test_openapi_lists_all_route_groups(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {"/api/health", "/api/chat", "/api/plans", "/api/plans/{plan_id}", "/api/logs",
                        "/api/logs/{session_id}", "/api/logs/{session_id}/verdict"}
    assert set(paths["/api/logs/{session_id}"]) == {"get", "delete"}
    assert set(paths["/api/logs"]) == {"get"}


def test_verdict_for_legacy_logs_saved_result_and_deleted_session(client):
    path = "/api/logs/test-run/verdict"
    assert client.get(path).status_code == 404
    repo = client.app.state.log_repo
    repo.append("test-run", "step_start", "analyze", {}, "2026-11-19")
    assert client.get(path).json()["verdict"] == "undetermined"
    warnings = [{"kind": "REPEATED_CALL", "detail": "중복 조회 1회"}]
    repo.save_verdict("test-run", "anomaly", warnings, "입력 인자를 확인하세요.")
    data = client.get(path).json()
    assert data["verdict"] == "anomaly" and data["warnings"] == warnings
    assert data["diagnosis"] == "입력 인자를 확인하세요."
    repo.append("test-run", "step_start", "analyze", {}, "2026-11-19")
    assert client.get(path).json()["verdict"] == "undetermined"
    assert client.delete("/api/logs/test-run").status_code == 204
    assert client.get(path).status_code == 404


def test_verdict_can_be_read_during_a_chat_turn(client):
    session_id = "active-turn"
    client.app.state.log_repo.append(session_id, "step_start", "analyze", {}, "2026-11-19")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with client.app.state.session_locks.hold(session_id):
            result = pool.submit(client.get, f"/api/logs/{session_id}/verdict").result(timeout=3)

    assert result.status_code == 200
    assert result.json()["verdict"] == "undetermined"
