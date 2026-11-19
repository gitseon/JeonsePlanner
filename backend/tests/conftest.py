import ipaddress
import json
import socket
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.config  # noqa: E402,F401  .env 는 여기서 먼저 읽힌다 — 아래 가드가 키를 지우기 전에

from helpers import FakeResponse  # noqa: E402  (tests/ 가 sys.path 에 있다)

FIXTURES = Path(__file__).resolve().parent / "fixtures"

REAL_KEY_VARS = ("GMS_KEY", "DATA_GO_KR_KEY", "FSS_FINLIFE_KEY", "ECOS_KEY")


def _is_loopback(address) -> bool:
    """AF_UNIX 경로나 loopback 주소만 True. asyncio·TestClient 의 내부 socketpair 는 Windows 에서 loopback 연결을 쓴다."""
    if not isinstance(address, tuple) or not address:
        return True
    host = address[0]
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def offline_guard(monkeypatch):
    """모든 테스트에서 실제 키 환경변수를 지우고 외부 네트워크 연결을 막는다(.env 의 진짜 키가 새어 들어오는 사고 방지).

    키가 필요한 테스트는 monkeypatch.setenv 로 가짜 값을 넣는다. loopback 연결은 허용한다."""
    for name in REAL_KEY_VARS:
        monkeypatch.delenv(name, raising=False)

    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def blocked(address):
        raise RuntimeError(f"tests must not open network connections (blocked connect to {address!r})")

    def connect(self, address):
        if not _is_loopback(address):
            blocked(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        if not _is_loopback(address):
            blocked(address)
        return real_connect_ex(self, address)

    real_create_connection = socket.create_connection

    def create_connection(address, *args, **kwargs):
        if not _is_loopback(address):
            blocked(address)
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "create_connection", create_connection)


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


def _install_finlife(monkeypatch, mutate=None):
    """FSS 가짜 응답. 픽스처 JSON 을 그대로(또는 mutate 로 고쳐) 돌려주고, 호출 기록은 .calls."""
    monkeypatch.setenv("FSS_FINLIFE_KEY", "TESTKEY")
    data = json.loads((FIXTURES / "finlife_bank.json").read_text(encoding="utf-8"))
    if mutate:
        mutate(data["result"])
    text = json.dumps(data, ensure_ascii=False)

    class Fake:
        def __init__(self):
            self.calls: list[dict] = []

        def __call__(self, url, params=None, timeout=None, **kw):
            self.calls.append({"url": url, "params": dict(params or {}), "timeout": timeout})
            return FakeResponse(text)

    fake = Fake()
    monkeypatch.setattr("requests.get", fake)
    return fake


@pytest.fixture
def fake_finlife(monkeypatch):
    return _install_finlife(monkeypatch)


@pytest.fixture
def fake_finlife_missing_rate(monkeypatch):
    """두 번째 옵션(가나 변동금리)의 최고금리가 비어 있다."""
    def blank(result):
        result["optionList"][1]["lend_rate_max"] = ""

    return _install_finlife(monkeypatch, blank)


@pytest.fixture
def fake_ecos(monkeypatch):
    """ECOS 가짜 응답. URL 경로의 시작~끝 월 범위로 픽스처 행을 걸러 실제 API처럼 돌려준다. 호출 기록은 .calls."""
    monkeypatch.setenv("ECOS_KEY", "TESTKEY")
    rows = json.loads((FIXTURES / "ecos_base_rate.json").read_text(encoding="utf-8"))["StatisticSearch"]["row"]

    class Fake:
        def __init__(self):
            self.calls: list[dict] = []

        def __call__(self, url, params=None, timeout=None, **kw):
            self.calls.append({"url": url, "params": params, "timeout": timeout})
            parts = url.split("/")
            start, end = parts[-3], parts[-2]
            keep = [r for r in rows if start <= r["TIME"] <= end]
            if not keep:
                return FakeResponse(json.dumps({"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}))
            return FakeResponse(json.dumps({"StatisticSearch": {"list_total_count": len(keep), "row": keep}}))

    fake = Fake()
    monkeypatch.setattr("requests.get", fake)
    return fake


@pytest.fixture
def frozen_today(monkeypatch):
    """ecos 모듈의 date.today() 를 2026-11-19 로 고정한다(today 인자를 못 넘기는 경로용)."""
    from datetime import date

    from app.tools import ecos

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return date(2026, 11, 19)

    monkeypatch.setattr(ecos, "date", FrozenDate)
    return date(2026, 11, 19)


@pytest.fixture
def conn():
    """메모리 SQLite(스키마 초기화 완료). 테스트가 끝나면 닫는다."""
    from app.store.db import connect, init_db

    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def repo(conn):
    from app.store.plans import PlanRepo

    return PlanRepo(conn)


@pytest.fixture
def logs(conn):
    from app.store.logs import LogRepo

    return LogRepo(conn)


@pytest.fixture
def make_client():
    """create_app 으로 만든 앱을 lifespan 이 도는 TestClient 로 돌려준다(테스트 끝에 닫음). 서버 예외는 500 으로 받는다."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    opened = []

    def make(graph_factory=None, db_path=":memory:", settings=None):
        client = TestClient(create_app(settings=settings, db_path=db_path, graph_factory=graph_factory),
                            raise_server_exceptions=False)
        client.__enter__()
        opened.append(client)
        return client

    yield make
    for c in reversed(opened):
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    """메모리 DB 로 뜬 앱. 그래프 공장이 항상 LLMKeyMissing 을 던져서, 환경에 진짜 키가 있어도 채팅이 LLM·네트워크에 닿지 못한다.

    채팅 동작을 시험하려면 make_client(graph_factory=...) 에 자기 공장을 넘긴다."""
    from app.agent.llm import LLMKeyMissing

    def no_llm(bus, settings):
        raise LLMKeyMissing("tests: real LLM is disabled")

    return make_client(graph_factory=no_llm)


@pytest.fixture
def fake_graphs():
    """graph_factory 용 가짜 그래프 공장. .graph 는 마지막으로 만든 그래프, .built 는 만든 횟수."""
    from helpers import FakeGraph

    class Factory:
        def __init__(self):
            self.kwargs = {}
            self.built = 0
            self.graph = None

        def __call__(self, bus, settings):
            self.built += 1
            self.graph = FakeGraph(bus, **self.kwargs)
            return self.graph

    return Factory()


@pytest.fixture
def client_fake_graph(make_client, fake_graphs):
    return make_client(graph_factory=fake_graphs)
