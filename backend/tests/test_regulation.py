"""search_regulations: 임시 Chroma 폴더 + 가짜(해시 기반) 임베딩만 쓴다. 실제 임베딩 API·네트워크는 부르지 않는다."""
import hashlib
import logging
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from langchain_core.embeddings import Embeddings

from app.tools import regulation
from app.tools.base import ErrorCode
from app.tools.regulation import search_regulations

SELF_URL = "https://www.law.go.kr/법령/금융소비자%20보호에%20관한%20법률"
WIKI_URL = "https://ko.wikipedia.org/wiki/금융소비자"
NO_INDEX_MESSAGE = "규정 색인이 아직 없습니다. README의 규정 색인 준비 절차를 따라 주세요."


class FakeEmbeddings(Embeddings):
    """단어 주머니를 64칸 해시 벡터로 만든다(같은 단어가 많을수록 코사인 유사도가 높다). 호출 기록은 .queries."""
    DIM = 64

    def __init__(self):
        self.queries: list[str] = []

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.DIM
        for tok in re.findall(r"\w+", text):
            v[int(hashlib.sha256(tok.encode("utf-8")).hexdigest(), 16) % self.DIM] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return self._vec(text)


def meta_row(item_id, name, text):
    return item_id, text, {"item_id": item_id, "name": name, "source_type": "항목 메타데이터", "title": name,
                           "url": f"https://www.law.go.kr/법령/{name}"}


def doc_row(item_id, doc_id, seq, text, *, source_type="법령 본문", title="제목", url=SELF_URL, articles="",
            is_self_body=False, historical=False):
    return f"{item_id}:{doc_id}:{seq}", text, {
        "item_id": item_id, "doc_id": doc_id, "seq": seq, "source_type": source_type, "title": title, "url": url,
        "articles": articles, "is_self_body": is_self_body, "historical": historical, "version_ef": "20250101",
        "law_name": title}


META = [
    meta_row("law:013704", "금융소비자 보호에 관한 법률", "명칭: 금융소비자 보호에 관한 법률 목적: 금융소비자 권익 설명의무 청약철회 중도상환수수료"),
    meta_row("adm:21829", "은행업감독규정", "명칭: 은행업감독규정 목적: 은행업 감독 중도상환수수료 산정"),
    meta_row("law:009591", "한국주택금융공사법", "명칭: 한국주택금융공사법 목적: 주택금융 보증 전세자금 설명의무"),
    meta_row("law:000001", "상법", "명칭: 상법 목적: 상행위 회사 주식"),
]

DOCS = [
    # 포함: 선택된 항목의 현행 자기 본문
    doc_row("law:013704", "l013704@20250101", 0, "제46조 청약철회 금융소비자는 설명의무 계약서류를 받은 날부터 7일 이내 청약을 철회할 수 있다.",
            title="금융소비자 보호에 관한 법률 (2025-01-01 시행)", articles="제46조", is_self_body=True),
    # 제외: 같은 항목의 지난 버전 자기 본문
    doc_row("law:013704", "l013704@20200101", 0, "구버전 청약철회 설명의무 청약철회 설명의무 중도상환수수료",
            title="금융소비자 보호에 관한 법률 (2020-01-01 시행)", articles="제46조", is_self_body=True, historical=True),
    # 포함: 같은 항목의 위키백과(자기 본문 아님)
    doc_row("law:013704", "w123", 0, "금융소비자 설명의무 위키백과 설명", source_type="위키백과", title="금융소비자", url=WIKI_URL),
    # 제외: 자기 본문이 아니어도 지난 버전이면 쓰지 않는다(현행만)
    doc_row("law:013704", "lOLD@20100101", 0, "청약철회 설명의무 중도상환수수료 과거 버전 본문",
            title="옛 법령", historical=True),
    # 포함: 다른 선택 항목의 본문
    doc_row("adm:21829", "l21829@20250601", 0, "제28조의2 중도상환수수료 부과 기준 은행은 중도상환수수료를 산정한다.",
            title="은행업감독규정 (2025-06-01 시행)", articles="제28조의2",
            url="https://www.law.go.kr/행정규칙/은행업감독규정", is_self_body=True),
    # 제외: 선택되지 않은 항목(상법)의 문서 — 질문과 단어가 겹쳐도 항목 범위 밖
    doc_row("law:000001", "l000001@20250101", 0, "중도상환수수료 설명의무 청약철회 상법 본문", title="상법", is_self_body=True),
]

