"""Endpoints added for the frontend phase: subjects, teachers CRUD, timetable list, dashboard summary."""
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from tests.conftest import SETTINGS

pytestmark = pytest.mark.asyncio


async def test_all_new_endpoints_require_auth(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for method, url in [("get", "/api/v1/subjects"), ("get", "/api/v1/teachers"), ("post", "/api/v1/teachers"),
                            ("get", "/api/v1/teachers/1"), ("patch", "/api/v1/teachers/1"),
                            ("delete", "/api/v1/teachers/1"), ("get", "/api/v1/timetables"),
                            ("get", "/api/v1/dashboard/summary")]:
            r = await getattr(c, method)(url)
            assert r.status_code == 401, (method, url, r.status_code)


async def test_subjects_and_teacher_list(api):
    subjects = (await api.get("/api/v1/subjects")).json()
    teachers = (await api.get("/api/v1/teachers")).json()
    assert subjects and teachers
    names = {s["id"]: s["name"] for s in subjects}
    for t in teachers:
        assert t["primary_subject_name"] == names[t["primary_subject_id"]]


async def test_teacher_crud_roundtrip(api):
    sid = (await api.get("/api/v1/subjects")).json()[0]["id"]
    r = await api.post("/api/v1/teachers", json={"name": "  Ms Test  ", "primary_subject_id": sid,
                                                 "max_daily_periods": 5, "max_weekly_periods": 25})
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["name"] == "Ms Test" and t["active"] is True
    assert (await api.get(f"/api/v1/teachers/{t['id']}")).json()["name"] == "Ms Test"

    r = await api.patch(f"/api/v1/teachers/{t['id']}", json={"active": False, "max_consecutive_periods": 3})
    assert r.status_code == 200 and r.json()["active"] is False and r.json()["max_consecutive_periods"] == 3
    inactive = (await api.get("/api/v1/teachers", params={"active": "false"})).json()
    assert [x["id"] for x in inactive] == [t["id"]]
    found = (await api.get("/api/v1/teachers", params={"q": "ms te"})).json()
    assert [x["id"] for x in found] == [t["id"]]

    assert (await api.delete(f"/api/v1/teachers/{t['id']}")).status_code == 204
    assert (await api.get(f"/api/v1/teachers/{t['id']}")).status_code == 404


@pytest.mark.parametrize("payload", [
    {"name": "", "primary_subject_id": 1},
    {"name": "   ", "primary_subject_id": 1},
    {"name": "X", "primary_subject_id": 999999},
    {"name": "X", "primary_subject_id": 1, "max_daily_periods": 9, "max_weekly_periods": 5},
    {"name": "X", "primary_subject_id": 1, "max_consecutive_periods": 0},
    {"name": "X", "primary_subject_id": 1, "surprise": 1},
])
async def test_teacher_validation_rejects_bad_input(api, payload):
    assert (await api.post("/api/v1/teachers", json=payload)).status_code == 422


async def test_patch_cannot_null_required_or_break_daily_weekly(api):
    t = (await api.get("/api/v1/teachers")).json()[0]
    assert (await api.patch(f"/api/v1/teachers/{t['id']}", json={"name": None})).status_code == 422
    r = await api.patch(f"/api/v1/teachers/{t['id']}", json={"max_daily_periods": 12, "max_weekly_periods": 3})
    assert r.status_code == 422
    assert (await api.patch("/api/v1/teachers/999999", json={"active": False})).status_code == 404


async def test_delete_teacher_used_by_a_timetable_is_refused(api):
    r = await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})
    assert r.status_code == 200 and r.json()["status"] == "DRAFT", r.text
    tid = (await api.get(f"/api/v1/timetables/{r.json()['id']}")).json()["entries"][0]["teacher_id"]
    r = await api.delete(f"/api/v1/teachers/{tid}")
    assert r.status_code == 409
    assert (await api.get(f"/api/v1/teachers/{tid}")).status_code == 200  # still there after rollback


async def test_timetable_list_and_dashboard(api):
    assert (await api.get("/api/v1/timetables")).json() == []
    d = (await api.get("/api/v1/dashboard/summary")).json()
    assert d["timetables_total"] == 0 and d["approved_timetable_id"] is None and d["latest_timetable_id"] is None
    assert d["teachers_total"] >= d["teachers_active"] > 0

    first = (await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})).json()
    second = (await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})).json()
    lst = (await api.get("/api/v1/timetables")).json()
    assert [x["id"] for x in lst] == [second["id"], first["id"]]  # newest first
    assert all("entries" not in x for x in lst)
    d = (await api.get("/api/v1/dashboard/summary")).json()
    assert d["timetables_total"] == 2 and d["latest_timetable_id"] == second["id"]

    assert (await api.post(f"/api/v1/timetables/{first['id']}/approve")).status_code == 200
    assert (await api.get("/api/v1/dashboard/summary")).json()["approved_timetable_id"] == first["id"]
