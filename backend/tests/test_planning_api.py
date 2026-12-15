"""Teacher assignments, availability, weekly requirements, double periods and engine integration.

Every test runs on SQLite and on real PostgreSQL (the `backend` fixture parameter)."""
from collections import defaultdict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.main import create_app
from app.scheduling import models as m
from app.scheduling.data_loader import load_problem
from tests.conftest import SETTINGS, token

pytestmark = pytest.mark.asyncio
YEAR = {"name": "2026-27", "start_date": "2026-06-01", "end_date": "2027-03-31"}
# 3 periods, break, 3 periods  ->  6 teaching periods/day, two adjacent-pair runs of 3 (one double each)
SLOTS = [{"number": 1, "kind": "TEACHING"}, {"number": 2, "kind": "TEACHING"}, {"number": 3, "kind": "TEACHING"},
         {"number": 4, "kind": "BREAK"}, {"number": 5, "kind": "TEACHING"}, {"number": 6, "kind": "TEACHING"},
         {"number": 7, "kind": "TEACHING"}]


@pytest_asyncio.fixture
async def blank(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        c.sf = session_factory
        c.app_ = app
        yield c


async def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


async def configure(c, days=(0, 1, 2, 3, 4), slots=SLOTS):
    await ok(await c.put("/api/v1/school-settings", json={"working_days": list(days)}))
    return await ok(await c.put("/api/v1/period-slots", json={"slots": slots}))


async def subject(c, name, code, **kw):
    return (await ok(await c.post("/api/v1/subjects", json={"name": name, "code": code, **kw}), 201))["id"]


async def teacher(c, name, subject_id, **kw):
    return (await ok(await c.post("/api/v1/teachers", json={"name": name, "primary_subject_id": subject_id, **kw}), 201))["id"]


async def mini(c, *, configured=True):
    """Grade 6 with sections A, B; subjects Maths+Telugu; one teacher each. Returns ids."""
    if configured:
        await configure(c)
    y = await ok(await c.post("/api/v1/academic-years", json=YEAR), 201)
    cl = await ok(await c.post("/api/v1/classes", json={"academic_year_id": y["id"], "grade": 6}), 201)
    a = (await ok(await c.post("/api/v1/sections", json={"class_id": cl["id"], "label": "A"}), 201))["id"]
    b = (await ok(await c.post("/api/v1/sections", json={"class_id": cl["id"], "label": "B"}), 201))["id"]
    maths, tel = await subject(c, "Maths", "MAT"), await subject(c, "Telugu", "TEL")
    return {"year": y["id"], "class": cl["id"], "A": a, "B": b, "maths": maths, "tel": tel,
            "t_maths": await teacher(c, "Ravi", maths), "t_tel": await teacher(c, "Lakshmi", tel)}


# ===================================================================================== authorization
ENDPOINTS = [("get", "/api/v1/schedule-structure"), ("put", "/api/v1/school-settings"), ("put", "/api/v1/period-slots"),
             ("get", "/api/v1/teacher-assignments"), ("post", "/api/v1/teacher-assignments"), ("post", "/api/v1/teacher-assignments/bulk"),
             ("get", "/api/v1/teacher-assignments/workload"), ("get", "/api/v1/teacher-assignments/1"),
             ("patch", "/api/v1/teacher-assignments/1"), ("delete", "/api/v1/teacher-assignments/1"),
             ("get", "/api/v1/teachers/1/availability"), ("put", "/api/v1/teachers/1/availability"),
             ("get", "/api/v1/requirements"), ("post", "/api/v1/requirements"), ("get", "/api/v1/requirements/overview"),
             ("get", "/api/v1/requirements/1"), ("patch", "/api/v1/requirements/1"), ("delete", "/api/v1/requirements/1"),
             ("get", "/api/v1/sections/1/requirements"), ("put", "/api/v1/sections/1/requirements"),
             ("post", "/api/v1/sections/1/requirements/copy-from/2")]


async def test_every_endpoint_rejects_anonymous_and_non_principal_callers(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for method, url in ENDPOINTS:
            assert (await getattr(c, method)(url)).status_code == 401, (method, url)
            assert (await getattr(c, method)(url, headers={"Authorization": f"Bearer {token(role='teacher')}"})).status_code == 403, (method, url)
            assert (await getattr(c, method)(url, headers={"Authorization": "Bearer junk"})).status_code == 401, (method, url)


# ===================================================================================== schedule structure
async def test_structure_is_never_defaulted(blank):
    s = await ok(await blank.get("/api/v1/schedule-structure"))
    assert s["configured"] is False and s["working_days"] == [] and s["periods"] == [] and s["weekly_capacity"] == 0


async def test_structure_validation_and_capacity(blank):
    for bad in ({"working_days": []}, {"working_days": [0, 0]}, {"working_days": [7]}, {"working_days": [-1]}, {"working_days": [1], "x": 1}):
        assert (await blank.put("/api/v1/school-settings", json=bad)).status_code == 422, bad
    slot = lambda n, k="TEACHING", **kw: {"number": n, "kind": k, **kw}
    for bad in ([], [slot(2)], [slot(1), slot(3)], [slot(1, "BREAK")], [slot(1, "NAP")],
                [slot(1, start_time="09:00")], [slot(1, start_time="9am", end_time="10:00")],
                [slot(1, start_time="10:00", end_time="09:00")],
                [slot(1, start_time="09:00", end_time="10:00"), slot(2, start_time="09:30", end_time="10:30")]):
        assert (await blank.put("/api/v1/period-slots", json={"slots": bad})).status_code == 422, bad
    s = await configure(blank)
    assert s["configured"] and s["teaching_periods_per_day"] == 6 and s["weekly_capacity"] == 30 and s["double_capacity"] == 10
    assert s["working_day_names"] == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    assert [p["kind"] for p in s["periods"]][3] == "BREAK"


async def test_structure_with_no_adjacent_teaching_periods_has_no_double_capacity(blank):
    s = await configure(blank, slots=[{"number": 1, "kind": "TEACHING"}, {"number": 2, "kind": "BREAK"}, {"number": 3, "kind": "TEACHING"}])
    assert s["weekly_capacity"] == 10 and s["double_capacity"] == 0


async def test_structure_is_locked_once_timetables_exist(api):
    s = await ok(await api.get("/api/v1/schedule-structure"))
    assert s["weekly_capacity"] == 48
    assert (await ok(await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})))["status"] == "DRAFT"
    same = [{"number": p["number"], "kind": p["kind"], "label": "Renamed " + str(p["number"]), "start_time": p["start_time"], "end_time": p["end_time"]} for p in s["periods"]]
    assert (await api.put("/api/v1/period-slots", json={"slots": same})).status_code == 200          # labels/times may change
    changed = [{**x, "kind": "TEACHING"} if x["number"] == 4 else x for x in same]
    assert (await api.put("/api/v1/period-slots", json={"slots": changed})).status_code == 409        # kinds may not
    assert (await api.put("/api/v1/school-settings", json={"working_days": [0, 1, 2]})).status_code == 409


