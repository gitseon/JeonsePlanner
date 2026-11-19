"""실행 로그 저장소. 추가(append)·조회·세션 삭제만 있고 수정 API 는 없다."""
import json
import sqlite3

from .db import lock_of

_LIST_SESSIONS_SQL = """
SELECT e.session_id AS session_id,
       (SELECT ts FROM run_events f WHERE f.session_id = e.session_id ORDER BY f.seq ASC LIMIT 1) AS started_at,
       (SELECT ts FROM run_events f WHERE f.session_id = e.session_id ORDER BY f.seq DESC LIMIT 1) AS ended_at,
       COUNT(*) AS event_count,
       SUM(CASE WHEN e.type = 'replan' THEN 1 ELSE 0 END) AS replans
FROM run_events e
GROUP BY e.session_id
ORDER BY MAX(e.id) DESC
"""


class LogRepo:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._lock = lock_of(conn)

    def append(self, session_id: str, type: str, step: str | None, payload: dict, ts: str) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        with self._lock, self._conn:
            # seq 를 읽고 쓰는 일을 한 문장으로 처리해 같은 세션의 동시 기록에도 번호가 겹치지 않는다.
            self._conn.execute(
                "INSERT INTO run_events (session_id, seq, ts, type, step, payload) "
                "SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ? FROM run_events WHERE session_id = ?",
                (session_id, ts, type, step, text, session_id),
            )

    def list_sessions(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(_LIST_SESSIONS_SQL).fetchall()
        return [dict(r) for r in rows]

    def get_session(self, session_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT session_id, seq, ts, type, step, payload FROM run_events "
                "WHERE session_id = ? ORDER BY seq",
                (session_id,),
            ).fetchall()
        events = []
        for r in rows:
            event = dict(r)
            event["payload"] = json.loads(event["payload"])
            events.append(event)
        return events

    def delete_session(self, session_id: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM run_events WHERE session_id = ?", (session_id,))
        return cur.rowcount > 0
