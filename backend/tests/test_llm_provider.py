"""모델 이름으로 공급자를 고르는 get_chat_model, 그리고 공급자와 무관하게 응답 텍스트를 꺼내는 reply_text.

네트워크를 쓰지 않는다: 클라이언트 객체를 만들기만 하고 호출하지 않는다(conftest 가 소켓도 막는다).
"""
from types import SimpleNamespace

import pytest

import app.config  # noqa: F401 - .env 를 먼저 읽어 두어야 conftest 의 키 제거가 유효하다
from app.agent.llm import LLMKeyMissing, get_chat_model, is_claude
from app.agent.reply import reply_text
from app.agent.respond import usage_reply
from app.config import get_settings
from app.logging_agent.inspector import diagnose
from tests.test_graph_rag import make, of
from app.agent.graph import run_turn


# ---------- is_claude ----------

@pytest.mark.parametrize("model,expected", [
    ("claude-haiku-5-5", True),
    ("Claude-Haiku-5-5", True),            # 대소문자 무시
    ("  claude-haiku-5-5 ", True),        # 앞뒤 공백 무시
    ("claude", True),
    ("gpt-6.1-sol", False),
    ("gpt-6-luna", False),
    ("my-claude-clone", False),           # 접두사만 본다
    ("", False),
    (None, False),
])
def test_is_claude(model, expected):
    assert is_claude(model) is expected


# ---------- get_chat_model: 공급자 선택 ----------

def _settings(monkeypatch, **env):
    monkeypatch.setenv("GMS_KEY", "TESTKEY-not-real")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return get_settings()


def test_claude_model_uses_anthropic_route_with_gms_key(monkeypatch):
    s = _settings(monkeypatch, CHAT_MODEL="claude-haiku-5-5", FAST_MODEL="claude-haiku-5-5",
                  LLM_TIMEOUT_SEC="7", LLM_MAX_RETRIES="2", LLM_MAX_TOKENS="1500")
    llm = get_chat_model(s)
    assert type(llm).__name__ == "ChatAnthropic"
    assert llm.model == "claude-haiku-5-5"
    assert llm.anthropic_api_url == "https://gms.ssafy.io/gmsapi/api.anthropic.com"     # /v1 은 SDK 가 붙인다
    assert llm.default_request_timeout == 7 and llm.max_retries == 2 and llm.max_tokens == 1500
    assert llm.anthropic_api_key.get_secret_value() == "TESTKEY-not-real"              # 별도 Anthropic 키가 아니라 GMS_KEY


def test_anthropic_base_url_is_configurable(monkeypatch):
    s = _settings(monkeypatch, CHAT_MODEL="claude-haiku-5-5", ANTHROPIC_BASE_URL="https://proxy.example/anthropic")
    assert get_chat_model(s).anthropic_api_url == "https://proxy.example/anthropic"


def test_non_claude_model_uses_openai_route(monkeypatch):
    s = _settings(monkeypatch, CHAT_MODEL="gpt-6.1-sol", FAST_MODEL="gpt-6-luna")
    chat, fast = get_chat_model(s), get_chat_model(s, fast=True)
    assert type(chat).__name__ == type(fast).__name__ == "ChatOpenAI"
    assert (chat.model_name, fast.model_name) == ("gpt-6.1-sol", "gpt-6-luna")
    assert str(chat.openai_api_base) == "https://gms.ssafy.io/gmsapi/api.openai.com/v1/"


def test_chat_and_fast_models_can_use_different_providers(monkeypatch):
    s = _settings(monkeypatch, CHAT_MODEL="claude-haiku-5-5", FAST_MODEL="gpt-6-luna")
    assert type(get_chat_model(s)).__name__ == "ChatAnthropic"
    assert type(get_chat_model(s, fast=True)).__name__ == "ChatOpenAI"


