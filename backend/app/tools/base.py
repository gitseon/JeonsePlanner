"""Tool 공통 계약: 성공도 실패도 같은 모양, 예외는 밖으로 던지지 않는다."""
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Literal

logger = logging.getLogger(__name__)


class ErrorCode(str, Enum):
    BAD_ARGUMENT = "BAD_ARGUMENT"      # 입력이 규격과 다르다
    INVALID_KEY = "INVALID_KEY"        # 키가 없거나 틀렸다
    NOT_FOUND = "NOT_FOUND"            # 찾는 대상이 없다
    NO_DATA = "NO_DATA"                # 조회는 됐지만 결과가 비었다
    NO_RATE = "NO_RATE"                # 금리 정보가 비어 있다
    NO_INDEX = "NO_INDEX"              # RAG 색인이 없다
    UPSTREAM_ERROR = "UPSTREAM_ERROR"  # 외부 API 오류(시간 초과·서버 오류)


def ok(data) -> dict:
    return {"ok": True, "data": data}


def fail(code: "ErrorCode | str", message: str) -> dict:
    return {"ok": False, "error": {"code": ErrorCode(code).value, "message": message}}


@dataclass
class Tool:
    name: str
    description: str          # 언제 쓰는지 (모델이 읽는다)
    parameters: dict          # 입력 규격 (JSON Schema)
    func: Callable
    kind: Literal["external", "local"]

    def run(self, **kwargs) -> dict:
        """예외 원문(키가 든 URL 등)은 메시지에 싣지 않는다."""
        try:
            return self.func(**kwargs)
        except TypeError as e:
            logger.warning("tool %s failed: %s", self.name, type(e).__name__)   # 예외 종류만(NF3002: 원문·트레이스 금지)
            return fail(ErrorCode.BAD_ARGUMENT, "입력값이 규약과 다릅니다.")
        except Exception as e:
            logger.warning("tool %s failed: %s", self.name, type(e).__name__)
            return fail(ErrorCode.UPSTREAM_ERROR, "Tool 실행 중 오류입니다.")