QUESTION = "중도상환수수료 설명의무"


def build_index(path, meta=META, docs=DOCS, *, with_docs_collection=True):
    """RegLens 와 같은 컬렉션 이름·cosine 설정으로 임시 색인을 만든다(색인 쪽 클라이언트 설정은 앱과 같다)."""
    emb = FakeEmbeddings()
    client = regulation.open_client(path)
    try:
        cfg = {"hnsw": {"space": "cosine"}}
        names = [(regulation.META_COLLECTION, meta)] + ([(regulation.DOCS_COLLECTION, docs)] if with_docs_collection else [])
        for name, rows in names:
            col = client.get_or_create_collection(name, configuration=cfg, embedding_function=None)
            if rows:
                col.add(ids=[r[0] for r in rows], documents=[r[1] for r in rows],
                        embeddings=emb.embed_documents([r[1] for r in rows]), metadatas=[r[2] for r in rows])
    finally:
        client.close()
    return path


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    """네트워크를 막고(소켓 연결 시도 = 실패), 키·색인 경로를 시험용으로 고정한다. 실제 .env 값이 새어 들어오지 않는다."""
    def no_connect(self, *a, **k):
        raise AssertionError("tests must not open network connections")

    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.delenv("GMS_KEY", raising=False)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(tmp_path / "none"))
    monkeypatch.setenv("ANONYMIZED_TELEMETRY", "False")


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    path = build_index(tmp_path / "chroma")
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    return path


def search(question=QUESTION, k=6, **kw):
    kw.setdefault("embeddings", FakeEmbeddings())
    return search_regulations(question, k, **kw)


def test_concurrent_searches_can_open_the_same_index(seeded):
    requests = Barrier(4)

    def lookup(_):
        requests.wait(timeout=10)
        return search(chroma_dir=seeded)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lookup, range(4)))

    assert all(result["ok"] and result["data"]["coverage"] == "full" for result in results)


# ---------- NO_INDEX ----------

def test_no_index_when_dir_missing_and_nothing_created(tmp_path):
    missing = tmp_path / "none"
    r = search_regulations("중도상환수수료")             # 임베딩·키가 없어도 색인 없음이 먼저다
    assert r == {"ok": False, "error": {"code": "NO_INDEX", "message": NO_INDEX_MESSAGE}}
    assert not missing.exists()                          # 읽기 전용: 폴더를 만들지 않는다
    assert str(tmp_path) not in r["error"]["message"]


def test_no_index_when_dir_empty_and_nothing_written(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(empty))
    assert search()["error"] == {"code": "NO_INDEX", "message": NO_INDEX_MESSAGE}
    assert list(empty.iterdir()) == []


def test_no_index_when_meta_collection_empty(tmp_path, monkeypatch):
    path = build_index(tmp_path / "c2", meta=[], docs=[])
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    assert search()["error"]["code"] == "NO_INDEX"


def test_no_index_when_only_docs_collection_exists(tmp_path, monkeypatch):
    path = build_index(tmp_path / "c3")
    client = regulation.open_client(path)
    client.delete_collection(regulation.META_COLLECTION)
    client.close()
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    assert search()["error"]["code"] == "NO_INDEX"


def test_chroma_dir_argument_overrides_setting(tmp_path):
    path = build_index(tmp_path / "explicit")
    r = search(chroma_dir=path)                          # 환경변수는 없는 폴더를 가리킨다
    assert r["ok"] is True and r["data"]["coverage"] == "full"


# ---------- coverage ----------

def test_full_coverage_sources_from_docs(seeded):
    r = search()
    assert r["ok"] is True
    data = r["data"]
    assert data["coverage"] == "full"
    sources = data["sources"]
    assert [s["number"] for s in sources] == list(range(1, len(sources) + 1))
    for s in sources:
        assert set(s) == {"number", "source_type", "title", "url", "articles", "text"}
        assert s["title"] and s["text"]
    by_title = {s["title"]: s for s in sources}
    assert by_title["금융소비자 보호에 관한 법률 (2025-01-01 시행)"]["articles"] == "제46조"
    assert by_title["금융소비자 보호에 관한 법률 (2025-01-01 시행)"]["url"] == SELF_URL
    assert by_title["금융소비자 보호에 관한 법률 (2025-01-01 시행)"]["source_type"] == "법령 본문"
    assert by_title["금융소비자"]["source_type"] == "위키백과" and by_title["금융소비자"]["url"] == WIKI_URL
    assert by_title["은행업감독규정 (2025-06-01 시행)"]["articles"] == "제28조의2"
    assert sources[0]["url"].startswith("https://www.law.go.kr/") or sources[0]["url"].startswith("https://ko.wikipedia.org/")


