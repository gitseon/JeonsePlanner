from datetime import datetime

import pytest

from app.store.db import connect, init_db
from app.store.plans import PlanRepo


def plan(date, start=None, end=None, **extra):
    data = {"title": "상담", "schedule_date": date, "start_time": start, "end_time": end}
    data.update(extra)
    return data


def test_create_returns_saved_plan_with_all_fields(repo):
    saved, overlaps = repo.create(
        plan(
            "2026-11-21", "10:00", "11:00",
            gu="마포구", apt_nm="래미안", deal_id="d1", deposit_won=300_000_000,
            product_id="p1", product_name="버팀목", loan_won=240_000_000,
            monthly_interest_won=560_000, memo="서류 지참",
        )
    )
    assert overlaps == []
    assert saved["id"]
    assert saved["title"] == "상담" and saved["gu"] == "마포구"
    assert saved["deposit_won"] == 300_000_000 and saved["loan_won"] == 240_000_000
    assert saved["monthly_interest_won"] == 560_000 and saved["memo"] == "서류 지참"
    assert repo.get(saved["id"]) == saved


def test_optional_fields_default_to_none(repo):
    saved, _ = repo.create({"title": "t", "schedule_date": "2026-11-21"})
    assert saved["start_time"] is None and saved["deposit_won"] is None and saved["memo"] is None


@pytest.mark.parametrize("data", [
    {"schedule_date": "2026-11-21"},
    {"title": "t"},
    {"title": "", "schedule_date": "2026-11-21"},
    {"title": "t", "schedule_date": None},
])
def test_create_requires_title_and_date(repo, data):
    with pytest.raises(ValueError):
        repo.create(data)
    assert repo.list() == []


def test_overlap_reported_but_saved(repo):
    first, _ = repo.create(plan("2026-11-21", "10:00", "11:30"))
    saved, overlaps = repo.create(plan("2026-11-21", "11:00", "12:00"))
    assert saved["id"] and [o["id"] for o in overlaps] == [first["id"]]
    assert len(repo.list()) == 2


def test_touching_boundary_no_overlap(repo):
    repo.create(plan("2026-11-21", "10:00", "11:00"))
    assert repo.create(plan("2026-11-21", "11:00", "12:00"))[1] == []
    # 반대 방향(앞쪽에 맞닿음)도 겹치지 않는다
    assert repo.create(plan("2026-11-21", "09:00", "10:00"))[1] == []


def test_contained_range_overlaps(repo):
    repo.create(plan("2026-11-21", "10:00", "12:00"))
    assert len(repo.create(plan("2026-11-21", "10:30", "11:00"))[1]) == 1


def test_other_date_never_overlaps(repo):
    repo.create(plan("2026-11-21", "10:00", "11:00"))
    assert repo.create(plan("2026-11-22", "10:00", "11:00"))[1] == []


def test_missing_time_never_overlaps(repo):
    repo.create(plan("2026-11-21", "10:00", "11:00"))
    repo.create(plan("2026-11-21"))  # 시각 없음
    repo.create(plan("2026-11-21", "10:00", None))  # 종료 없음
    assert repo.find_overlaps("2026-11-21", None, None) == []
    assert repo.find_overlaps("2026-11-21", "10:00", None) == []
    # 시각이 없는 기존 계획은 겹침 후보가 되지 않는다(10:00-11:00 한 건만)
    assert len(repo.find_overlaps("2026-11-21", "10:30", "10:45")) == 1


def test_find_overlaps_exclude_id(repo):
    a, _ = repo.create(plan("2026-11-21", "10:00", "11:00"))
    assert [p["id"] for p in repo.find_overlaps("2026-11-21", "10:30", "11:30")] == [a["id"]]
    assert repo.find_overlaps("2026-11-21", "10:30", "11:30", exclude_id=a["id"]) == []


