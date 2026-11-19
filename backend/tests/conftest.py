import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from helpers import FakeResponse  # noqa: E402  (tests/ 가 sys.path 에 있다)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _month_response(fixture_name: str, deal_ymd: str, page_no: int, skip_months: set[str]) -> str:
    """픽스처에서 요청한 계약 월의 item 만 남겨 실제 API처럼 한 달치 응답을 만든다."""
    root = ET.parse(FIXTURES / fixture_name).getroot()
    items = root.find("body/items")
    keep = []
    for it in list(items):
        ymd = f"{it.findtext('dealYear').strip()}{int(it.findtext('dealMonth')):02d}"
        if ymd == deal_ymd and ymd not in skip_months and page_no == 1:
            keep.append(it)
        items.remove(it)
    for it in keep:
        items.append(it)
    root.find("body/totalCount").text = str(len(keep))
    return ET.tostring(root, encoding="unicode")


def _install_fake(monkeypatch, skip_months: set[str]):
    monkeypatch.setenv("DATA_GO_KR_KEY", "TESTKEY")

    class Fake:
        def __init__(self):
            self.calls: list[dict] = []

        def __call__(self, url, params=None, timeout=None, **kw):
            self.calls.append({"url": url, "params": dict(params or {}), "timeout": timeout})
            text = _month_response("molit_mapo.xml", params["DEAL_YMD"], int(params.get("pageNo", 1)), skip_months)
            return FakeResponse(text)

    fake = Fake()
    monkeypatch.setattr("requests.get", fake)
    return fake


@pytest.fixture
def fake_molit(monkeypatch):
    """requests.get 을 가짜로 바꾼다. 요청한 DEAL_YMD 달의 건만 돌려주고, 호출 기록은 .calls."""
    return _install_fake(monkeypatch, skip_months=set())


@pytest.fixture
def fake_molit_current_month_empty(monkeypatch):
    return _install_fake(monkeypatch, skip_months={"202611"})


@pytest.fixture
def fake_timeout(monkeypatch):
    import requests

    monkeypatch.setenv("DATA_GO_KR_KEY", "TESTKEY")

    def boom(url, params=None, timeout=None, **kw):
        raise requests.Timeout(f"Read timed out. url={url}?serviceKey={params['serviceKey']}")

    monkeypatch.setattr("requests.get", boom)