def test_filter_keeps_only_current_docs_of_selected_items(seeded):
    texts = [s["text"] for s in search()["data"]["sources"]]
    assert len(texts) == 3
    assert any(t.startswith("제46조 청약철회") for t in texts)                 # 선택 항목의 현행 자기 본문
    assert any("위키백과 설명" in t for t in texts)                            # 자기 본문이 아닌 현행 문서
    assert any("제28조의2" in t for t in texts)                                # 다른 선택 항목의 본문
    assert not any("구버전" in t for t in texts)                               # 자기 본문의 지난 버전
    assert not any("과거 버전" in t for t in texts)                            # 자기 본문이 아닌 지난 버전
    assert not any("상법 본문" in t for t in texts)                            # 선택되지 않은 항목


def test_selects_three_most_similar_items(seeded):
    # 질문이 상법 문서와 단어를 공유해도 메타데이터 상위 3개 항목(상법 제외)만 범위가 된다
    titles = {s["title"] for s in search()["data"]["sources"]}
    assert "상법" not in titles


def test_meta_only_when_docs_collection_missing(tmp_path, monkeypatch):
    path = build_index(tmp_path / "metaonly", with_docs_collection=False)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    r = search("전세대출 설명의무")
    assert r["ok"] is True and r["data"]["coverage"] == "meta_only"
    sources = r["data"]["sources"]
    assert len(sources) == 3 and [s["number"] for s in sources] == [1, 2, 3]
    assert {s["title"] for s in sources} <= {m[2]["title"] for m in META}
    for s in sources:
        assert s["source_type"] == "항목 메타데이터" and s["articles"] == "" and s["url"].startswith("https://www.law.go.kr/")
        assert s["text"].startswith("명칭:")


def test_meta_only_when_no_current_doc_for_selected_items(tmp_path, monkeypatch):
    docs = [d for d in DOCS if d[2]["item_id"] == "law:000001"] + [d for d in DOCS if d[2]["historical"]]
    path = build_index(tmp_path / "nodocs", docs=docs)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    r = search()
    assert r["data"]["coverage"] == "meta_only" and len(r["data"]["sources"]) == 3


def test_meta_only_when_docs_collection_exists_but_empty(tmp_path, monkeypatch):
    path = build_index(tmp_path / "emptydocs", docs=[])
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    assert search()["data"]["coverage"] == "meta_only"


# ---------- top-k · 길이 ----------

def many_docs(n, text="중도상환수수료 설명의무 본문"):
    return [doc_row("law:013704", f"l{i}@2025", 0, f"{text} {i}번째", title=f"문서{i}", is_self_body=True) for i in range(n)]


def test_top_k_default_six_and_explicit(tmp_path, monkeypatch):
    path = build_index(tmp_path / "many", docs=many_docs(9))
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    assert len(search_regulations(QUESTION, embeddings=FakeEmbeddings())["data"]["sources"]) == 6
    assert len(search(k=2)["data"]["sources"]) == 2
    assert len(search(k=10)["data"]["sources"]) == 9


def test_text_truncated_to_1200_chars(tmp_path, monkeypatch):
    long_text = "중도상환수수료 " + "가" * 3000
    path = build_index(tmp_path / "long", docs=[doc_row("law:013704", "l1@2025", 0, long_text, title="긴 문서", is_self_body=True)])
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    s = search()["data"]["sources"][0]
    assert len(s["text"]) == 1200 and s["text"] == long_text[:1200]


def test_meta_text_truncated_too(tmp_path, monkeypatch):
    meta = [meta_row("law:1", "긴 메타", "명칭: 긴 메타 " + "나" * 3000)]
    path = build_index(tmp_path / "longmeta", meta=meta, docs=[])
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    assert len(search("긴 메타")["data"]["sources"][0]["text"]) == 1200


