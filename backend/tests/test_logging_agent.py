import logging
import sqlite3
from pathlib import Path

from app import logging_agent
from app.events import Event, EventBus
from app.logging_agent import LoggingAgent


def ev(session_id="s1", type="step_start", step="analyze", payload=None, ts="2026-11-19T10:00:00"):
    return Event(session_id, type, step, payload if payload is not None else {}, ts)


class BrokenRepo:
    def append(self, *a, **kw):
        raise RuntimeError("db down")


def test_logging_agent_appends_in_order(logs):
    agent = LoggingAgent(logs)
    call_payload = {"tool": "molit", "args": {"a": 1}, "call_id": "c1", "planned": True}
    agent.handle(ev("s1", "step_start", "analyze", {}, "2026-11-19T10:00:00"))
    agent.handle(ev("s1", "tool_call", "search", call_payload, "2026-11-19T10:00:01"))
    agent.handle(ev("s2", "error", None, {"code": "X"}, "2026-11-19T10:00:02"))
    agent.handle(ev("s1", "step_end", "analyze", {"intent": "대출"}, "2026-11-19T10:00:03"))
    s1 = logs.get_session("s1")
    assert [(e["seq"], e["type"], e["step"], e["ts"]) for e in s1] == [
        (1, "step_start", "analyze", "2026-11-19T10:00:00"),
        (2, "tool_call", "search", "2026-11-19T10:00:01"),
        (3, "step_end", "analyze", "2026-11-19T10:00:03"),
    ]
    assert s1[1]["payload"] == call_payload
    assert s1[2]["payload"] == {"intent": "대출"}
    s2 = logs.get_session("s2")
    assert [(e["seq"], e["type"], e["step"], e["payload"]) for e in s2] == [(1, "error", None, {"code": "X"})]
    assert agent.failures == 0


def test_logging_agent_swallows_db_failure():
    a = LoggingAgent(BrokenRepo())
    a.handle(ev("s1"))
    assert a.failures == 1


def test_logging_agent_swallows_real_sqlite_integrity_error(conn, logs):
    """실제 LogRepo 가 sqlite3.IntegrityError 를 던져도 삼키고 센다."""
    agent = LoggingAgent(logs)
    conn.execute("DROP TABLE run_events")
    conn.execute(
        "CREATE TABLE run_events (id INTEGER PRIMARY KEY, session_id TEXT NOT NULL, seq INTEGER, ts TEXT, "
        "type TEXT CHECK (type = 'step_start'), step TEXT, payload TEXT)"
    )
    agent.handle(ev("s1", "step_start"))
    agent.handle(ev("s1", "error"))  # CHECK 위반 -> sqlite3.IntegrityError
    agent.handle(ev("s1", "step_start"))
    assert agent.failures == 1
    assert len(logs.get_session("s1")) == 2


def test_logging_agent_integrity_error_from_repo_is_counted():
    class Repo:
        def append(self, *a, **kw):
            raise sqlite3.IntegrityError("constraint")

    a = LoggingAgent(Repo())
    a.handle(ev())
    a.handle(ev())
    assert a.failures == 2


def test_logging_agent_logs_exception_type_only(caplog):
    class Repo:
        def append(self, *a, **kw):
            raise RuntimeError("secret-payload-xyz")

    with caplog.at_level(logging.WARNING):
        LoggingAgent(Repo()).handle(ev())
    assert "RuntimeError" in caplog.text
    assert "secret-payload-xyz" not in caplog.text


def test_logging_agent_unserializable_payload_counted_not_raised(logs):
    agent = LoggingAgent(logs)
    agent.handle(ev("s1", payload={"x": object()}))
    assert agent.failures == 1
    assert logs.get_session("s1") == []


def test_attach_receives_published_events_and_unsubscribe_stops(logs):
    bus, agent = EventBus(), LoggingAgent(logs)
    unsub = agent.attach(bus)
    bus.publish(ev("s1", "step_start"))
    unsub()
    bus.publish(ev("s1", "step_end"))
    assert [e["type"] for e in logs.get_session("s1")] == ["step_start"]


def test_broken_agent_does_not_stop_working_agent_on_same_bus(logs):
    bus = EventBus()
    broken, working = LoggingAgent(BrokenRepo()), LoggingAgent(logs)
    broken.attach(bus)
    working.attach(bus)
    bus.publish(ev("s1", "decision", None, {"what": "w", "choice": "c", "reason": "r", "by": "rule"}))
    assert broken.failures == 1
    assert working.failures == 0
    assert [e["type"] for e in logs.get_session("s1")] == ["decision"]


def test_two_logging_agents_both_record_to_their_repos(conn):
    from app.store.db import connect, init_db
    from app.store.logs import LogRepo

    other = connect(":memory:")
    init_db(other)
    try:
        bus = EventBus()
        r1, r2 = LogRepo(conn), LogRepo(other)
        LoggingAgent(r1).attach(bus)
        LoggingAgent(r2).attach(bus)
        bus.publish(ev("s1", "replan", None, {"round": 1, "reason": "x", "strategy": "y"}))
        assert len(r1.get_session("s1")) == 1
        assert len(r2.get_session("s1")) == 1
    finally:
        other.close()


def test_logging_agent_has_no_llm_import():
    src = Path(logging_agent.agent.__file__).read_text(encoding="utf-8")
    assert "langchain" not in src and "openai" not in src and "langgraph" not in src