# ===================================================================================== teacher assignments
async def test_assignment_create_shows_subject_and_requirement(blank):
    ids = await mini(blank)
    await ok(await blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["maths"], "weekly_periods": 6}), 201)
    a = await ok(await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["A"]}), 201)
    assert (a["teacher_name"], a["subject_name"], a["section_name"], a["grade"], a["active"], a["required_periods"]) == ("Ravi", "Maths", "6A", 6, True, 6)
    b = await ok(await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["B"], "subject_id": ids["maths"]}), 201)
    assert b["required_periods"] is None                      # no requirement configured for 6B yet: shown honestly, not guessed
    async with blank.sf() as s:
        rows = (await s.execute(select(m.TeacherSectionEligibility))).scalars().all()
        assert {(r.teacher_id, r.section_id, r.active) for r in rows} == {(ids["t_maths"], ids["A"], True), (ids["t_maths"], ids["B"], True)}


async def test_assignment_eligibility_rules(blank):
    ids = await mini(blank)
    post = lambda **kw: blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["A"], **kw})
    # teacher teaches Maths: asking for Telugu is a compatibility error that names both subjects
    r = await post(subject_id=ids["tel"])
    assert r.status_code == 422 and "Maths" in r.json()["detail"] and "Telugu" in r.json()["detail"]
    assert (await blank.post("/api/v1/teacher-assignments", json={"teacher_id": 999, "section_id": ids["A"]})).status_code == 422
    assert (await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": 999})).status_code == 422
    assert (await blank.post("/api/v1/teacher-assignments", json={"teacher_id": 0, "section_id": 1})).status_code == 422
    assert (await post(surprise=1)).status_code == 422
    # inactive section
    await ok(await blank.patch(f"/api/v1/sections/{ids['B']}", json={"active": False}))
    r = await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["B"]})
    assert r.status_code == 422 and "inactive" in r.json()["detail"]
    # inactive teacher
    await ok(await blank.patch(f"/api/v1/teachers/{ids['t_tel']}", json={"active": False}))
    r = await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_tel"], "section_id": ids["A"]})
    assert r.status_code == 422 and "inactive" in r.json()["detail"]
    # inactive subject (the teacher's primary subject)
    await ok(await blank.patch(f"/api/v1/subjects/{ids['maths']}", json={"active": False}))
    r = await post()
    assert r.status_code == 422 and "inactive" in r.json()["detail"]
    assert (await ok(await blank.get("/api/v1/teacher-assignments"))) == []        # nothing was stored by any rejected call


async def test_duplicate_assignment_is_rejected_even_when_inactive(blank):
    ids = await mini(blank)
    body = {"teacher_id": ids["t_maths"], "section_id": ids["A"]}
    a = await ok(await blank.post("/api/v1/teacher-assignments", json=body), 201)
    r = await blank.post("/api/v1/teacher-assignments", json=body)
    assert r.status_code == 409 and "already assigned" in r.json()["detail"]
    await ok(await blank.patch(f"/api/v1/teacher-assignments/{a['id']}", json={"active": False}))
    r = await blank.post("/api/v1/teacher-assignments", json=body)
    assert r.status_code == 409 and "reactivate" in r.json()["detail"]
    assert len(await ok(await blank.get("/api/v1/teacher-assignments"))) == 1


