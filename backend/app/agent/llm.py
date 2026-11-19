"""GMS(OpenAI 호환 게이트웨이) 채팅 모델 생성."""
from langchain_openai import ChatOpenAI


class LLMKeyMissing(Exception):
    """GMS_KEY 가 설정되지 않았다. 메시지에 키 값은 절대 넣지 않는다."""


def get_chat_model(settings, fast: bool = False) -> ChatOpenAI:
    if not settings.gms_key:
        raise LLMKeyMissing("GMS_KEY 가 설정되지 않았습니다. backend/.env 에 GMS_KEY 를 넣어 주세요.")
    return ChatOpenAI(
        model=settings.fast_model if fast else settings.chat_model,
        api_key=settings.gms_key,
        base_url=settings.gms_base_url,
        timeout=settings.llm_timeout_sec,       # 게이트웨이가 멈춰도 요청이 무한정 붙잡히지 않게
        max_retries=settings.llm_max_retries,
    )
