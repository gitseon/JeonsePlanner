"""규정 검색 Tool(local): RegLens 가 만든 Chroma 컬렉션을 읽기 전용으로 검색한다.

- RegLens 코드는 import 하지 않는다. 컬렉션 이름·메타데이터 필드·검색 범위 규칙만 같게 맞춘다
  (reglens_meta: 항목 메타데이터 1건=청크 1개, reglens_docs: 법령·위키 본문 청크).
- 흐름: ① 질문과 비슷한 항목 3개(메타데이터) → ② 그 항목들의 현행 문서에서 Top-k. 문서가 하나도 없으면
  메타데이터 청크만 근거로 돌려주고 coverage="meta_only" 로 알린다.
- 읽기 전용: 폴더·컬렉션을 만들지 않는다(없으면 NO_INDEX). 임베딩은 색인과 같은 모델·게이트웨이를 쓴다.
- 오류 메시지에는 경로·키·예외 원문을 싣지 않는다(로그에는 예외 종류만).
"""
import logging
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from chromadb import PersistentClient
from chromadb.config import Settings as ChromaSettings
from chromadb.errors import NotFoundError

from app.config import Settings, get_settings
from app.tools.base import ErrorCode, Tool, fail, ok

logger = logging.getLogger(__name__)
_client_lifecycle_lock = Lock()  # Chroma의 프로세스 공유 시스템 초기화와 종료가 겹치지 않게 한다.
_shared_clients: dict[Path, list] = {}   # 정규화한 경로 -> [client, 사용 중인 호출 수]. 읽기 경로 전용(색인 쪽은 open_client 를 직접 쓴다)
_shared_clients_lock = Lock()            # 레지스트리를 지킨다. 획득·반납 때만 잡고, 질의하는 동안은 잡지 않는다.
# 같은 색인에 대한 Chroma 읽기(컬렉션 조회·count·query)를 한 번에 하나씩 한다. 막 열린 시스템에서 첫 질의들이 동시에
# HNSW 세그먼트를 읽으면 서로 간섭해 "Error creating hnsw segment reader: Nothing found on disk"(InternalError)가
# 간헐적으로 난다. 질의는 밀리초 단위라 직렬화 비용이 작고, 느린 임베딩 호출은 이 잠금 밖에서 한다.
_chroma_read_lock = Lock()

META_COLLECTION = "reglens_meta"
DOCS_COLLECTION = "reglens_docs"
META_ITEMS = 3                 # 질문과 비슷한 항목 수
DEFAULT_K = 6
MAX_K = 10
MAX_QUESTION_CHARS = 500
MAX_TEXT_CHARS = 1200          # 근거 하나의 본문 상한(프롬프트 크기 제한)
AUTH_ERRORS = ("AuthenticationError", "PermissionDeniedError")   # 임베딩 게이트웨이가 키를 거절한 경우의 예외 종류

NO_INDEX_MESSAGE = "규정 색인이 아직 없습니다. README의 규정 색인 준비 절차를 따라 주세요."
KEY_MESSAGE = "임베딩 API 키(GMS_KEY)가 설정되지 않았거나 올바르지 않아 규정을 검색하지 못했습니다. backend/.env를 확인하세요."
UPSTREAM_MESSAGE = "규정 검색 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."


def open_client(path: Path | str):
    """읽기·색인 공용 클라이언트. 텔레메트리(외부 전송)는 끈다."""
    with _client_lifecycle_lock:
        return PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))