async def test_bulk_assignment_skips_existing_and_is_all_or_nothing_on_validation(blank):
    ids = await mini(blank)
    await ok(await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["A"]}), 201)
    out = await ok(await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_maths"], "section_ids": [ids["A"], ids["B"]]}), 201)
    assert [a["section_name"] for a in out["created"]] == ["6B"] and out["already_assigned"] == [ids["A"]]
    # one invalid section id: nothing at all is created for the others
    r = await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_tel"], "section_ids": [ids["A"], 99999]})
    assert r.status_code == 422
    assert [a["teacher_name"] for a in await ok(await blank.get("/api/v1/teacher-assignments"))] == ["Ravi", "Ravi"]
    assert (await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_tel"], "section_ids": [ids["A"], ids["A"]]})).status_code == 422
    assert (await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_tel"], "section_ids": []})).status_code == 422


async def test_edit_deactivate_reactivate_move_and_delete(blank):
    ids = await mini(blank)
    a = await ok(await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["A"]}), 201)
    url = f"/api/v1/teacher-assignments/{a['id']}"
    assert (await ok(await blank.patch(url, json={"active": False})))["active"] is False
    assert (await ok(await blank.patch(url, json={"active": True})))["active"] is True
    moved = await ok(await blank.patch(url, json={"section_id": ids["B"]}))
    assert moved["section_name"] == "6B" and moved["id"] == a["id"]
    other = await ok(await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["A"]}), 201)
    assert (await blank.patch(url, json={"section_id": ids["A"]})).status_code == 409                 # would duplicate
    assert (await blank.patch(url, json={"section_id": 999})).status_code == 422
    assert (await blank.patch(url, json={"active": None})).status_code == 422
    assert (await blank.patch("/api/v1/teacher-assignments/9999", json={"active": False})).status_code == 404
    # reactivating is validated against the teacher's CURRENT state
    await ok(await blank.patch(f"/api/v1/teacher-assignments/{other['id']}", json={"active": False}))
    await ok(await blank.patch(f"/api/v1/teachers/{ids['t_maths']}", json={"active": False}))
    assert (await blank.patch(f"/api/v1/teacher-assignments/{other['id']}", json={"active": True})).status_code == 422
    assert (await blank.delete(url)).status_code == 204
    assert (await blank.get(url)).status_code == 404 and (await blank.delete(url)).status_code == 404


