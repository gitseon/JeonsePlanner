"""로깅 서브 Agent. 이벤트를 받아 실행 로그 저장소에 그대로 적는다.

규칙 기반으로만 동작한다 — LLM 을 부르지 않고, 어떤 LLM 라이브러리도 가져오지 않는다.
기록이 실패해도 예외를 밖으로 내보내지 않는다(주 Agent 의 응답을 깨뜨리지 않기 위해).
"""
import logging
from collections.abc import Callable

from app.events import Event, EventBus

logger = logging.getLogger(__name__)


class LoggingAgent:
    def __init__(self, repo):
        self._repo = repo
        self.failures = 0

    def handle(self, event: Event) -> None:
        try:
            self._repo.append(event.session_id, event.type, event.step, event.payload, event.ts)
        except Exception as e:  # noqa: BLE001 - DB 오류·직렬화 오류 모두 삼킨다
            self.failures += 1
            logger.warning("logging agent failed to record event: %s", type(e).__name__)

    def attach(self, bus: EventBus) -> Callable[[], None]:
        return bus.subscribe(self.handle)
