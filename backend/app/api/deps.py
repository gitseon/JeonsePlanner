"""라우터가 쓰는 의존성. 모두 `request.app.state`(lifespan 이 채운다)에서 꺼내므로 테스트가 앱 단위로 갈아 끼울 수 있다."""
import threading
from collections.abc import Callable

from fastapi import Request

from app.config import Settings, get_settings
from app.events import EventBus
from app.store.logs import LogRepo
from app.store.plans import PlanRepo


class GraphProvider:
    """그래프를 처음 필요할 때 한 번만 만든다(모든 세션이 하나를 공유 — 세션 구분은 thread_id).

    만들기에 실패하면(예: LLM 키 없음) 아무것도 저장하지 않아서, 나중에 키를 넣으면 다시 시도한다.
    """

    def __init__(self, factory: Callable, bus: EventBus, settings_fn: Callable[[], Settings]):
        self._factory = factory
        self._bus = bus
        self._settings_fn = settings_fn
        self._lock = threading.Lock()
        self._graph = None

    def get(self):
        with self._lock:
            if self._graph is None:
                self._graph = self._factory(self._bus, self._settings_fn())
            return self._graph


def default_graph_factory(bus: EventBus, settings: Settings):
    """실제 LLM 으로 그래프를 만든다. 키가 없으면 get_chat_model 이 LLMKeyMissing 을 던진다."""
    from app.agent.graph import build_graph
    from app.agent.llm import get_chat_model

    return build_graph(get_chat_model(settings, fast=True), get_chat_model(settings), bus, settings)


def current_settings(request: Request) -> Settings:
    """주입된 설정이 없으면 요청마다 환경변수를 다시 읽는다(키를 나중에 넣어도 반영)."""
    return request.app.state.settings_override or get_settings()


def get_plan_repo(request: Request) -> PlanRepo:
    return request.app.state.plan_repo


def get_log_repo(request: Request) -> LogRepo:
    return request.app.state.log_repo


def get_bus(request: Request) -> EventBus:
    return request.app.state.bus


def get_graph_provider(request: Request) -> GraphProvider:
    return request.app.state.graph_provider