def test_default_models_are_claude(monkeypatch):
    monkeypatch.delenv("CHAT_MODEL", raising=False)
    monkeypatch.delenv("FAST_MODEL", raising=False)
    s = _settings(monkeypatch)
    assert type(get_chat_model(s)).__name__ == type(get_chat_model(s, fast=True)).__name__ == "ChatAnthropic"


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "gpt-6-luna"])
def test_missing_key_raises_for_both_providers_without_leaking(monkeypatch, model):
    monkeypatch.delenv("GMS_KEY", raising=False)
    monkeypatch.setenv("CHAT_MODEL", model)
    with pytest.raises(LLMKeyMissing) as ei:
        get_chat_model(get_settings())
    assert "GMS_KEY" in str(ei.value) and model not in str(ei.value)


def test_invalid_numeric_settings_fall_back_to_defaults(monkeypatch):
    s = _settings(monkeypatch, LLM_MAX_TOKENS="0", ANTHROPIC_BASE_URL="")
    assert s.llm_max_tokens == 2048
    assert s.anthropic_base_url == "https://gms.ssafy.io/gmsapi/api.anthropic.com"


# ---------- reply_text ----------

@pytest.mark.parametrize("reply,expected", [
    (SimpleNamespace(content="안녕하세요"), "안녕하세요"),                                   # OpenAI: 문자열
    ("안녕하세요", "안녕하세요"),                                                            # content 를 바로 줘도 된다
    (SimpleNamespace(content=[{"type": "text", "text": "가"}, {"type": "text", "text": "나"}]), "가나"),
    (SimpleNamespace(content=[{"type": "thinking", "thinking": "내부 추론"}, {"type": "text", "text": "답"}]), "답"),
    (SimpleNamespace(content=[{"type": "tool_use", "name": "x", "input": {}}]), None),        # 텍스트 블록이 없다
    (SimpleNamespace(content=["문자열 블록", {"type": "text", "text": "!"}]), "문자열 블록!"),
    (SimpleNamespace(content=[{"type": "text"}]), None),                                     # text 키가 없다
    (SimpleNamespace(content=[]), None),
    (SimpleNamespace(content=None), None),
    (SimpleNamespace(content=123), None),
])
def test_reply_text(reply, expected):
    assert reply_text(reply) == expected


# ---------- 응답을 읽는 세 곳이 Claude 의 블록 목록을 처리한다 ----------

class BlockLLM:
    """Claude 처럼 content 가 블록 목록인 응답을 돌려주는 가짜 모델."""

    def __init__(self, text):
        self.text = text

    def invoke(self, prompt):
        return SimpleNamespace(content=[{"type": "thinking", "thinking": "..."}, {"type": "text", "text": self.text}])


def test_usage_reply_reads_block_content():
    assert usage_reply(BlockLLM("안녕하세요! 마포구 전세를 물어보세요."), "안녕") == "안녕하세요! 마포구 전세를 물어보세요."


def test_diagnose_reads_block_content_and_keeps_three_sentences():
    warnings = [{"kind": "EXCESSIVE_REPLAN", "detail": "재계획 3회"}]
    text = "판단 단계에서 상한에 도달했습니다. 조건을 완화해 보세요. 지역을 넓히세요. 네 번째 문장은 버립니다."
    assert diagnose([], warnings, BlockLLM(text)) == "판단 단계에서 상한에 도달했습니다. 조건을 완화해 보세요. 지역을 넓히세요."


def test_regulation_answer_reads_block_content_and_cites():
    block_reply = [{"type": "text", "text": "수수료는 3년 이내에 부과됩니다 [근거 1]."}]
    g, calls, events, fake = make(reply=block_reply)
    res = run_turn(g, "blocks", "전세대출 중도상환수수료 규정이 있어?")
    assert res["text"].startswith("수수료는 3년 이내에 부과됩니다 [근거 1].")
    assert [s["number"] for s in res["sources"]] == [1]
    assert len(fake.chat_prompts) == 1
