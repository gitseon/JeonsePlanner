from types import SimpleNamespace

import pytest

from app.logging_agent.agent import LoggingAgent
from app.logging_agent.inspector import inspect
from app.store.db import connect, init_db
from app.store.logs import LogRepo


def event(event_type, step, **payload):
    return {"type": event_type, "step": step, "payload": payload}


PLAN = event("step_end", "plan", steps=[{"tool": "search", "args": {"a": 1, "b": 2}}])
CALL = event("tool_call", "execute", tool="search", args={"b": 2, "a": 1}, planned=True)


@pytest.mark.parametrize(("extra", "kind"), [
    ([CALL, CALL], "REPEATED_CALL"),
    ([event("replan", "judge", round=i) for i in range(1, 4)], "EXCESSIVE_REPLAN"),
    ([event("tool_call", "execute", tool="search", args={"a": 1, "b": 2}, planned=False)], "UNPLANNED_CALL"),
    ([event("tool_call", "execute", tool="unexpected", args={}, planned=True)], "UNPLANNED_CALL"),
])
def test_anomaly_types(extra, kind):
    result = inspect([PLAN, *extra], 3)
    assert result["verdict"] == "anomaly"
    assert [warning["kind"] for warning in result["warnings"]] == [kind]


@pytest.mark.parametrize("events", [[], [CALL], [PLAN]])
def test_missing_plan_is_undetermined(events):
    assert inspect(events, 3) == {"verdict": "undetermined", "warnings": []}


def test_normal_when_call_matches_plan_with_reordered_args():
    assert inspect([PLAN, CALL], 3) == {"verdict": "normal", "warnings": []}


def test_assessment_uses_only_current_turn_and_preserves_rule_verdict_on_llm_failure():
    conn = connect(":memory:")
    try:
        init_db(conn)
        repo = LogRepo(conn)
        agent = LoggingAgent(repo)
        calls = []

        def diagnose(prompt):
            calls.append(prompt)
            assert repo.get_verdict("sid")["verdict"] == "anomaly"
            assert "예정 Tool: search" in prompt and "execute / 호출 search" in prompt
            assert '"a"' not in prompt and '"b"' not in prompt
            raise RuntimeError("private value")

        for entries in ([PLAN, CALL, CALL], [PLAN, CALL]):
            for entry in (event("step_start", "analyze"), *entries):
                repo.append("sid", entry["type"], entry["step"], entry["payload"], "2026-11-19")
            result = agent.assess("sid", 3, SimpleNamespace(invoke=diagnose))
            assert repo.get_verdict("sid")["verdict"] == result["verdict"]
            assert repo.get_verdict("sid")["diagnosis"] is None

        assert len(calls) == 1
        assert result == {"verdict": "normal", "warnings": []}
        assert repo.delete_session("sid")
        assert repo.get_verdict("sid") is None
    finally:
        conn.close()


# ---------- 진단 호출 시간 제한 ----------

ANOMALY_EVENTS = [event("step_start", "analyze"), PLAN, CALL, CALL]


def _seed(repo, events):
    for entry in events:
        repo.append("sid", entry["type"], entry["step"], entry["payload"], "2026-11-19")


def test_diagnosis_that_blocks_is_bounded_and_rule_verdict_is_kept(caplog):
    import logging
    import threading
    import time

    conn = connect(":memory:")
    release = threading.Event()
    try:
        init_db(conn)
        repo = LogRepo(conn)
        agent = LoggingAgent(repo, diagnosis_timeout_sec=0.2)
        _seed(repo, ANOMALY_EVENTS)

        def hang(prompt):
            release.wait(10)
            return SimpleNamespace(content="너무 늦은 진단")

        with caplog.at_level(logging.WARNING):
            started = time.monotonic()
            result = agent.assess("sid", 3, SimpleNamespace(invoke=hang))
            elapsed = time.monotonic() - started
        assert elapsed < 2.0
        assert result["verdict"] == "anomaly"
        stored = repo.get_verdict("sid")
        assert stored["verdict"] == "anomaly" and stored["diagnosis"] is None
        assert "TimeoutError" in caplog.text and "너무 늦은" not in caplog.text
    finally:
        release.set()
        conn.close()


def test_diagnosis_within_bound_is_still_stored():
    conn = connect(":memory:")
    try:
        init_db(conn)
        repo = LogRepo(conn)
        agent = LoggingAgent(repo, diagnosis_timeout_sec=5)
        _seed(repo, ANOMALY_EVENTS)
        agent.assess("sid", 3, SimpleNamespace(invoke=lambda p: SimpleNamespace(content="같은 호출이 반복됐습니다.")))
        assert repo.get_verdict("sid")["diagnosis"] == "같은 호출이 반복됐습니다."
    finally:
        conn.close()