def test_duplicate_chunks_are_collapsed(tmp_path, monkeypatch):
    same = "중도상환수수료 설명의무 같은 본문"
    docs = [doc_row("law:013704", "la@1", 0, same, title="A"), doc_row("law:013704", "lb@1", 0, same + "  ", title="B")]
    path = build_index(tmp_path / "dups", docs=docs)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    sources = search()["data"]["sources"]
    assert len(sources) == 1 and sources[0]["number"] == 1


# ---------- 입력 검증 ----------

@pytest.mark.parametrize("bad", ["", "   ", "\n\t", None, 123, ["x"], "가" * 501])
def test_bad_question(seeded, bad):
    r = search_regulations(bad, embeddings=FakeEmbeddings())
    assert r["ok"] is False and r["error"]["code"] == "BAD_ARGUMENT"


@pytest.mark.parametrize("bad", [0, 11, -1, True, "3", 2.5, None])
def test_bad_k(seeded, bad):
    r = search_regulations(QUESTION, bad, embeddings=FakeEmbeddings())
    assert r["error"]["code"] == "BAD_ARGUMENT"


def test_bad_argument_comes_before_index_check():
    assert search_regulations("")["error"]["code"] == "BAD_ARGUMENT"      # 색인이 없어도 입력 오류가 먼저


def test_question_exactly_500_chars_ok_and_stripped(seeded):
    emb = FakeEmbeddings()
    r = search_regulations("  " + "가" * 498 + "  ", embeddings=emb)
    assert r["ok"] is True
    assert emb.queries == ["가" * 498]                                    # 앞뒤 공백은 다듬어 임베딩한다


# ---------- 키·업스트림 오류 ----------

def test_missing_key_is_invalid_key_without_leak(seeded, monkeypatch):
    def boom(settings):
        raise AssertionError("embeddings must not be built without a key")

    monkeypatch.setattr(regulation, "_build_embeddings", boom)
    r = search_regulations(QUESTION)
    assert r["ok"] is False and r["error"]["code"] == "INVALID_KEY"
    assert str(seeded) not in r["error"]["message"] and "sk-" not in r["error"]["message"]


def test_default_embeddings_built_lazily_from_settings(seeded, monkeypatch):
    seen = {}

    def fake_build(settings):
        seen["key"], seen["model"], seen["base"] = settings.gms_key, settings.embedding_model, settings.gms_base_url
        return FakeEmbeddings()

    monkeypatch.setenv("GMS_KEY", "TESTKEY-not-real")
    monkeypatch.setattr(regulation, "_build_embeddings", fake_build)
    assert search_regulations(QUESTION)["ok"] is True
    assert seen == {"key": "TESTKEY-not-real", "model": "text-embedding-3-small",
                    "base": "https://gms.ssafy.io/gmsapi/api.openai.com/v1/"}


def test_build_embeddings_uses_same_model_and_gateway(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("GMS_KEY", "TESTKEY-not-real")
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("GMS_BASE_URL", raising=False)
    e = regulation._build_embeddings(get_settings())                      # 객체만 만든다(호출하지 않음)
    assert e.model == "text-embedding-3-small" and e.check_embedding_ctx_length is False
    assert e.openai_api_base == "https://gms.ssafy.io/gmsapi/api.openai.com/v1/"
    assert e.request_timeout == 30 and e.max_retries == 1                  # 기본 제한 시간·재시도(실제 클래스가 받는지)


def test_build_embeddings_passes_timeout_and_retries(monkeypatch):
    import langchain_openai
    from app.config import get_settings

    seen = {}

    class RecordingEmbeddings:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(langchain_openai, "OpenAIEmbeddings", RecordingEmbeddings)
    monkeypatch.setenv("GMS_KEY", "TESTKEY-not-real")
    monkeypatch.setenv("LLM_TIMEOUT_SEC", "9")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    regulation._build_embeddings(get_settings())
    assert seen["timeout"] == 9 and seen["max_retries"] == 2
    assert seen["model"] == "text-embedding-3-small"


class _FailingEmbeddings(FakeEmbeddings):
    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def embed_query(self, text):
        raise self.exc


def test_embedding_failure_is_upstream_error_and_logs_type_only(seeded, caplog):
    secret = "SECRET-TOKEN-123"
    exc = RuntimeError(f"connect failed key={secret} dir={seeded}")
    with caplog.at_level(logging.DEBUG):
        r = search_regulations(QUESTION, embeddings=_FailingEmbeddings(exc))
    assert r["error"]["code"] == "UPSTREAM_ERROR"
    assert secret not in r["error"]["message"] and str(seeded) not in r["error"]["message"]
    assert "RuntimeError" in caplog.text
    assert secret not in caplog.text and str(seeded) not in caplog.text


def test_embedding_auth_failure_maps_to_invalid_key(seeded):
    class AuthenticationError(Exception):
        pass

    r = search_regulations(QUESTION, embeddings=_FailingEmbeddings(AuthenticationError("Incorrect API key sk-abc")))
    assert r["error"]["code"] == "INVALID_KEY" and "sk-abc" not in r["error"]["message"]


def test_corrupt_index_is_upstream_error_without_path(tmp_path, monkeypatch, caplog):
    bad = tmp_path / "corrupt"
    bad.mkdir()
    (bad / "chroma.sqlite3").write_bytes(b"this is not a sqlite database " * 50)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(bad))
    with caplog.at_level(logging.DEBUG):
        r = search()
    assert r["error"]["code"] in {"UPSTREAM_ERROR", "NO_INDEX"}
    assert str(tmp_path) not in r["error"]["message"] and str(tmp_path) not in caplog.text