@contextmanager
def _shared_client(path: Path | str):
    """경로별로 클라이언트 하나를 호출들이 나눠 쓰고(참조 계수), 마지막 사용자가 반납할 때만 닫는다.

    Chroma 는 같은 경로의 클라이언트들이 내부 시스템을 공유해서, 한 호출이 close() 하면 다른 호출의 질의가 끊긴다.
    닫기도 레지스트리 잠금 안에서 해서, 동시에 들어온 호출은 아직 열린 클라이언트를 받거나 닫힌 뒤 새로 연다."""
    key = Path(path).resolve()
    with _shared_clients_lock:
        entry = _shared_clients.get(key)
        if entry is None:
            entry = [open_client(key), 0]       # 열기에 실패하면 등록하지 않는다
            _shared_clients[key] = entry
        entry[1] += 1
        client = entry[0]
    try:
        yield client
    finally:
        with _shared_clients_lock:
            entry[1] -= 1
            if entry[1] == 0:
                _shared_clients.pop(key, None)
                try:
                    with _client_lifecycle_lock:
                        client.close()
                except Exception:  # noqa: BLE001 - 닫기 실패는 결과에 영향이 없다
                    pass


def _build_embeddings(settings: Settings):
    """색인(RegLens)과 같은 모델·게이트웨이. 객체만 만들고 호출은 하지 않는다."""
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.gms_key, base_url=settings.gms_base_url,
                            check_embedding_ctx_length=False, timeout=settings.llm_timeout_sec,
                            max_retries=settings.llm_max_retries)


def _clean_question(question) -> str | None:
    if not isinstance(question, str):
        return None
    q = question.strip()
    return q if 0 < len(q) <= MAX_QUESTION_CHARS else None


def _valid_k(k) -> bool:
    return isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= MAX_K


def _has_index_files(path: Path) -> bool:
    try:
        return path.is_dir() and (path / "chroma.sqlite3").is_file()
    except OSError:
        return False


def _collection(client, name: str):
    """없으면 None. get_collection 만 쓴다(get_or_create 는 컬렉션을 만들어 버린다)."""
    try:
        return client.get_collection(name, embedding_function=None)
    except (NotFoundError, ValueError):
        return None


def index_ready(path: Path | str) -> bool:
    """검색 Tool 이 NO_INDEX 로 거절하지 않을 색인인가(health 와 같은 기준). 파일이 있고 메타데이터 컬렉션에 항목이 있어야 한다.

    임베딩·키는 쓰지 않는다. 폴더·컬렉션을 만들지 않고, 어떤 실패도 False 다."""
    path = Path(path)
    if not _has_index_files(path):
        return False
    try:
        with _shared_client(path) as client, _chroma_read_lock:
            meta_col = _collection(client, META_COLLECTION)
            return meta_col is not None and meta_col.count() > 0
    except Exception as e:  # noqa: BLE001 - 깨진 색인도 '준비 안 됨'
        logger.warning("index_ready failed: %s", type(e).__name__)
        return False


def docs_where(item_ids: list[str]) -> dict:
    """선택한 항목의 현행 문서만. 항목 자기 본문의 지난 버전(historical)과 다른 항목의 문서는 섞지 않는다."""
    scope = {"item_id": {"$eq": item_ids[0]}} if len(item_ids) == 1 else {"item_id": {"$in": item_ids}}
    return {"$and": [scope, {"historical": {"$eq": False}}]}


def _rows(result: dict) -> list[tuple[str, str, dict]]:
    """chroma query 결과(질문 1개) → [(id, 본문, 메타데이터)]."""
    ids = (result.get("ids") or [[]])[0]
    docs = (result.get("documents") or [[]])[0]
    metas = (result.get("metadatas") or [[]])[0]
    return [(i, d or "", m or {}) for i, d, m in zip(ids, docs, metas)]


def _source(number: int, meta: dict, text: str, default_type: str = "") -> dict:
    return {"number": number, "source_type": str(meta.get("source_type") or default_type),
            "title": str(meta.get("title") or ""), "url": str(meta.get("url") or ""),
            "articles": str(meta.get("articles") or ""), "text": text[:MAX_TEXT_CHARS]}


def _upstream(e: Exception) -> dict:
    logger.warning("search_regulations failed: %s", type(e).__name__)      # 종류만 — 메시지에 경로·키가 섞일 수 있다
    if type(e).__name__ in AUTH_ERRORS:
        return fail(ErrorCode.INVALID_KEY, KEY_MESSAGE)
    return fail(ErrorCode.UPSTREAM_ERROR, UPSTREAM_MESSAGE)