async def test_assignment_list_filters_and_workload(blank):
    ids = await mini(blank)
    for sec, sub, w in ((ids["A"], ids["maths"], 6), (ids["B"], ids["maths"], 6), (ids["A"], ids["tel"], 5)):
        await ok(await blank.post("/api/v1/requirements", json={"section_id": sec, "subject_id": sub, "weekly_periods": w}), 201)
    await ok(await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_maths"], "section_ids": [ids["A"], ids["B"]]}), 201)
    await ok(await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_tel"], "section_ids": [ids["A"], ids["B"]]}), 201)
    names = lambda r: [a["section_name"] + "/" + a["teacher_name"] for a in r]
    assert names(await ok(await blank.get("/api/v1/teacher-assignments", params={"teacher_id": ids["t_tel"]}))) == ["6A/Lakshmi", "6B/Lakshmi"]
    assert names(await ok(await blank.get("/api/v1/teacher-assignments", params={"section_id": ids["B"]}))) == ["6B/Lakshmi", "6B/Ravi"]
    assert names(await ok(await blank.get("/api/v1/teacher-assignments", params={"q": "rav"}))) == ["6A/Ravi", "6B/Ravi"]
    assert names(await ok(await blank.get("/api/v1/teacher-assignments", params={"q": "telugu", "grade": 6}))) == ["6A/Lakshmi", "6B/Lakshmi"]
    assert names(await ok(await blank.get("/api/v1/teacher-assignments", params={"subject_id": ids["maths"], "active": "true"}))) == ["6A/Ravi", "6B/Ravi"]

    w = {x["teacher_name"]: x for x in await ok(await blank.get("/api/v1/teacher-assignments/workload"))}
    assert w["Ravi"]["assigned_sections"] == ["6A", "6B"] and w["Ravi"]["required_weekly_periods"] == 12 and w["Ravi"]["overloaded"] is False
    assert w["Lakshmi"]["required_weekly_periods"] == 5 and w["Lakshmi"]["sections_without_requirement"] == ["6B"]
    assert w["Ravi"]["utilisation_percent"] == 40                                                       # 12 / 30
    await ok(await blank.patch(f"/api/v1/teachers/{ids['t_maths']}", json={"max_weekly_periods": 10}))
    w = {x["teacher_name"]: x for x in await ok(await blank.get("/api/v1/teacher-assignments/workload"))}
    assert w["Ravi"]["overloaded"] is True


async def test_inactive_assignment_is_invisible_to_the_solver(blank):
    ids = await mini(blank)
    a = await ok(await blank.post("/api/v1/teacher-assignments", json={"teacher_id": ids["t_maths"], "section_id": ids["A"]}), 201)
    async with blank.sf() as s:
        assert [t.eligible_sections for t in (await load_problem(s)).teachers if t.id == ids["t_maths"]] == [frozenset({ids["A"]})]
    await ok(await blank.patch(f"/api/v1/teacher-assignments/{a['id']}", json={"active": False}))
    async with blank.sf() as s:
        assert [t.eligible_sections for t in (await load_problem(s)).teachers if t.id == ids["t_maths"]] == [frozenset()]


# ===================================================================================== availability & limits
async def test_availability_grid_roundtrip_and_storage(blank):
    ids = await mini(blank)
    url = f"/api/v1/teachers/{ids['t_tel']}/availability"
    g = await ok(await blank.get(url))
    assert g["configured"] and g["working_days"] == [0, 1, 2, 3, 4] and [p["number"] for p in g["periods"]] == [1, 2, 3, 5, 6, 7]
    assert all(all(d["available"].values()) for d in g["days"]) and g["available_periods_per_week"] == 30   # default: fully available
    cells = [{"day": 0, "period": 3}, {"day": 1, "period": 2}] + [{"day": 4, "period": p} for p in (1, 2, 3, 5, 6, 7)]
    g = await ok(await blank.put(url, json={"unavailable": cells, "limits": {"max_daily_periods": 5, "max_weekly_periods": 22, "max_consecutive_periods": 3}}))
    mon, tue, fri = g["days"][0]["available"], g["days"][1]["available"], g["days"][4]["available"]
    assert mon["3"] is False and mon["2"] is True and tue["2"] is False and not any(fri.values())
    assert g["available_periods_per_week"] == 30 - 8 and g["available_per_day"]["4"] == 0
    assert g["limits"] == {"max_daily_periods": 5, "max_weekly_periods": 22, "max_consecutive_periods": 3}
    async with blank.sf() as s:
        rows = {(r.day, r.period) for r in (await s.execute(select(m.TeacherUnavailability).where(
            m.TeacherUnavailability.teacher_id == ids["t_tel"]))).scalars()}
        t = await s.get(m.Teacher, ids["t_tel"])
        assert rows == {(0, 3), (1, 2), (4, None)}                        # a fully blocked day is stored as one whole-day row
        assert (t.max_daily_periods, t.max_weekly_periods, t.max_consecutive_periods) == (5, 22, 3)
        prob = await load_problem(s)
        tel = next(x for x in prob.teachers if x.id == ids["t_tel"])
        assert (0, 3) in tel.unavailable and (1, 2) in tel.unavailable and all((4, p) in tel.unavailable for p in range(1, 8))
        assert (0, 1) not in tel.unavailable
    # replacing the grid replaces, never merges
    g = await ok(await blank.put(url, json={"unavailable": [{"day": 2, "period": 5}]}))
    assert g["available_periods_per_week"] == 29
    assert g["limits"]["max_weekly_periods"] == 22                          # limits untouched when not supplied
    g = await ok(await blank.put(url, json={"unavailable": []}))
    assert g["available_periods_per_week"] == 30


async def test_availability_validation(blank):
    ids = await mini(blank)
    url = f"/api/v1/teachers/{ids['t_tel']}/availability"
    put = lambda body: blank.put(url, json=body)
    r = await put({"unavailable": [{"day": 5, "period": 1}]})
    assert r.status_code == 422 and "not a working day" in r.json()["detail"]
    r = await put({"unavailable": [{"day": 0, "period": 4}]})
    assert r.status_code == 422 and "not a teaching period" in r.json()["detail"]
    assert (await put({"unavailable": [{"day": 0, "period": 99}]})).status_code == 422
    r = await put({"unavailable": [{"day": 0, "period": 1}, {"day": 0, "period": 1}]})
    assert r.status_code == 422 and "twice" in r.json()["detail"]
    assert (await put({"unavailable": [{"day": 9, "period": 1}]})).status_code == 422
    assert (await put({"limits": {"max_daily_periods": 9, "max_weekly_periods": 5}})).status_code == 422       # daily > weekly
    assert (await put({"limits": {"max_daily_periods": 5, "max_weekly_periods": 20, "max_consecutive_periods": 0}})).status_code == 422
    assert (await put({"limits": {"max_daily_periods": 5}})).status_code == 422
    assert (await put({"nonsense": 1})).status_code == 422
    assert (await blank.get("/api/v1/teachers/999/availability")).status_code == 404
    assert (await blank.put("/api/v1/teachers/999/availability", json={"unavailable": []})).status_code == 404
    g = await ok(await blank.get(url))
    assert g["available_periods_per_week"] == 30                               # every rejected PUT changed nothing


async def test_availability_requires_a_configured_school(blank):
    t = await teacher(blank, "T", await subject(blank, "Maths", "MAT"))
    g = await ok(await blank.get(f"/api/v1/teachers/{t}/availability"))
    assert g["configured"] is False and g["days"] == [] and g["issues"][0]["code"] == "STRUCTURE_NOT_CONFIGURED"
    r = await blank.put(f"/api/v1/teachers/{t}/availability", json={"unavailable": []})
    assert r.status_code == 409 and "not configured" in r.json()["detail"]


async def test_availability_issues_flag_impossible_workloads(blank):
    ids = await mini(blank)
    for sec in (ids["A"], ids["B"]):
        await ok(await blank.post("/api/v1/requirements", json={"section_id": sec, "subject_id": ids["maths"], "weekly_periods": 8}), 201)
    await ok(await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_maths"], "section_ids": [ids["A"], ids["B"]]}), 201)
    url = f"/api/v1/teachers/{ids['t_maths']}/availability"
    g = await ok(await blank.get(url))
    assert g["required_weekly_periods"] == 16 and g["effective_weekly_capacity"] == 30 and g["issues"] == []
    # limits that cannot fit 16 periods/week: error
    g = await ok(await blank.put(url, json={"unavailable": [], "limits": {"max_daily_periods": 3, "max_weekly_periods": 12}}))
    assert [i["code"] for i in g["issues"] if i["level"] == "error"] == ["DEMAND_EXCEEDS_CAPACITY"]
    assert g["effective_weekly_capacity"] == 12
    # availability that cannot fit it either (only Monday + Tuesday open)
    block = [{"day": d, "period": p} for d in (2, 3, 4) for p in (1, 2, 3, 5, 6, 7)]
    g = await ok(await blank.put(url, json={"unavailable": block, "limits": {"max_daily_periods": 6, "max_weekly_periods": 30}}))
    codes = {i["code"]: i["level"] for i in g["issues"]}
    assert codes["DEMAND_EXCEEDS_CAPACITY"] == "error" and codes["WEEKLY_LIMIT_ABOVE_AVAILABILITY"] == "warning"
    assert g["available_periods_per_week"] == 12 and g["effective_weekly_capacity"] == 12
    g = await ok(await blank.put(url, json={"unavailable": [], "limits": {"max_daily_periods": 9, "max_weekly_periods": 30}}))
    assert "DAILY_LIMIT_ABOVE_AVAILABILITY" in {i["code"] for i in g["issues"]}


# ===================================================================================== weekly requirements
async def test_requirement_create_summary_and_numbers(blank):
    ids = await mini(blank)
    r = await ok(await blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["maths"], "weekly_periods": 6}), 201)
    assert (r["section_name"], r["subject_code"], r["weekly_periods"], r["double_blocks"], r["session_type"], r["single_periods"]) == ("6A", "MAT", 6, 0, "REGULAR", 6)
    await ok(await blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["tel"], "weekly_periods": 5}), 201)
    s = await ok(await blank.get(f"/api/v1/sections/{ids['A']}/requirements"))
    assert (s["capacity"], s["allocated"], s["remaining"]) == (30, 11, 19)
    assert {i["code"] for i in s["issues"]} == {"NO_TEACHER", "FREE_PERIODS"}      # honest: nobody is assigned yet
    await ok(await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": ids["t_maths"], "section_ids": [ids["A"]]}), 201)
    s = await ok(await blank.get(f"/api/v1/sections/{ids['A']}/requirements"))
    assert sum(1 for i in s["issues"] if i["code"] == "NO_TEACHER") == 1               # only Telugu still lacks a teacher
    ov = {o["section_name"]: o for o in await ok(await blank.get("/api/v1/requirements/overview"))}
    assert (ov["6A"]["allocated"], ov["6A"]["remaining"], ov["6A"]["subjects"], ov["6A"]["subjects_without_teacher"]) == (11, 19, 2, 1)
    assert (ov["6B"]["allocated"], ov["6B"]["remaining"]) == (0, 30)
    async with blank.sf() as session:
        rows = (await session.execute(select(m.SectionSubjectRequirement))).scalars().all()
        assert sorted((x.weekly_periods, x.session_type) for x in rows) == [(5, "REGULAR"), (6, "REGULAR")]


async def test_requirement_reference_and_duplicate_validation(blank):
    ids = await mini(blank)
    post = lambda **kw: blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["maths"], "weekly_periods": 5, **kw})
    assert (await post(section_id=999)).status_code == 422
    assert (await post(subject_id=999)).status_code == 422
    for bad in ({"weekly_periods": 0}, {"weekly_periods": -2}, {"weekly_periods": 61}, {"double_blocks": -1}, {"session_type": "NAP"}, {"x": 1}):
        assert (await post(**bad)).status_code == 422, bad
    await ok(await post(), 201)
    r = await post()
    assert r.status_code == 409 and "edit it instead" in r.json()["detail"]
    await ok(await blank.patch(f"/api/v1/subjects/{ids['tel']}", json={"active": False}))
    r = await post(subject_id=ids["tel"])
    assert r.status_code == 422 and "inactive" in r.json()["detail"]
    await ok(await blank.patch(f"/api/v1/sections/{ids['B']}", json={"active": False}))
    assert (await post(section_id=ids["B"])).status_code == 422
    assert len(await ok(await blank.get("/api/v1/requirements"))) == 1


