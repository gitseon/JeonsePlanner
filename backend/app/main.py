"""FastAPI 앱. 실행: backend 폴더에서 `uvicorn app.main:app`.

앱을 만들 때(import)는 DB 도 LLM 도 건드리지 않는다. DB 연결·이벤트 버스·로깅 Agent 는 lifespan 에서,
그래프(LLM)는 첫 채팅 요청에서 만든다.
"""
import logging
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import chat, health, logs, plans
from app.api.deps import GraphProvider, SessionLocks, default_graph_factory
from app.config import Settings, get_settings
from app.events import EventBus
from app.logging_agent.agent import LoggingAgent
from app.store.db import connect, init_db
from app.store.logs import LogRepo
from app.store.plans import PlanRepo

logger = logging.getLogger(__name__)

ALLOWED_ORIGINS = ["http://localhost:5500", "http://127.0.0.1:5500"]
SERVER_ERROR = "서버 오류가 발생했습니다."


def create_app(*, settings: Settings | None = None, db_path: str | None = None, graph_factory=None) -> FastAPI:
    """settings 가 없으면 요청 때마다 환경변수를 읽는다. db_path 가 없으면 설정의 DB_PATH.

    graph_factory(bus, settings) → 컴파일된 그래프. 없으면 실제 LLM 으로 만든다(테스트는 가짜를 넣는다).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initial = settings or get_settings()
        path = db_path or initial.db_path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = connect(path)
        init_db(conn)
        bus = EventBus()
        log_repo = LogRepo(conn)
        log_agent = LoggingAgent(log_repo, initial.diagnosis_timeout_sec)
        log_agent.attach(bus)
        state = app.state
        state.settings_override = settings
        state.conn = conn
        state.bus = bus
        state.plan_repo = PlanRepo(conn)
        state.log_repo = log_repo
        state.session_locks = SessionLocks()
        factory = graph_factory or partial(default_graph_factory, assess_run=log_agent.assess)
        state.graph_provider = GraphProvider(factory, bus, lambda: settings or get_settings())
        try:
            yield
        finally:
            conn.close()

    app = FastAPI(title="전세자금 대출 플래너 API", lifespan=lifespan,
                  description="전세 후보와 대출 상품을 조합해 월 이자 부담을 계산하는 Agent 플래너.")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 기본 응답은 입력값(input)을 되돌려 주는데, inf/nan 같은 값은 JSON 으로 직렬화하지 못해 500 이 된다.
        # 어디가(loc) 왜(msg) 틀렸는지만 돌려준다.
        detail = [{"loc": list(err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
                  for err in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # 예외 메시지·스택은 응답에도 로그에도 싣지 않는다(키·URL 이 섞일 수 있다). 종류만.
        logger.error("unhandled error: %s", type(exc).__name__)
        return JSONResponse({"detail": SERVER_ERROR}, status_code=500)

    for module in (health, chat, plans, logs):
        app.include_router(module.router)
    return app


app = create_app()
