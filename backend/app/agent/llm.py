"""GMS 게이트웨이의 채팅 모델 생성. 설정한 모델 이름(CHAT_MODEL·FAST_MODEL)으로 경로를 고른다.

- 이름이 `claude` 로 시작하면 GMS 의 Anthropic 경로(`ChatAnthropic`) — 별도 키 없이 GMS_KEY 로 인증한다.
- 그 밖의 이름이면 GMS 의 OpenAI 호환 경로(`ChatOpenAI`) — OpenAI 모델로 되돌리려면 .env 의 모델 이름만 바꾸면 된다.

임베딩(규정 검색)은 이 모듈이 아니라 tools/regulation.py 가 OpenAI 임베딩으로 만든다. Claude 에는 임베딩 모델이 없고,
RegLens 색인이 같은 OpenAI 임베딩으로 만들어져 있어 질의도 같은 모델이어야 한다.
"""
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI


class LLMKeyMissing(Exception):
    """GMS_KEY 가 설정되지 않았다. 메시지에 키 값은 절대 넣지 않는다."""


def is_claude(model: str | None) -> bool:
    """모델 이름이 Claude 계열인가. 대소문자·앞뒤 공백은 무시한다."""
    return (model or "").strip().lower().startswith("claude")


def get_chat_model(settings, fast: bool = False) -> ChatAnthropic | ChatOpenAI:
    if not settings.gms_key:
        raise LLMKeyMissing("GMS_KEY 가 설정되지 않았습니다. backend/.env 에 GMS_KEY 를 넣어 주세요.")
    model = (settings.fast_model if fast else settings.chat_model).strip()
    if is_claude(model):
        return ChatAnthropic(
            model=model,
            api_key=settings.gms_key,
            base_url=settings.anthropic_base_url,
            timeout=settings.llm_timeout_sec,       # 게이트웨이가 멈춰도 요청이 무한정 붙잡히지 않게
            max_retries=settings.llm_max_retries,
            max_tokens=settings.llm_max_tokens,
        )
    # OpenAI 호환 경로(이전 기본값). 모델 이름이 claude* 가 아닐 때만 쓴다.
    return ChatOpenAI(
        model=model,
        api_key=settings.gms_key,
        base_url=settings.gms_base_url,
        timeout=settings.llm_timeout_sec,
        max_retries=settings.llm_max_retries,
    )