async def test_insufficient_capacity_is_rejected_not_stored(blank):
    ids = await mini(blank)                         # capacity 5 days x 6 periods = 30
    post = lambda sub, w, **kw: blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": sub, "weekly_periods": w, **kw})
    r = await post(ids["maths"], 31)
    assert r.status_code == 422 and "30 teaching slots" in r.json()["detail"]
    await ok(await post(ids["maths"], 20), 201)
    r = await post(ids["tel"], 11)                  # 20 + 11 = 31 > 30
    assert r.status_code == 422 and "31" in r.json()["detail"] and "1 too many" in r.json()["detail"]
    await ok(await post(ids["tel"], 10), 201)       # exactly full is fine
    s = await ok(await blank.get(f"/api/v1/sections/{ids['A']}/requirements"))
    assert (s["allocated"], s["remaining"]) == (30, 0)
    req = s["requirements"][0]
    # raising an existing one beyond the remaining capacity is rejected too, and leaves it unchanged
    maths = next(x for x in s["requirements"] if x["subject_code"] == "MAT")
    assert (await blank.patch(f"/api/v1/requirements/{maths['id']}", json={"weekly_periods": 21})).status_code == 422
    assert (await ok(await blank.get(f"/api/v1/requirements/{maths['id']}")))["weekly_periods"] == 20
    assert (await ok(await blank.patch(f"/api/v1/requirements/{maths['id']}", json={"weekly_periods": 19})))["weekly_periods"] == 19
    assert req["section_id"] == ids["A"]


