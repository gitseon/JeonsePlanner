from app.config import get_settings


def test_defaults(monkeypatch):
    for k in ["MAX_REPLAN", "GMS_KEY", "CHAT_MODEL"]:
        monkeypatch.delenv(k, raising=False)
    s = get_settings()
    assert s.max_replan == 3 and s.gms_key is None and s.chat_model == "gpt-6.1-sol"


def test_override(monkeypatch):
    monkeypatch.setenv("MAX_REPLAN", "1")
    assert get_settings().max_replan == 1
