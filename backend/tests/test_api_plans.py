"""계획 CRUD API. 메모리 DB, 네트워크 없음."""
import pytest

BASE = {"title": "마포 래미안 상담", "gu": "마포구", "apt_nm": "래미안", "deposit_won": 300_000_000,
        "loan_won": 220_000_000, "monthly_interest_won": 800_000, "schedule_date": "2026-12-01",
        "start_time": "10:00", "end_time": "11:00", "memo": "방문 전 서류 확인"}


def plan(**kw):
    return {**BASE, **kw}


def test_create_returns_201_with_saved_plan_and_no_overlaps(client):
    r = client.post("/api/plans", json=plan(title="  마포 상담  "))
    assert r.status_code == 201
    body = r.json()
    assert body["overlaps"] == []
    p = body["plan"]
    assert len(p["id"]) == 32 and p["title"] == "마포 상담"
    assert p["schedule_date"] == "2026-12-01" and p["start_time"] == "10:00" and p["end_time"] == "11:00"
    assert p["deposit_won"] == 300_000_000 and p["product_id"] is None
    assert p["created_at"] and p["updated_at"]


def test_plan_crud_overlap(client):
    a = client.post("/api/plans", json=plan(title="A", start_time="10:00", end_time="11:00")).json()["plan"]
    b = client.post("/api/plans", json=plan(title="B", start_time="11:00", end_time="12:00")).json()
    assert b["overlaps"] == []                       # 맞닿는 경계는 겹침이 아니다
    c = client.post("/api/plans", json=plan(title="C", start_time="10:30", end_time="11:30")).json()
    assert [p["id"] for p in c["overlaps"]] == [a["id"], b["plan"]["id"]]

    # 목록: 날짜·시작 시각 순
    listed = client.get("/api/plans").json()
    assert [p["title"] for p in listed] == ["A", "C", "B"]

    # PUT 은 전체 교체이고 PlanSaved 를 돌려준다
    r = client.put(f"/api/plans/{c['plan']['id']}",
                   json=plan(title="C2", start_time="09:00", end_time="10:30", memo=None))
    assert r.status_code == 200
    body = r.json()
    assert body["plan"]["title"] == "C2" and body["plan"]["memo"] is None
    assert body["plan"]["id"] == c["plan"]["id"]
    assert [p["id"] for p in body["overlaps"]] == [a["id"]]
    assert client.get(f"/api/plans/{c['plan']['id']}").json()["start_time"] == "09:00"

    # DELETE 204, 이후 404
    assert client.delete(f"/api/plans/{a['id']}").status_code == 204
    assert client.get(f"/api/plans/{a['id']}").status_code == 404
    assert [p["title"] for p in client.get("/api/plans").json()] == ["C2", "B"]


def test_put_is_full_replacement(client):
    saved = client.post("/api/plans", json=plan()).json()["plan"]
    r = client.put(f"/api/plans/{saved['id']}", json={"title": "새 제목", "schedule_date": "2026-12-05"})
    p = r.json()["plan"]
    assert p["title"] == "새 제목" and p["schedule_date"] == "2026-12-05"
    assert p["gu"] is None and p["deposit_won"] is None and p["start_time"] is None and p["memo"] is None


def test_plan_start_after_end_422(client):
    for start, end in (("11:00", "10:00"), ("10:00", "10:00")):
        r = client.post("/api/plans", json=plan(start_time=start, end_time=end))
        assert r.status_code == 422, (start, end)
    assert client.get("/api/plans").json() == []


@pytest.mark.parametrize("bad", ["9:00", "24:00", "10:60", "10-00", "", "1000", "10:00:00"])
def test_time_must_be_zero_padded_hhmm(client, bad):
    assert client.post("/api/plans", json=plan(start_time=bad, end_time=None)).status_code == 422
    assert client.post("/api/plans", json=plan(start_time=None, end_time=bad)).status_code == 422