async def test_requirements_need_a_configured_school(blank):
    ids = await mini(blank, configured=False)
    r = await blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["maths"], "weekly_periods": 5})
    assert r.status_code == 409 and "not configured" in r.json()["detail"]
    s = await ok(await blank.get(f"/api/v1/sections/{ids['A']}/requirements"))
    assert s["capacity"] == 0 and s["issues"][0]["code"] == "STRUCTURE_NOT_CONFIGURED"


async def test_double_period_and_special_session_rules(blank):
    ids = await mini(blank)
    post = lambda **kw: blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["maths"], "weekly_periods": 4, **kw})
    r = await post(double_blocks=3)                                            # 3 doubles = 6 > 4 weekly
    assert r.status_code == 422 and "6 periods" in r.json()["detail"]
    r = await post(session_type="LAB")                                         # a lab is a double
    assert r.status_code == 422 and "double" in r.json()["detail"]
    assert (await post(session_type="practical")).status_code == 422
    r = await post(weekly_periods=30, double_blocks=11)                        # 11 doubles > the 10 a week can hold
    assert r.status_code == 422 and "10" in r.json()["detail"]
    lab = await ok(await post(session_type="lab", double_blocks=1), 201)
    assert (lab["session_type"], lab["double_blocks"], lab["double_periods"], lab["single_periods"]) == ("LAB", 1, 2, 2)
    act = await ok(await blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["tel"], "weekly_periods": 2, "session_type": "ACTIVITY"}), 201)
    assert act["session_type"] == "ACTIVITY" and act["double_blocks"] == 0
    # the double-block total across the section is capped too
    await ok(await blank.patch(f"/api/v1/requirements/{lab['id']}", json={"weekly_periods": 20, "double_blocks": 10}))
    r = await blank.patch(f"/api/v1/requirements/{act['id']}", json={"weekly_periods": 4, "double_blocks": 1})
    assert r.status_code == 422 and "double blocks in total" in r.json()["detail"]
    # editing a lab back to zero doubles is refused while it is still a LAB
    assert (await blank.patch(f"/api/v1/requirements/{lab['id']}", json={"double_blocks": 0})).status_code == 422
    assert (await ok(await blank.patch(f"/api/v1/requirements/{lab['id']}", json={"double_blocks": 0, "session_type": "REGULAR"})))["double_blocks"] == 0


async def test_doubles_are_impossible_when_no_periods_are_adjacent(blank):
    await configure(blank, slots=[{"number": 1, "kind": "TEACHING"}, {"number": 2, "kind": "BREAK"}, {"number": 3, "kind": "TEACHING"},
                                  {"number": 4, "kind": "BREAK"}, {"number": 5, "kind": "TEACHING"}])
    ids = await mini(blank, configured=False)
    r = await blank.post("/api/v1/requirements", json={"section_id": ids["A"], "subject_id": ids["maths"], "weekly_periods": 4, "double_blocks": 1})
    assert r.status_code == 422 and "no two teaching periods are adjacent" in r.json()["detail"]


async def test_bulk_replace_is_atomic_and_validated_as_a_whole(blank):
    ids = await mini(blank)
    put = lambda sec, items: blank.put(f"/api/v1/sections/{sec}/requirements", json={"requirements": items})
    good = [{"subject_id": ids["maths"], "weekly_periods": 6}, {"subject_id": ids["tel"], "weekly_periods": 5}]
    s = await ok(await put(ids["A"], good))
    assert (s["allocated"], s["remaining"], len(s["requirements"])) == (11, 19, 2)
    # a set containing one invalid item changes NOTHING (the old two rows survive)
    for bad in ([{"subject_id": ids["maths"], "weekly_periods": 6}, {"subject_id": 999, "weekly_periods": 5}],
                [{"subject_id": ids["maths"], "weekly_periods": 6}, {"subject_id": ids["maths"], "weekly_periods": 2}],
                [{"subject_id": ids["maths"], "weekly_periods": 20}, {"subject_id": ids["tel"], "weekly_periods": 11}],
                [{"subject_id": ids["maths"], "weekly_periods": 3, "session_type": "LAB"}]):
        assert (await put(ids["A"], bad)).status_code == 422, bad
    s = await ok(await blank.get(f"/api/v1/sections/{ids['A']}/requirements"))
    assert sorted((r["subject_code"], r["weekly_periods"]) for r in s["requirements"]) == [("MAT", 6), ("TEL", 5)]
    assert (await put(9999, good)).status_code == 404
    # sections are configured separately: B has its own allocation
    s = await ok(await put(ids["B"], [{"subject_id": ids["maths"], "weekly_periods": 4}]))
    assert s["allocated"] == 4
    assert (await ok(await blank.get(f"/api/v1/sections/{ids['A']}/requirements")))["allocated"] == 11
    s = await ok(await put(ids["A"], []))                                       # an empty set clears the section
    assert s["allocated"] == 0 and s["requirements"] == []


async def test_copy_requirements_from_another_section(blank):
    ids = await mini(blank)
    await ok(await blank.put(f"/api/v1/sections/{ids['A']}/requirements", json={"requirements": [
        {"subject_id": ids["maths"], "weekly_periods": 6}, {"subject_id": ids["tel"], "weekly_periods": 4, "double_blocks": 1, "session_type": "PRACTICAL"}]}))
    await ok(await blank.put(f"/api/v1/sections/{ids['B']}/requirements", json={"requirements": [{"subject_id": ids["maths"], "weekly_periods": 1}]}))
    s = await ok(await blank.post(f"/api/v1/sections/{ids['B']}/requirements/copy-from/{ids['A']}"))
    assert sorted((r["subject_code"], r["weekly_periods"], r["double_blocks"], r["session_type"]) for r in s["requirements"]) == [("MAT", 6, 0, "REGULAR"), ("TEL", 4, 1, "PRACTICAL")]
    assert (await blank.post(f"/api/v1/sections/{ids['A']}/requirements/copy-from/{ids['A']}")).status_code == 422
    assert (await blank.post(f"/api/v1/sections/{ids['A']}/requirements/copy-from/999")).status_code == 404


