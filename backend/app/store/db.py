"""SQLite 연결과 스키마. 표준 라이브러리 sqlite3 만 쓴다."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    gu TEXT,
    apt_nm TEXT,
    deal_id TEXT,
    deposit_won INTEGER,
    product_id TEXT,
    product_name TEXT,
    loan_won INTEGER,
    monthly_interest_won INTEGER,
    schedule_date TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    memo TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    step TEXT,
    payload TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_run_events_session_seq ON run_events (session_id, seq);

CREATE TABLE IF NOT EXISTS run_verdicts (
    session_id TEXT PRIMARY KEY,
    verdict TEXT NOT NULL,
    warnings TEXT NOT NULL,
    diagnosis TEXT,
    created_at TEXT NOT NULL
);
"""


class _Connection(sqlite3.Connection):
    """저장소들이 같은 연결을 스레드 간에 공유할 때 쓰는 잠금을 함께 들고 다닌다."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lock = threading.RLock()


def connect(path: str) -> sqlite3.Connection:
    """`":memory:"` 도 가능. 요청 스레드 여러 개가 연결 하나를 공유하므로 check_same_thread=False."""
    conn = sqlite3.connect(path, check_same_thread=False, factory=_Connection)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executescript(SCHEMA)


def lock_of(conn: sqlite3.Connection):
    """연결에 붙은 잠금. `connect()` 밖에서 만든 연결이면 저장소 전용 잠금을 새로 만든다."""
    return getattr(conn, "lock", None) or threading.RLock()
