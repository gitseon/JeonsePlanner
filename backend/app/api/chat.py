"""채팅 라우터. 한 턴을 돌리고, 그 턴에 일어난 이벤트를 단계 목록으로 함께 돌려준다."""
import logging
import uuid

from fastapi import APIRouter, Depends

from app.agent.graph import run_turn
from app.agent.llm import LLMKeyMissing
from app.api.deps import GraphProvider, get_bus, get_graph_provider
from app.events import Event, EventBus
from app.schemas import ChatRequest, ChatResponse, ErrorView, StepView

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["채팅"])

KEY_MISSING = ErrorView(code="LLM_KEY_MISSING",
                        message="LLM API 키(GMS_KEY)가 설정되지 않았습니다. backend/.env를 확인하세요.")
INTERNAL = ErrorView(code="INTERNAL", message="요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.")

# run_turn 결과 중 응답에 그대로 옮기는 키(replans 는 이벤트에서 센다)
_ANSWER_KEYS = ("text", "recommendations", "excluded", "criteria", "base_rate", "evidence", "data_notes", "clarify",
                "clarify_questions", "stop_reason", "error_notice", "tool_errors", "disclaimer", "conditions", "intent")


def build_steps(events: list[Event]) -> list[StepView]:
    """이벤트를 도착 순서대로 StepView 로. round 는 replan 이벤트가 알려 주는 값으로 바뀌고 그 뒤 이벤트가 이어받는다."""
    steps: list[StepView] = []
    round_ = 0
    for seq, e in enumerate(events, 1):
        p = e.payload if isinstance(e.payload, dict) else {}
        if e.type == "replan":
            r = p.get("round")
            round_ = r if isinstance(r, int) and not isinstance(r, bool) else round_ + 1
        is_result = e.type == "tool_result"
        tool = p.get("tool") if e.type in ("tool_call", "tool_result") else None
        ok = p.get("ok") if is_result else None
        error_code = p.get("error_code") if is_result else None
        elapsed = p.get("elapsed_ms") if is_result else None
        steps.append(StepView(
            seq=seq, type=e.type, step=e.step,
            tool=tool if isinstance(tool, str) else None,
            ok=ok if isinstance(ok, bool) else None,
            error_code=error_code if isinstance(error_code, str) else None,
            elapsed_ms=elapsed if isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool) else None,
            round=round_,
        ))
    return steps


@router.post("/chat", response_model=ChatResponse, summary="전세 플래너와 대화")
def chat(body: ChatRequest, bus: EventBus = Depends(get_bus),
         provider: GraphProvider = Depends(get_graph_provider)) -> ChatResponse:
    """동기 엔드포인트라 스레드풀에서 돈다. 다른 세션의 이벤트는 session_id 로 걸러 낸다."""
    session_id = body.session_id or uuid.uuid4().hex
    events: list[Event] = []

    def collect(event: Event) -> None:
        if event.session_id == session_id:
            events.append(event)

    unsubscribe = bus.subscribe(collect)
    response = ChatResponse(session_id=session_id)
    try:
        result = run_turn(provider.get(), session_id, body.message)
        response = ChatResponse(session_id=session_id, **{k: result[k] for k in _ANSWER_KEYS if k in result})
    except LLMKeyMissing:
        response.error = KEY_MISSING
    except Exception as e:  # noqa: BLE001 - 어떤 실패도 500 이 아니라 안내로. 예외 메시지엔 키·URL 이 섞일 수 있어 종류만 남긴다
        logger.warning("chat failed: %s", type(e).__name__)
        response.error = INTERNAL
    finally:
        unsubscribe()
    response.steps = build_steps(events)
    response.replans = sum(1 for e in events if e.type == "replan")
    return response