async def test_requirement_delete_filters_and_persistence(blank):
    ids = await mini(blank)
    await ok(await blank.put(f"/api/v1/sections/{ids['A']}/requirements", json={"requirements": [
        {"subject_id": ids["maths"], "weekly_periods": 6}, {"subject_id": ids["tel"], "weekly_periods": 5}]}))
    assert len(await ok(await blank.get("/api/v1/requirements", params={"section_id": ids["A"]}))) == 2
    assert len(await ok(await blank.get("/api/v1/requirements", params={"subject_id": ids["tel"]}))) == 1
    assert len(await ok(await blank.get("/api/v1/requirements", params={"grade": 7}))) == 0
    rid = (await ok(await blank.get("/api/v1/requirements", params={"subject_id": ids["tel"]})))[0]["id"]
    assert (await blank.delete(f"/api/v1/requirements/{rid}")).status_code == 204
    assert (await blank.delete(f"/api/v1/requirements/{rid}")).status_code == 404
    async with blank.sf() as session:          # a fresh session sees exactly what was committed
        rows = (await session.execute(select(m.SectionSubjectRequirement))).scalars().all()
        assert [(r.section_id, r.subject_id, r.weekly_periods) for r in rows] == [(ids["A"], ids["maths"], 6)]


# ===================================================================================== engine integration
def _entries_by(entries, key):
    out = defaultdict(list)
    for e in entries:
        out[key(e)].append(e)
    return out


async def generate(c, **kw):
    return await ok(await c.post("/api/v1/timetables/generate", json={"time_limit_seconds": 30, "num_workers": 1, **kw}))


async def test_unavailable_periods_set_through_the_api_are_never_scheduled(api):
    teachers = (await ok(await api.get("/api/v1/teachers")))
    telugu = next(t for t in teachers if t["primary_subject_name"] == "Telugu")
    blocked = [{"day": 0, "period": p} for p in (1, 2, 3, 5, 6, 7, 9, 10)] + [{"day": 2, "period": 1}, {"day": 3, "period": 10}]
    await ok(await api.put(f"/api/v1/teachers/{telugu['id']}/availability", json={"unavailable": blocked}))
    tt = await generate(api)
    assert tt["status"] == "DRAFT", tt
    entries = (await ok(await api.get(f"/api/v1/timetables/{tt['id']}")))["entries"]
    mine = [(e["day"], e["period"]) for e in entries if e["teacher_id"] == telugu["id"]]
    assert mine and not set(mine) & {(c["day"], c["period"]) for c in blocked}
    assert (await ok(await api.post(f"/api/v1/timetables/{tt['id']}/validate")))["is_valid"] is True


async def test_daily_weekly_and_consecutive_limits_set_through_the_api_are_obeyed(api):
    teachers = await ok(await api.get("/api/v1/teachers"))
    maths = [t for t in teachers if t["primary_subject_name"] == "Mathematics"]
    one, two = maths[0], maths[1]
    # 6 periods/week for one section: daily=1, weekly=6, consecutive=1 is binding yet exactly feasible
    await ok(await api.put(f"/api/v1/teachers/{one['id']}/availability", json={"unavailable": [], "limits": {
        "max_daily_periods": 1, "max_weekly_periods": 6, "max_consecutive_periods": 1}}))
    await ok(await api.put(f"/api/v1/teachers/{two['id']}/availability", json={"unavailable": [], "limits": {
        "max_daily_periods": 2, "max_weekly_periods": 7, "max_consecutive_periods": 2}}))
    tt = await generate(api)
    assert tt["status"] == "DRAFT", tt
    entries = (await ok(await api.get(f"/api/v1/timetables/{tt['id']}")))["entries"]
    teaching = [1, 2, 3, 5, 6, 7, 9, 10]
    for t, (daily, weekly, consec) in ((one, (1, 6, 1)), (two, (2, 7, 2))):
        mine = [e for e in entries if e["teacher_id"] == t["id"]]
        assert 0 < len(mine) <= weekly
        per_day = _entries_by(mine, lambda e: e["day"])
        assert max(len(v) for v in per_day.values()) <= daily
        for day, es in per_day.items():
            periods = sorted(e["period"] for e in es)
            run = best = 1
            for a, b in zip(periods, periods[1:]):
                run = run + 1 if (b == a + 1 and a in teaching and b in teaching) else 1
                best = max(best, run)
            assert best <= consec, (t["name"], day, periods)
    assert (await ok(await api.post(f"/api/v1/timetables/{tt['id']}/validate")))["is_valid"] is True