def test_update_excludes_self(repo):
    a, _ = repo.create(plan("2026-11-21", "10:00", "11:00"))
    b, _ = repo.create(plan("2026-11-21", "13:00", "14:00"))
    # 자기 자신의 옛 시간대와 겹치는 수정은 겹침이 아니다
    updated, overlaps = repo.update(a["id"], {"start_time": "10:30", "end_time": "11:30"})
    assert overlaps == [] and updated["start_time"] == "10:30"
    # 다른 계획과 겹치면 보고하되 저장은 된다
    updated, overlaps = repo.update(a["id"], {"start_time": "13:30", "end_time": "14:30"})
    assert [o["id"] for o in overlaps] == [b["id"]]
    assert repo.get(a["id"])["start_time"] == "13:30"


def test_update_merges_partial_fields(repo):
    a, _ = repo.create(plan("2026-11-21", "10:00", "11:00", gu="마포구", memo="m"))
    updated, _ = repo.update(a["id"], {"memo": "새 메모", "id": "hack", "created_at": "x"})
    assert updated["memo"] == "새 메모" and updated["gu"] == "마포구"
    assert updated["id"] == a["id"] and updated["created_at"] == a["created_at"]


def test_update_can_move_date_and_clear_times(repo):
    a, _ = repo.create(plan("2026-11-21", "10:00", "11:00"))
    updated, overlaps = repo.update(a["id"], {"schedule_date": "2026-11-22", "start_time": None, "end_time": None})
    assert overlaps == []
    assert updated["schedule_date"] == "2026-11-22" and updated["start_time"] is None


def test_update_missing_id(repo):
    assert repo.update("nope", {"memo": "x"}) == (None, [])


def test_update_rejects_blank_required_fields(repo):
    a, _ = repo.create(plan("2026-11-21"))
    with pytest.raises(ValueError):
        repo.update(a["id"], {"title": ""})
    with pytest.raises(ValueError):
        repo.update(a["id"], {"schedule_date": None})
    assert repo.get(a["id"])["title"] == "상담"


def test_created_and_updated_at(conn):
    clock = iter([datetime(2026, 11, 19, 9, 0, 0, 123456), datetime(2026, 11, 20, 8, 30, 15)])
    repo = PlanRepo(conn, now=lambda: next(clock))
    a, _ = repo.create(plan("2026-11-21"))
    assert a["created_at"] == a["updated_at"] == "2026-11-19T09:00:00"
    updated, _ = repo.update(a["id"], {"memo": "x"})
    assert updated["created_at"] == "2026-11-19T09:00:00"
    assert updated["updated_at"] == "2026-11-20T08:30:15"


def test_default_clock_is_iso_seconds(repo):
    a, _ = repo.create(plan("2026-11-21"))
    assert datetime.fromisoformat(a["created_at"]).microsecond == 0
    assert len(a["created_at"]) == len("2026-11-19T09:00:00")


def test_list_ordered_by_date_then_start(repo):
    c, _ = repo.create(plan("2026-11-22", "09:00", "10:00"))
    b, _ = repo.create(plan("2026-11-21", "14:00", "15:00"))
    a, _ = repo.create(plan("2026-11-21", "09:00", "10:00"))
    assert [p["id"] for p in repo.list()] == [a["id"], b["id"], c["id"]]


def test_delete(repo):
    a, _ = repo.create(plan("2026-11-21"))
    assert repo.delete(a["id"]) is True
    assert repo.get(a["id"]) is None
    assert repo.delete(a["id"]) is False


def test_get_missing_is_none(repo):
    assert repo.get("nope") is None


def test_sql_injection_is_inert(repo):
    evil = "x'); DROP TABLE plans; --"
    saved, _ = repo.create(plan("2026-11-21", title=evil))
    assert repo.get(saved["id"])["title"] == evil
    assert repo.find_overlaps(evil, "10:00", "11:00") == []
    assert len(repo.list()) == 1


def test_persists_in_file_db(tmp_path):
    path = tmp_path / "p.db"
    c = connect(str(path))
    init_db(c)
    saved, _ = PlanRepo(c).create(plan("2026-11-21", "10:00", "11:00"))
    c.close()
    c2 = connect(str(path))
    init_db(c2)  # 두 번 호출해도 안전
    assert PlanRepo(c2).get(saved["id"])["title"] == "상담"
    c2.close()