def test_only_one_time_is_allowed_and_skips_overlap_check(client):
    client.post("/api/plans", json=plan(title="A", start_time="10:00", end_time="11:00"))
    r = client.post("/api/plans", json=plan(title="B", start_time="10:30", end_time=None))
    assert r.status_code == 201 and r.json()["overlaps"] == []
    r = client.post("/api/plans", json=plan(title="C", start_time=None, end_time="10:45"))
    assert r.status_code == 201 and r.json()["overlaps"] == []


@pytest.mark.parametrize("override", [
    {"title": "   "}, {"title": ""}, {"title": "가" * 101}, {"schedule_date": "2026-13-01"},
    {"schedule_date": None}, {"deposit_won": -1}, {"loan_won": -5}, {"monthly_interest_won": -1},
    {"memo": "가" * 501},
])
def test_invalid_plan_rejected_422(client, override):
    assert client.post("/api/plans", json=plan(**override)).status_code == 422


MONEY_FIELDS = ("deposit_won", "loan_won", "monthly_interest_won")
BAD_MONEY = [10**30, 2**63, 10**13 + 1, 1e30, -1]


@pytest.mark.parametrize("field", MONEY_FIELDS)
@pytest.mark.parametrize("value", BAD_MONEY)
def test_out_of_range_money_is_422_on_post_and_put(client, field, value):
    assert client.post("/api/plans", json=plan(**{field: value})).status_code == 422
    saved = client.post("/api/plans", json=plan()).json()["plan"]
    assert client.put(f"/api/plans/{saved['id']}", json=plan(**{field: value})).status_code == 422
    assert client.get(f"/api/plans/{saved['id']}").json()[field] == BASE[field]   # 실패한 PUT 은 아무것도 바꾸지 않는다


@pytest.mark.parametrize("field", MONEY_FIELDS)
@pytest.mark.parametrize("literal", ["1e400", "-1e400", '"inf"', '"nan"', '"Infinity"', "NaN", "Infinity"])
def test_non_finite_money_is_422_not_500(client, field, literal):
    raw = ('{"title": "t", "schedule_date": "2026-12-01", "%s": %s}' % (field, literal)).encode()
    headers = {"Content-Type": "application/json"}
    assert client.post("/api/plans", content=raw, headers=headers).status_code == 422
    saved = client.post("/api/plans", json=plan()).json()["plan"]
    assert client.put(f"/api/plans/{saved['id']}", content=raw, headers=headers).status_code == 422


@pytest.mark.parametrize("field", MONEY_FIELDS)
def test_money_cap_is_inclusive_on_post_and_put(client, field):
    top = 10**13
    r = client.post("/api/plans", json=plan(**{field: top}))
    assert r.status_code == 201 and r.json()["plan"][field] == top
    r = client.put(f"/api/plans/{r.json()['plan']['id']}", json=plan(**{field: top}))
    assert r.status_code == 200 and r.json()["plan"][field] == top
    assert client.post("/api/plans", json=plan(**{field: 0})).status_code == 201


def test_missing_title_422(client):
    body = plan()
    del body["title"]
    assert client.post("/api/plans", json=body).status_code == 422


def test_boundary_lengths_accepted(client):
    assert client.post("/api/plans", json=plan(title="가" * 100, memo="나" * 500)).status_code == 201


def test_get_put_delete_missing_404(client):
    for r in (client.get("/api/plans/nope"), client.put("/api/plans/nope", json=plan()),
              client.delete("/api/plans/nope")):
        assert r.status_code == 404
        assert r.json() == {"detail": "그런 계획이 없습니다."}


def test_put_validates_body_before_lookup(client):
    assert client.put("/api/plans/nope", json=plan(start_time="12:00", end_time="11:00")).status_code == 422


def test_plan_routes_have_korean_tags_in_openapi(client):
    schema = client.get("/openapi.json").json()
    tags = {t for op in schema["paths"]["/api/plans"].values() for t in op["tags"]}
    assert tags == {"계획"}