async def test_insufficient_teacher_capacity_blocks_generation_with_a_diagnosis(api):
    telugu = next(t for t in await ok(await api.get("/api/v1/teachers")) if t["primary_subject_name"] == "Telugu")
    g = await ok(await api.put(f"/api/v1/teachers/{telugu['id']}/availability", json={"unavailable": [], "limits": {
        "max_daily_periods": 2, "max_weekly_periods": 4}}))                    # needs 10 (5 per section x 2), can give 4
    assert [i["code"] for i in g["issues"] if i["level"] == "error"] == ["DEMAND_EXCEEDS_CAPACITY"]
    tt = await generate(api)
    assert tt["status"] == "INFEASIBLE", tt
    assert tt["diagnostics"] and "Telugu" in str(tt["diagnostics"]) or "Tel" in str(tt["diagnostics"])
    assert (await ok(await api.get(f"/api/v1/timetables/{tt['id']}")))["entries"] == []   # nothing partial is stored


async def test_double_periods_are_one_logical_block_of_adjacent_slots(api):
    tt = await generate(api)
    assert tt["status"] == "DRAFT", tt
    entries = (await ok(await api.get(f"/api/v1/timetables/{tt['id']}")))["entries"]
    blocks = _entries_by([e for e in entries if e["block_key"]], lambda e: e["block_key"])
    assert blocks, "the seeded school has a Computer Lab double per section"
    teaching = {1, 2, 3, 5, 6, 7, 9, 10}
    for key, es in blocks.items():
        assert len(es) == 2, key                                                    # exactly two lessons per block
        a, b = sorted(es, key=lambda e: e["period"])
        assert (a["day"], a["section_id"], a["teacher_id"], a["subject_id"]) == (b["day"], b["section_id"], b["teacher_id"], b["subject_id"])
        assert b["period"] == a["period"] + 1 and a["period"] in teaching and b["period"] in teaching   # no break in between
    assert len(blocks) == 2                                                          # one double per section x 2 sections
    assert (await ok(await api.post(f"/api/v1/timetables/{tt['id']}/validate")))["violation_counts"] == {}


async def test_a_school_built_entirely_through_the_api_generates_a_valid_timetable(blank):
    """Module 5: every solver input comes from the new APIs - no ORM seeding, no defaults."""
    await configure(blank)                                                           # 5 days x 6 teaching periods
    y = await ok(await blank.post("/api/v1/academic-years", json=YEAR), 201)
    cl = await ok(await blank.post("/api/v1/classes", json={"academic_year_id": y["id"], "grade": 6}), 201)
    secs = [(await ok(await blank.post("/api/v1/sections", json={"class_id": cl["id"], "label": l}), 201))["id"] for l in "AB"]
    plan = [("Telugu", "TEL", 5, 0, "REGULAR"), ("English", "ENG", 5, 0, "REGULAR"), ("Maths", "MAT", 6, 0, "REGULAR"),
            ("Science Lab", "SLAB", 4, 1, "LAB"), ("Physical Education", "PE", 2, 0, "ACTIVITY")]
    sub_ids = {}
    for name, code, *_ in plan:
        sub_ids[code] = await subject(blank, name, code, is_practical=(code == "SLAB"))
    for name, code, weekly, dbl, kind in plan:
        t = await teacher(blank, f"{name} teacher", sub_ids[code], max_daily_periods=5, max_weekly_periods=24)
        await ok(await blank.post("/api/v1/teacher-assignments/bulk", json={"teacher_id": t, "section_ids": secs}), 201)
    for sec in secs:
        await ok(await blank.put(f"/api/v1/sections/{sec}/requirements", json={"requirements": [
            {"subject_id": sub_ids[code], "weekly_periods": w, "double_blocks": d, "session_type": k} for _, code, w, d, k in plan]}))
        assert (await ok(await blank.get(f"/api/v1/sections/{sec}/requirements")))["remaining"] == 30 - 22
    tt = await generate(blank)
    assert tt["status"] == "DRAFT" and tt["last_validation"]["is_valid"] is True, tt
    entries = (await ok(await blank.get(f"/api/v1/timetables/{tt['id']}")))["entries"]
    for sec in secs:                                                                   # exactly the configured periods, per subject
        per_subject = _entries_by([e for e in entries if e["section_id"] == sec], lambda e: e["subject_id"])
        assert {code: len(per_subject[sub_ids[code]]) for _, code, *_ in plan} == {"TEL": 5, "ENG": 5, "MAT": 6, "SLAB": 4, "PE": 2}
    lab_blocks = _entries_by([e for e in entries if e["subject_id"] == sub_ids["SLAB"] and e["block_key"]], lambda e: e["block_key"])
    assert len(lab_blocks) == 2 and all(len(v) == 2 for v in lab_blocks.values())    # one lab double per section
    async with blank.sf() as s:
        p = await load_problem(s)
        assert p.days == (0, 1, 2, 3, 4) and p.teaching_periods == (1, 2, 3, 5, 6, 7)   # the days/periods the principal configured
        assert len(p.teachers) == 5 and len(p.sections) == 2 and len(p.requirements) == 10
        assert all(t.eligible_sections == frozenset(secs) for t in p.teachers)
    assert (await ok(await blank.post(f"/api/v1/timetables/{tt['id']}/approve")))["status"] == "APPROVED"


async def test_generation_refuses_an_unconfigured_school_instead_of_defaulting(blank):
    ids = await mini(blank, configured=False)
    r = await blank.post("/api/v1/timetables/generate", json={"time_limit_seconds": 5, "num_workers": 1})
    assert r.status_code in (409, 422) or r.json().get("status") in ("FAILED", "INFEASIBLE")
    if r.status_code == 200:
        assert "not configured" in (r.json().get("message") or "").lower()
    assert ids["A"]
