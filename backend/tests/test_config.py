import pytest

from app.config import get_settings


def test_defaults(monkeypatch):
    for k in ["MAX_REPLAN", "GMS_KEY", "CHAT_MODEL", "FAST_MODEL"]:
        monkeypatch.delenv(k, raising=False)
    s = get_settings()
    assert s.max_replan == 3 and s.gms_key is None
    assert s.chat_model == s.fast_model == "claude-haiku-5-5"


def test_override(monkeypatch):
    monkeypatch.setenv("MAX_REPLAN", "1")
    assert get_settings().max_replan == 1


# ---------- LLM·임베딩·진단 시간 제한 ----------

def test_timeout_defaults(monkeypatch):
    for k in ["LLM_TIMEOUT_SEC", "LLM_MAX_RETRIES", "DIAGNOSIS_TIMEOUT_SEC"]:
        monkeypatch.delenv(k, raising=False)
    s = get_settings()
    assert (s.llm_timeout_sec, s.llm_max_retries, s.diagnosis_timeout_sec) == (30, 1, 10)


def test_timeout_env_overrides(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_SEC", "12.5")
    monkeypatch.setenv("LLM_MAX_RETRIES", "3")
    monkeypatch.setenv("DIAGNOSIS_TIMEOUT_SEC", "2")
    s = get_settings()
    assert (s.llm_timeout_sec, s.llm_max_retries, s.diagnosis_timeout_sec) == (12.5, 3, 2)


@pytest.mark.parametrize("bad", ["", "abc", "0", "-5", "nan", "inf", "1e999"])
def test_timeout_invalid_values_fall_back_to_defaults(monkeypatch, bad):
    monkeypatch.setenv("LLM_TIMEOUT_SEC", bad)
    monkeypatch.setenv("LLM_MAX_RETRIES", bad)
    monkeypatch.setenv("DIAGNOSIS_TIMEOUT_SEC", bad)
    s = get_settings()
    assert (s.llm_timeout_sec, s.llm_max_retries, s.diagnosis_timeout_sec) == (30, 1, 10)
