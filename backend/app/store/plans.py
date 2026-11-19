"""계획 저장소. 일정(날짜·시각)은 '대출 상담·매물 확인 일정'이다. 시간 겹침은 알려 주기만 하고 저장은 막지 않는다."""
from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable
from datetime import datetime

from .db import lock_of

# 클라이언트가 바꿀 수 있는 컬럼. id·created_at·updated_at 은 저장소가 정한다.
_FIELDS = (
    "title", "gu", "apt_nm", "deal_id", "deposit_won", "product_id", "product_name",
    "loan_won", "monthly_interest_won", "schedule_date", "start_time", "end_time", "memo",
)
_REQUIRED = ("title", "schedule_date")


def _default_now() -> datetime:
    return datetime.now()


class PlanRepo:
    def __init__(self, conn: sqlite3.Connection, now: Callable[[], datetime] = _default_now):
        self._conn = conn
        self._lock = lock_of(conn)
        self._now = now

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    @staticmethod
    def _check_required(values: dict) -> None:
        for key in _REQUIRED:
            if key in values and not values[key]:
                raise ValueError(f"{key} 값이 필요합니다")

    def create(self, data: dict) -> tuple[dict, list[dict]]:
        values = {f: data.get(f) for f in _FIELDS}
        for key in _REQUIRED:
            if not values[key]:
                raise ValueError(f"{key} 값이 필요합니다")
        with self._lock, self._conn:
            stamp = self._stamp()
            plan_id = uuid.uuid4().hex
            columns = ("id", *_FIELDS, "created_at", "updated_at")
            self._conn.execute(
                f"INSERT INTO plans ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                (plan_id, *(values[f] for f in _FIELDS), stamp, stamp),
            )
            saved = self._get(plan_id)
            overlaps = self._find_overlaps(
                saved["schedule_date"], saved["start_time"], saved["end_time"], exclude_id=plan_id
            )
        return saved, overlaps

    def list(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM plans ORDER BY schedule_date, COALESCE(start_time, ''), created_at, rowid"
            ).fetchall()
        return [dict(r) for r in rows]

    def get(self, plan_id: str) -> dict | None:
        with self._lock:
            return self._get(plan_id)

    def update(self, plan_id: str, data: dict) -> tuple[dict | None, list[dict]]:
        changes = {f: data[f] for f in _FIELDS if f in data}
        self._check_required(changes)
        with self._lock, self._conn:
            current = self._get(plan_id)
            if current is None:
                return None, []
            changes["updated_at"] = self._stamp()
            assignments = ", ".join(f"{col} = ?" for col in changes)
            self._conn.execute(f"UPDATE plans SET {assignments} WHERE id = ?", (*changes.values(), plan_id))
            saved = self._get(plan_id)
            overlaps = self._find_overlaps(
                saved["schedule_date"], saved["start_time"], saved["end_time"], exclude_id=plan_id
            )
        return saved, overlaps

    def delete(self, plan_id: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,))
        return cur.rowcount > 0

    def find_overlaps(
        self, schedule_date: str, start: str | None, end: str | None, exclude_id: str | None = None
    ) -> list[dict]:
        with self._lock:
            return self._find_overlaps(schedule_date, start, end, exclude_id)

    # 잠금을 이미 잡은 상태에서 부르는 내부 조회들. 컬럼명만 이어 붙이고 값은 항상 ? 로 바인딩한다.
    def _get(self, plan_id: str) -> dict | None:
        row = self._conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        return dict(row) if row else None

    def _find_overlaps(
        self, schedule_date: str, start: str | None, end: str | None, exclude_id: str | None = None
    ) -> list[dict]:
        # 같은 날짜이고 양쪽 시각이 모두 있을 때만. 맞닿는 경계(11:00-12:00 vs 10:00-11:00)는 겹침이 아니다.
        if not start or not end:
            return []
        rows = self._conn.execute(
            "SELECT * FROM plans WHERE schedule_date = ? "
            "AND start_time IS NOT NULL AND start_time <> '' AND end_time IS NOT NULL AND end_time <> '' "
            "AND start_time < ? AND ? < end_time AND (? IS NULL OR id <> ?) "
            "ORDER BY start_time, created_at, rowid",
            (schedule_date, end, start, exclude_id, exclude_id),
        ).fetchall()
        return [dict(r) for r in rows]
