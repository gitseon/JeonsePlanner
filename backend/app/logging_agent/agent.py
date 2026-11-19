"""실행 이벤트를 기록하고 최근 턴의 이상 징후를 규칙으로 판정한다."""
import logging
from collections.abc import Callable

from app.events import Event, EventBus
from app.logging_agent.inspector import diagnose, inspect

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

    def assess(self, session_id: str, max_replan: int, llm) -> dict:
        events = self._repo.get_session(session_id, latest_turn=True)
        verdict = inspect(events, max_replan)
        if not events:
            return verdict
        self._repo.save_verdict(session_id, **verdict)
        if verdict["verdict"] == "anomaly":
            diagnosis = diagnose(events, verdict["warnings"], llm)
            if diagnosis:
                self._repo.save_verdict(session_id, **verdict, diagnosis=diagnosis)
        return verdict
