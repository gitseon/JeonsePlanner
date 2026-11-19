"""실행 이벤트 버스. 에이전트가 단계·도구 호출·판단을 발행하고, 로깅 서브 Agent 등이 구독한다.

버스는 응답 경로를 절대 막지 않는다. 구독자가 예외를 던져도 `publish` 는 삼키고 예외 종류만 로그에 남긴다
(예외 메시지에 키·URL 이 섞일 수 있어서다).

type 은 EVENT_TYPES 중 하나이며, 타입별 payload 규약은 다음과 같다.

- step_end(analyze) : {"intent", "reason", "conditions", "missing"}
- tool_call         : {"tool", "args", "call_id", "planned": bool}
- tool_result       : {"tool", "call_id", "ok", "error_code", "elapsed_ms", "summary"}
                      (원본 응답 금지, 요약만)
- decision          : {"what", "choice", "reason", "by": "llm" | "rule"}
- replan            : {"round", "reason", "strategy"}

step_start, error 와 그 밖의 step_end 는 규약이 정해져 있지 않다. 알 수 없는 type 도 거부하지 않는다 —
로거는 일어난 일을 있는 그대로 기록한다.
"""
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)

EVENT_TYPES = ("step_start", "step_end", "tool_call", "tool_result", "decision", "replan", "error")


@dataclass(frozen=True)
class Event:
    session_id: str
    type: str
    step: str | None
    payload: dict
    ts: str

    @classmethod
    def now(cls, session_id: str, type: str, step: str | None = None, payload: dict | None = None) -> "Event":
        """현재 로컬 시각(초 단위 ISO-8601)을 찍어 이벤트를 만든다."""
        ts = datetime.now().isoformat(timespec="seconds")
        return cls(session_id, type, step, {} if payload is None else payload, ts)


Handler = Callable[[Event], None]


class EventBus:
    def __init__(self):
        self._lock = threading.Lock()
        # (토큰, 핸들러). 같은 핸들러를 두 번 구독해도 구독 해제는 각자 자기 것만 지운다.
        self._subscribers: list[tuple[object, Handler]] = []

    def subscribe(self, handler: Handler) -> Callable[[], None]:
        token = object()
        with self._lock:
            self._subscribers.append((token, handler))

        def unsubscribe() -> None:
            with self._lock:
                self._subscribers = [s for s in self._subscribers if s[0] is not token]

        return unsubscribe

    def publish(self, event: Event) -> None:
        with self._lock:
            snapshot = list(self._subscribers)
        # 잠금 밖에서 호출한다: 핸들러가 구독/해제/재발행을 해도 교착하지 않는다.
        for _, handler in snapshot:
            try:
                handler(event)
            except Exception as e:  # noqa: BLE001 - 구독자 실패는 주 흐름으로 번지지 않는다
                logger.warning("event subscriber failed: %s", type(e).__name__)