def search_regulations(question: str, k: int = DEFAULT_K, *, embeddings=None, chroma_dir=None) -> dict:
    """규정·소비자 권리 질문에 대한 근거 문서를 찾는다. embeddings·chroma_dir 는 테스트용 주입(Tool 로는 노출하지 않는다)."""
    q = _clean_question(question)
    if q is None:
        return fail(ErrorCode.BAD_ARGUMENT, f"question 은 1~{MAX_QUESTION_CHARS}자의 문자열이어야 합니다.")
    if not _valid_k(k):
        return fail(ErrorCode.BAD_ARGUMENT, f"k 는 1~{MAX_K} 사이의 정수여야 합니다.")

    settings = get_settings()
    path = Path(chroma_dir) if chroma_dir is not None else settings.reglens_chroma_dir
    if not _has_index_files(path):
        return fail(ErrorCode.NO_INDEX, NO_INDEX_MESSAGE)

    try:
        with _shared_client(path) as client:
            with _chroma_read_lock:
                meta_col = _collection(client, META_COLLECTION)
                if meta_col is None or meta_col.count() == 0:
                    return fail(ErrorCode.NO_INDEX, NO_INDEX_MESSAGE)
            if embeddings is None:
                if not settings.gms_key:
                    return fail(ErrorCode.INVALID_KEY, KEY_MESSAGE)
                embeddings = _build_embeddings(settings)
            vector = embeddings.embed_query(q)           # 느린 외부 호출: 읽기 잠금 밖

            with _chroma_read_lock:
                meta_rows = _rows(meta_col.query(query_embeddings=[vector], n_results=META_ITEMS,
                                                 include=["documents", "metadatas"]))
                item_ids = list(dict.fromkeys(str(m.get("item_id") or i) for i, _, m in meta_rows))

                found = None
                docs_col = _collection(client, DOCS_COLLECTION)
                if docs_col is not None and item_ids and docs_col.count() > 0:
                    found = docs_col.query(query_embeddings=[vector], n_results=k, where=docs_where(item_ids),
                                           include=["documents", "metadatas"])
            doc_sources: list[dict] = []
            seen: set[str] = set()
            for _, text, meta in _rows(found) if found is not None else []:
                key = " ".join(text.split())
                if not key or key in seen:
                    continue
                seen.add(key)
                doc_sources.append(_source(len(doc_sources) + 1, meta, text))
            if doc_sources:
                return ok({"coverage": "full", "sources": doc_sources})
            return ok({"coverage": "meta_only",
                       "sources": [_source(n, m, t, "항목 메타데이터") for n, (_, t, m) in enumerate(meta_rows, 1)]})
    except Exception as e:  # noqa: BLE001 - 어떤 실패도 Tool 계약(ok/fail)으로. 원문은 싣지 않는다
        return _upstream(e)


def _search_entry(question: str, k: int = DEFAULT_K) -> dict:
    """레지스트리용 진입점 — 모델이 만든 인자로 색인 경로·임베딩을 바꾸지 못하게 두 인자만 받는다."""
    return search_regulations(question, k)


REGULATION_TOOL = Tool(
    name="search_regulations",
    description="대출 관련 규정·소비자 권리(중도상환수수료, 설명의무, 청약철회 등)처럼 외부 공시 API로 확인할 수 없는 "
                "제도 질문일 때 부른다.",
    parameters={
        "type": "object",
        "properties": {
            "question": {"type": "string", "minLength": 1, "maxLength": MAX_QUESTION_CHARS,
                         "description": "검색할 규정·권리 질문(한국어 한두 문장)"},
            "k": {"type": "integer", "minimum": 1, "maximum": MAX_K, "default": DEFAULT_K,
                  "description": "가져올 근거 문서 청크 수"},
        },
        "required": ["question"],
    },
    func=_search_entry,
    kind="local",
)
