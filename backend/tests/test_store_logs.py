import threading

from app.store.logs import LogRepo


def test_logs_ordered_isolated(logs):
    logs.append("s1", "step_start", "analyze", {}, "t1")
    logs.append("s2", "step_start", "analyze", {}, "t1")
    logs.append("s1", "step_end", "analyze", {"intent": "plan"}, "t2")
    assert [e["seq"] for e in logs.get_session("s1")] == [1, 2]
    assert len(logs.get_session("s2")) == 1
    assert logs.get_session("s2")[0]["seq"] == 1


def test_event_fields_and_payload_roundtrip(logs):
    payload = {"intent": "계획", "n": 3, "nested": {"a": [1, 2]}}
    logs.append("s1", "step_end", "analyze", payload, "2026-11-19T10:00:00")
    (e,) = logs.get_session("s1")
    assert e["session_id"] == "s1" and e["type"] == "step_end" and e["step"] == "analyze"
    assert e["ts"] == "2026-11-19T10:00:00"
    assert e["payload"] == payload


def test_payload_stored_as_unescaped_json(conn, logs):
    logs.append("s1", "t", None, {"msg": "한글"}, "t1")
    raw = conn.execute("SELECT payload, step FROM run_events").fetchone()
    assert raw["payload"] == '{"msg": "한글"}'
    assert raw["step"] is None


def test_get_unknown_session_empty(logs):
    assert logs.get_session("nope") == []


def test_no_update_on_logs():
    assert not hasattr(LogRepo, "update")
    assert not [n for n in dir(LogRepo) if n.startswith("update")]


def test_list_sessions_summary_and_order(logs):
    logs.append("old", "step_start", "analyze", {}, "t1")
    logs.append("old", "step_end", "analyze", {}, "t2")
    logs.append("new", "step_start", "analyze", {}, "t3")
    logs.append("new", "replan", None, {}, "t4")
    logs.append("new", "replan", None, {}, "t5")
    logs.append("new", "done", None, {}, "t6")
    assert logs.list_sessions() == [
        {"session_id": "new", "started_at": "t3", "ended_at": "t6", "event_count": 4, "replans": 2},
        {"session_id": "old", "started_at": "t1", "ended_at": "t2", "event_count": 2, "replans": 0},
    ]


def test_list_sessions_orders_by_latest_activity(logs):
    logs.append("a", "x", None, {}, "t1")
    logs.append("b", "x", None, {}, "t2")
    logs.append("a", "x", None, {}, "t3")  # a 가 더 최근에 활동
    assert [s["session_id"] for s in logs.list_sessions()] == ["a", "b"]


def test_list_sessions_empty(logs):
    assert logs.list_sessions() == []


def test_delete_session(logs):
    logs.append("s1", "x", None, {}, "t1")
    logs.append("s1", "x", None, {}, "t2")
    logs.append("s2", "x", None, {}, "t1")
    assert logs.delete_session("s1") is True
    assert logs.get_session("s1") == []
    assert len(logs.get_session("s2")) == 1
    assert logs.delete_session("s1") is False


def test_seq_restarts_after_delete(logs):
    logs.append("s1", "x", None, {}, "t1")
    logs.delete_session("s1")
    logs.append("s1", "x", None, {}, "t2")
    assert [e["seq"] for e in logs.get_session("s1")] == [1]


def test_concurrent_append_assigns_unique_sequential_seq(conn):
    repo_a, repo_b = LogRepo(conn), LogRepo(conn)  # 같은 연결을 공유하는 두 저장소
    threads_n, per_thread = 8, 25
    errors = []

    def worker(i):
        repo = repo_a if i % 2 else repo_b
        try:
            for j in range(per_thread):
                repo.append("shared", "tick", None, {"w": i, "j": j}, f"t{i}-{j}")
        except Exception as exc:  # pragma: no cover - 실패 시 아래 단언에서 드러난다
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    events = repo_a.get_session("shared")
    assert [e["seq"] for e in events] == list(range(1, threads_n * per_thread + 1))
    # 한 스레드가 낸 이벤트는 호출 순서대로 seq 가 증가한다
    for i in range(threads_n):
        js = [e["payload"]["j"] for e in events if e["payload"]["w"] == i]
        assert js == list(range(per_thread))