def test_no_filesystem_path_in_any_error_message(tmp_path):
    for call in (lambda: search(""), lambda: search_regulations("x"), lambda: search(chroma_dir=tmp_path / "zzz")):
        r = call()
        assert r["ok"] is False and str(tmp_path) not in r["error"]["message"]
        assert ErrorCode(r["error"]["code"])


# ---------- 읽기 전용 ----------

def test_search_does_not_modify_index(seeded):
    before = sorted(p.relative_to(seeded).as_posix() for p in seeded.rglob("*") if p.is_file() and p.suffix != ".sqlite3")
    search()
    search("청약철회")
    after = sorted(p.relative_to(seeded).as_posix() for p in seeded.rglob("*") if p.is_file() and p.suffix != ".sqlite3")
    assert before == after
    client = regulation.open_client(seeded)
    try:
        assert client.get_collection(regulation.META_COLLECTION, embedding_function=None).count() == len(META)
        assert client.get_collection(regulation.DOCS_COLLECTION, embedding_function=None).count() == len(DOCS)
        assert {c.name for c in client.list_collections()} == {"reglens_meta", "reglens_docs"}
    finally:
        client.close()


def test_meta_only_search_does_not_create_docs_collection(tmp_path, monkeypatch):
    path = build_index(tmp_path / "ro", with_docs_collection=False)
    monkeypatch.setenv("REGLENS_CHROMA_DIR", str(path))
    assert search()["data"]["coverage"] == "meta_only"
    client = regulation.open_client(path)
    try:
        assert [c.name for c in client.list_collections()] == ["reglens_meta"]
    finally:
        client.close()


# ---------- 레지스트리 ----------

def test_registered_as_local_tool_with_exact_description():
    from app.tools.registry import TOOLS

    t = TOOLS["search_regulations"]
    assert t.kind == "local"
    assert t.description == ("대출 관련 규정·소비자 권리(중도상환수수료, 설명의무, 청약철회 등)처럼 외부 공시 API로 확인할 수 없는 "
                             "제도 질문일 때 부른다.")
    p = t.parameters
    assert p["type"] == "object" and p["required"] == ["question"] and set(p["properties"]) == {"question", "k"}
    q, k = p["properties"]["question"], p["properties"]["k"]
    assert (q["type"], q["minLength"], q["maxLength"]) == ("string", 1, 500)
    assert (k["type"], k["minimum"], k["maximum"], k["default"]) == ("integer", 1, 10, 6)


def test_run_tool_validates_and_rejects_injected_arguments(seeded):
    from app.tools.registry import run_tool

    assert run_tool("search_regulations", {"question": ""})["error"]["code"] == "BAD_ARGUMENT"
    # 모델이 만든 인자로 색인 경로·임베딩을 바꿀 수 없다
    assert run_tool("search_regulations", {"question": "x", "chroma_dir": "C:/"})["error"]["code"] == "BAD_ARGUMENT"
    assert run_tool("search_regulations", {"question": "x", "embeddings": object()})["error"]["code"] == "BAD_ARGUMENT"
    r = run_tool("search_regulations", {"question": QUESTION})            # 키 없음 → 네트워크 없이 INVALID_KEY
    assert r["error"]["code"] == "INVALID_KEY"
