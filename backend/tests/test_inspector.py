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
