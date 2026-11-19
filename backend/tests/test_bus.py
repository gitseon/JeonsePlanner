import dataclasses
import logging
import re
import threading

import pytest

from app.events import EVENT_TYPES, Event, EventBus


def ev(session_id="s1", type="step_start", step="analyze", payload=None):
    return Event(session_id, type, step, payload or {}, "2026-11-19T10:00:00")


def test_event_types_constant():
    assert EVENT_TYPES == ("step_start", "step_end", "tool_call", "tool_result", "decision", "replan", "error")


def test_event_fields_and_order():
    assert [f.name for f in dataclasses.fields(Event)] == ["session_id", "type", "step", "payload", "ts"]


def test_event_now_stamps_iso_seconds_local_timestamp():
    e = Event.now("s1", "decision")
    assert (e.session_id, e.type, e.step, e.payload) == ("s1", "decision", None, {})
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", e.ts)


def test_event_now_keeps_step_and_payload_and_does_not_share_default_payload():
    e = Event.now("s1", "tool_call", step="search", payload={"tool": "molit"})
    assert (e.step, e.payload) == ("search", {"tool": "molit"})
    a, b = Event.now("s1", "error"), Event.now("s1", "error")
    a.payload["x"] = 1
    assert b.payload == {}


def test_event_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        ev().type = "error"


def test_publish_without_subscribers():
    EventBus().publish(ev("s1"))


def test_subscriber_receives_event_and_order_is_subscription_order():
    bus, seen = EventBus(), []
    bus.subscribe(lambda e: seen.append(("a", e.type)))
    bus.subscribe(lambda e: seen.append(("b", e.type)))
    bus.publish(ev(type="step_end"))
    assert seen == [("a", "step_end"), ("b", "step_end")]


def test_failing_subscriber_isolated():
    bus, got = EventBus(), []
    bus.subscribe(lambda e: 1 / 0)
    bus.subscribe(got.append)
    bus.publish(ev("s1"))
    assert len(got) == 1


def test_failing_subscriber_logs_exception_type_only(caplog):
    bus = EventBus()

    def boom(e):
        raise ValueError("secret-key-12345")

    bus.subscribe(boom)
    with caplog.at_level(logging.WARNING):
        bus.publish(ev())
    assert "event subscriber failed: ValueError" in caplog.text
    assert "secret-key-12345" not in caplog.text


def test_unsubscribe_stops_delivery_and_is_idempotent():
    bus, got = EventBus(), []
    unsub = bus.subscribe(got.append)
    bus.publish(ev())
    unsub()
    unsub()
    bus.publish(ev())
    assert len(got) == 1


def test_same_handler_subscribed_twice_unsubscribes_independently():
    bus, got = EventBus(), []
    u1 = bus.subscribe(got.append)
    bus.subscribe(got.append)
    u1()
    u1()  # 두 번째 호출이 다른 구독을 지우면 안 된다
    bus.publish(ev())
    assert len(got) == 1


def test_unsubscribe_during_delivery_does_not_break_iteration():
    bus, got = EventBus(), []
    holder = {}

    def first(e):
        got.append("first")
        holder["unsub"]()

    holder["unsub"] = bus.subscribe(first)
    bus.subscribe(lambda e: got.append("second"))
    bus.publish(ev())
    assert got == ["first", "second"]
    bus.publish(ev())
    assert got == ["first", "second", "second"]


def test_subscribe_during_delivery_takes_effect_next_publish():
    bus, got = EventBus(), []
    bus.subscribe(lambda e: bus.subscribe(lambda e2: got.append("late")) if not got else None)
    bus.publish(ev())  # 첫 발행: 구독자 추가만, "late" 는 아직 호출되지 않는다
    assert got == []
    bus.publish(ev())
    assert got == ["late"]


def test_handler_may_publish_without_deadlock():
    bus, got = EventBus(), []

    def relay(e):
        if e.type == "step_start":
            bus.publish(ev(type="step_end"))

    bus.subscribe(relay)
    bus.subscribe(lambda e: got.append(e.type))
    bus.publish(ev(type="step_start"))
    assert got == ["step_end", "step_start"]


def test_concurrent_publish_and_subscribe():
    bus, count, lock = EventBus(), [0], threading.Lock()

    def handler(e):
        with lock:
            count[0] += 1

    bus.subscribe(handler)

    def work():
        for _ in range(50):
            unsub = bus.subscribe(lambda e: None)
            bus.publish(ev())
            unsub()

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert count[0] == 8 * 50
