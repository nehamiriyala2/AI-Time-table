"""Subjects, academic years, classes and sections: API behaviour, persistence and engine integration.

Every test runs on SQLite and on real PostgreSQL (the `backend` fixture parameter)."""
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


@pytest_asyncio.fixture
async def blank(session_factory):
    """Authenticated client on an EMPTY school (no subjects, years, classes)."""
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        c.sf = session_factory
        yield c


async def mk_year(c, **kw):
    r = await c.post("/api/v1/academic-years", json={**YEAR, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def mk_class(c, year_id, grade):
    r = await c.post("/api/v1/classes", json={"academic_year_id": year_id, "grade": grade})
    assert r.status_code == 201, r.text
    return r.json()


async def mk_section(c, class_id, label):
    r = await c.post("/api/v1/sections", json={"class_id": class_id, "label": label})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------------------- authorization
ENDPOINTS = [("get", "/api/v1/subjects"), ("post", "/api/v1/subjects"), ("get", "/api/v1/subjects/1"),
             ("patch", "/api/v1/subjects/1"), ("delete", "/api/v1/subjects/1"),
             ("get", "/api/v1/academic-years"), ("post", "/api/v1/academic-years"),
             ("patch", "/api/v1/academic-years/1"), ("delete", "/api/v1/academic-years/1"),
             ("get", "/api/v1/classes"), ("post", "/api/v1/classes"), ("get", "/api/v1/classes/1"),
             ("patch", "/api/v1/classes/1"), ("delete", "/api/v1/classes/1"),
             ("get", "/api/v1/sections"), ("post", "/api/v1/sections"), ("get", "/api/v1/sections/1"),
             ("patch", "/api/v1/sections/1"), ("delete", "/api/v1/sections/1")]


async def test_every_endpoint_rejects_anonymous_and_non_principal_callers(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for method, url in ENDPOINTS:
            assert (await getattr(c, method)(url)).status_code == 401, (method, url)
            r = await getattr(c, method)(url, headers={"Authorization": f"Bearer {token(role='teacher')}"})
            assert r.status_code == 403, (method, url, r.status_code)
            r = await getattr(c, method)(url, headers={"Authorization": "Bearer not.a.jwt"})
            assert r.status_code == 401, (method, url)


# ------------------------------------------------------------------------------- subjects
async def test_create_subject_normalises_and_persists(blank):
    r = await blank.post("/api/v1/subjects", json={"name": "  Applied   Physics ", "code": " phy-1 ", "description": " Lab work ",
                                                   "difficulty": 3, "is_practical": True})
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["name"], s["code"], s["description"]) == ("Applied Physics", "PHY-1", "Lab work")
    assert s["is_practical"] is True and s["active"] is True and s["in_use"] is False
    # a brand-new session reads it back from the database
    async with blank.sf() as session:
        row = (await session.execute(select(m.Subject).where(m.Subject.id == s["id"]))).scalar_one()
        assert (row.name, row.code, row.is_practical, row.difficulty) == ("Applied Physics", "PHY-1", True, 3)
    assert (await blank.get(f"/api/v1/subjects/{s['id']}")).json()["code"] == "PHY-1"


async def test_duplicate_subject_code_and_name_are_rejected_case_insensitively(blank):
    assert (await blank.post("/api/v1/subjects", json={"name": "Maths", "code": "MATH"})).status_code == 201
    r = await blank.post("/api/v1/subjects", json={"name": "Other", "code": "math"})
    assert r.status_code == 409 and "code" in r.json()["detail"]
    r = await blank.post("/api/v1/subjects", json={"name": "MATHS", "code": "MTH2"})
    assert r.status_code == 409 and "name" in r.json()["detail"]
    assert len((await blank.get("/api/v1/subjects")).json()) == 1


@pytest.mark.parametrize("payload", [
    {"name": "", "code": "A"}, {"name": "   ", "code": "A"}, {"name": "X", "code": ""}, {"name": "X", "code": "bad code!"},
    {"name": "X", "code": "-A"}, {"name": "X", "code": "A" * 21}, {"name": "X", "code": "A", "difficulty": 5},
    {"name": "X", "code": "A", "difficulty": 0}, {"name": "X" * 81, "code": "A"}, {"name": "X", "code": "A", "description": "d" * 501},
    {"name": "X", "code": "A", "surprise": 1}, {"code": "A"}, {"name": "X"},
])
async def test_subject_validation(blank, payload):
    assert (await blank.post("/api/v1/subjects", json=payload)).status_code == 422


async def test_update_subject(blank):
    a = (await blank.post("/api/v1/subjects", json={"name": "Art", "code": "ART"})).json()
    b = (await blank.post("/api/v1/subjects", json={"name": "Music", "code": "MUS"})).json()
    r = await blank.patch(f"/api/v1/subjects/{a['id']}", json={"name": "Fine Art", "difficulty": 2, "active": False, "code": "art"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["difficulty"], r.json()["active"], r.json()["code"]) == ("Fine Art", 2, False, "ART")
    assert (await blank.patch(f"/api/v1/subjects/{a['id']}", json={"code": "MUS"})).status_code == 409      # someone else's code
    assert (await blank.patch(f"/api/v1/subjects/{b['id']}", json={"name": "fine art"})).status_code == 409
    assert (await blank.patch(f"/api/v1/subjects/{a['id']}", json={"name": None})).status_code == 422
    assert (await blank.patch(f"/api/v1/subjects/{a['id']}", json={"id": 9})).status_code == 422
    assert (await blank.patch("/api/v1/subjects/999999", json={"active": True})).status_code == 404
    async with blank.sf() as session:
        assert (await session.get(m.Subject, a["id"])).active is False


async def test_list_subjects_search_and_filters(blank):
    for n, c, lab, act in [("Chemistry", "CHEM", True, True), ("Chess", "CHESS", False, False), ("History", "HIST", False, True)]:
        sid = (await blank.post("/api/v1/subjects", json={"name": n, "code": c, "is_practical": lab})).json()["id"]
        await blank.patch(f"/api/v1/subjects/{sid}", json={"active": act})
    names = lambda r: [x["name"] for x in r.json()]
    assert names(await blank.get("/api/v1/subjects", params={"q": "che"})) == ["Chemistry", "Chess"]
    assert names(await blank.get("/api/v1/subjects", params={"q": "hist"})) == ["History"]            # by code
    assert names(await blank.get("/api/v1/subjects", params={"active": "false"})) == ["Chess"]
    assert names(await blank.get("/api/v1/subjects", params={"is_practical": "true"})) == ["Chemistry"]
    assert names(await blank.get("/api/v1/subjects", params={"q": "%"})) == []                          # wildcard is literal


async def test_delete_unreferenced_subject_then_404(blank):
    sid = (await blank.post("/api/v1/subjects", json={"name": "Temp", "code": "TMP"})).json()["id"]
    assert (await blank.delete(f"/api/v1/subjects/{sid}")).status_code == 204
    assert (await blank.get(f"/api/v1/subjects/{sid}")).status_code == 404
    assert (await blank.delete(f"/api/v1/subjects/{sid}")).status_code == 404


async def test_delete_referenced_subject_is_refused_and_deactivation_is_the_alternative(api):
    subjects = (await api.get("/api/v1/subjects")).json()
    used = next(s for s in subjects if s["usage"]["requirements"] > 0)
    assert used["in_use"] is True
    r = await api.delete(f"/api/v1/subjects/{used['id']}")
    assert r.status_code == 409 and "deactivate" in r.json()["detail"].lower()
    assert (await api.get(f"/api/v1/subjects/{used['id']}")).status_code == 200   # still there
    r = await api.patch(f"/api/v1/subjects/{used['id']}", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    # an inactive subject cannot be given to a (new) teacher
    r = await api.post("/api/v1/teachers", json={"name": "Nope", "primary_subject_id": used["id"]})
    assert r.status_code == 422 and "inactive" in r.json()["detail"]


async def test_subject_referenced_by_a_stored_timetable_cannot_be_deleted(api):
    r = await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})
    assert r.json()["status"] == "DRAFT", r.text
    s = next(x for x in (await api.get("/api/v1/subjects")).json() if x["usage"]["timetable_entries"] > 0)
    r = await api.delete(f"/api/v1/subjects/{s['id']}")
    assert r.status_code == 409 and "timetable lesson" in r.json()["detail"]


async def test_deactivated_subject_is_no_longer_scheduled_but_data_is_kept(api):
    async with api.app.state.session_factory() as session:
        before = await load_problem(session)
    sid = before.requirements[0].subject_id
    n_before = sum(1 for r in before.requirements if r.subject_id == sid)
    assert (await api.patch(f"/api/v1/subjects/{sid}", json={"active": False})).status_code == 200
    async with api.app.state.session_factory() as session:
        after = await load_problem(session)
        kept = (await session.execute(select(m.SectionSubjectRequirement).where(
            m.SectionSubjectRequirement.subject_id == sid))).scalars().all()
    assert all(r.subject_id != sid for r in after.requirements)
    assert len(kept) == n_before > 0   # requirements stay in the database; reactivating brings them back


# ------------------------------------------------------------------------------- academic years
async def test_first_year_becomes_current_and_only_one_year_is_ever_current(blank):
    y1 = await mk_year(blank)
    assert y1["is_current"] is True
    y2 = await mk_year(blank, name="2027-28", start_date="2027-06-01", end_date="2028-03-31")
    assert y2["is_current"] is False
    r = await blank.patch(f"/api/v1/academic-years/{y2['id']}", json={"is_current": True})
    assert r.status_code == 200 and r.json()["is_current"] is True
    years = {y["id"]: y["is_current"] for y in (await blank.get("/api/v1/academic-years")).json()}
    assert years == {y1["id"]: False, y2["id"]: True}
    assert (await blank.patch(f"/api/v1/academic-years/{y2['id']}", json={"is_current": False})).status_code == 422


async def test_academic_year_validation_and_delete_rules(blank):
    y = await mk_year(blank)
    assert (await blank.post("/api/v1/academic-years", json={**YEAR, "name": "2026-27"})).status_code == 409
    assert (await blank.post("/api/v1/academic-years", json={**YEAR, "name": "x", "end_date": "2026-06-01"})).status_code == 422
    assert (await blank.post("/api/v1/academic-years", json={**YEAR, "name": "y", "start_date": "nonsense"})).status_code == 422
    cls = await mk_class(blank, y["id"], 6)
    assert (await blank.delete(f"/api/v1/academic-years/{y['id']}")).status_code == 409
    assert (await blank.delete(f"/api/v1/classes/{cls['id']}")).status_code == 204
    assert (await blank.delete(f"/api/v1/academic-years/{y['id']}")).status_code == 204


# ------------------------------------------------------------------------------- classes
async def test_create_class_and_grade_overview(blank):
    y = await mk_year(blank)
    c = await mk_class(blank, y["id"], 6)
    assert c["name"] == "Grade 6" and c["academic_year_name"] == "2026-27" and c["section_count"] == 0 and c["active"] is True
    await mk_section(blank, c["id"], "A")
    await mk_section(blank, c["id"], "B")
    got = (await blank.get(f"/api/v1/classes/{c['id']}")).json()
    assert (got["section_count"], got["active_section_count"]) == (2, 2)
    s = (await blank.get("/api/v1/sections", params={"class_id": c["id"]})).json()[0]
    await blank.patch(f"/api/v1/sections/{s['id']}", json={"active": False})
    got = (await blank.get(f"/api/v1/classes/{c['id']}")).json()
    assert (got["section_count"], got["active_section_count"]) == (2, 1)
    async with blank.sf() as session:
        assert (await session.get(m.GradeClass, c["id"])).grade == 6


@pytest.mark.parametrize("grade", [-1, 0, 1, 5, 11, 12, 99])
async def test_invalid_grade_is_rejected(blank, grade):
    y = await mk_year(blank)
    assert (await blank.post("/api/v1/classes", json={"academic_year_id": y["id"], "grade": grade})).status_code == 422


@pytest.mark.parametrize("grade", [6, 7, 8, 9, 10])
async def test_every_supported_grade_is_accepted(blank, grade):
    y = await mk_year(blank)
    assert (await blank.post("/api/v1/classes", json={"academic_year_id": y["id"], "grade": grade})).status_code == 201


async def test_duplicate_class_is_rejected_per_academic_year_but_allowed_across_years(blank):
    y1 = await mk_year(blank)
    y2 = await mk_year(blank, name="2027-28", start_date="2027-06-01", end_date="2028-03-31")
    await mk_class(blank, y1["id"], 7)
    r = await blank.post("/api/v1/classes", json={"academic_year_id": y1["id"], "grade": 7})
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    await mk_class(blank, y2["id"], 7)   # same grade, different year: fine
    assert len((await blank.get("/api/v1/classes", params={"grade": 7})).json()) == 2
    assert len((await blank.get("/api/v1/classes", params={"academic_year_id": y2["id"]})).json()) == 1


async def test_class_with_unknown_year_and_bad_input(blank):
    assert (await blank.post("/api/v1/classes", json={"academic_year_id": 999, "grade": 6})).status_code == 422
    assert (await blank.post("/api/v1/classes", json={"grade": 6})).status_code == 422
    assert (await blank.post("/api/v1/classes", json={"academic_year_id": 1, "grade": "six"})).status_code == 422
    assert (await blank.get("/api/v1/classes/999")).status_code == 404


async def test_class_update_and_unsafe_delete(blank):
    y = await mk_year(blank)
    c6, c7 = await mk_class(blank, y["id"], 6), await mk_class(blank, y["id"], 7)
    assert (await blank.patch(f"/api/v1/classes/{c6['id']}", json={"grade": 7})).status_code == 409       # taken
    assert (await blank.patch(f"/api/v1/classes/{c6['id']}", json={"grade": 12})).status_code == 422      # out of range
    r = await blank.patch(f"/api/v1/classes/{c6['id']}", json={"grade": 8})
    assert r.status_code == 200 and r.json()["grade"] == 8
    await mk_section(blank, c7["id"], "A")
    assert (await blank.patch(f"/api/v1/classes/{c7['id']}", json={"grade": 9})).status_code == 409       # has sections
    r = await blank.delete(f"/api/v1/classes/{c7['id']}")
    assert r.status_code == 409 and "section" in r.json()["detail"]
    assert (await blank.patch(f"/api/v1/classes/{c7['id']}", json={"active": False})).json()["active"] is False
    assert (await blank.delete(f"/api/v1/classes/{c6['id']}")).status_code == 204


# ------------------------------------------------------------------------------- sections
async def test_create_section_derives_grade_and_year_from_its_class(blank):
    y = await mk_year(blank)
    c = await mk_class(blank, y["id"], 6)
    s = await mk_section(blank, c["id"], " a ")
    assert (s["label"], s["name"], s["grade"], s["class_id"], s["academic_year_id"], s["active"]) == ("A", "6A", 6, c["id"], y["id"], True)
    async with blank.sf() as session:
        row = (await session.execute(select(m.SchoolClass).where(m.SchoolClass.id == s["id"]))).scalar_one()
        assert (row.grade, row.section, row.class_id, row.academic_year_id) == (6, "A", c["id"], y["id"])
    assert (await blank.get(f"/api/v1/sections/{s['id']}")).json()["name"] == "6A"


async def test_duplicate_section_within_a_class_is_rejected_case_insensitively(blank):
    y = await mk_year(blank)
    c = await mk_class(blank, y["id"], 6)
    await mk_section(blank, c["id"], "A")
    for label in ("A", "a"):
        r = await blank.post("/api/v1/sections", json={"class_id": c["id"], "label": label})
        assert r.status_code == 409 and "6A" in r.json()["detail"]
    other = await mk_class(blank, y["id"], 7)
    assert (await blank.post("/api/v1/sections", json={"class_id": other["id"], "label": "A"})).status_code == 201  # 7A is fine
    assert len((await blank.get("/api/v1/sections")).json()) == 2


async def test_section_with_invalid_class_or_label_is_rejected(blank):
    assert (await blank.post("/api/v1/sections", json={"class_id": 999, "label": "A"})).status_code == 422
    y = await mk_year(blank)
    c = await mk_class(blank, y["id"], 6)
    for bad in ({"label": ""}, {"label": "   "}, {"label": "A B"}, {"label": "ABCDEFGHI"}, {"label": "A-1"}, {}):
        assert (await blank.post("/api/v1/sections", json={"class_id": c["id"], **bad})).status_code == 422, bad
    assert (await blank.post("/api/v1/sections", json={"class_id": c["id"], "label": "A", "grade": 7})).status_code == 422


async def test_section_update_cannot_move_between_classes(blank):
    y = await mk_year(blank)
    c6, c7 = await mk_class(blank, y["id"], 6), await mk_class(blank, y["id"], 7)
    a, b = await mk_section(blank, c6["id"], "A"), await mk_section(blank, c6["id"], "B")
    assert (await blank.patch(f"/api/v1/sections/{a['id']}", json={"class_id": c7["id"]})).status_code == 422
    assert (await blank.patch(f"/api/v1/sections/{a['id']}", json={"label": "b"})).status_code == 409
    r = await blank.patch(f"/api/v1/sections/{a['id']}", json={"label": "c", "active": False})
    assert r.status_code == 200 and (r.json()["name"], r.json()["active"]) == ("6C", False)
    assert (await blank.patch(f"/api/v1/sections/{a['id']}", json={"label": "C"})).status_code == 200   # unchanged: no self-conflict
    assert (await blank.patch(f"/api/v1/sections/{a['id']}", json={"active": None})).status_code == 422
    assert (await blank.patch("/api/v1/sections/999", json={"active": True})).status_code == 404
    assert b["id"] != a["id"]


async def test_section_filters_and_search(blank):
    y = await mk_year(blank)
    ids = {}
    for g in (6, 7, 10):
        ids[g] = (await mk_class(blank, y["id"], g))["id"]
    for g, labels in ((6, "AB"), (7, "A"), (10, "A")):
        for lab in labels:
            await mk_section(blank, ids[g], lab)
    names = lambda r: [x["name"] for x in r.json()]
    assert names(await blank.get("/api/v1/sections")) == ["6A", "6B", "7A", "10A"]
    assert names(await blank.get("/api/v1/sections", params={"grade": 6})) == ["6A", "6B"]
    assert names(await blank.get("/api/v1/sections", params={"class_id": ids[7]})) == ["7A"]
    assert names(await blank.get("/api/v1/sections", params={"q": "10"})) == ["10A"]
    assert names(await blank.get("/api/v1/sections", params={"q": "b"})) == ["6B"]
    assert names(await blank.get("/api/v1/sections", params={"academic_year_id": y["id"], "active": "true"})) == ["6A", "6B", "7A", "10A"]
    assert names(await blank.get("/api/v1/sections", params={"active": "false"})) == []


async def test_unused_section_can_be_deleted(blank):
    y = await mk_year(blank)
    s = await mk_section(blank, (await mk_class(blank, y["id"], 6))["id"], "A")
    assert (await blank.delete(f"/api/v1/sections/{s['id']}")).status_code == 204
    assert (await blank.get(f"/api/v1/sections/{s['id']}")).status_code == 404


async def test_used_section_is_protected_and_history_survives_deactivation(api):
    sections = (await api.get("/api/v1/sections")).json()
    assert sections and all(s["in_use"] for s in sections)   # seeded sections all have weekly requirements
    target = sections[0]
    r = await api.delete(f"/api/v1/sections/{target['id']}")
    assert r.status_code == 409 and "deactivate" in r.json()["detail"].lower()

    tt = (await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})).json()
    assert tt["status"] == "DRAFT", tt
    entries_before = (await api.get(f"/api/v1/timetables/{tt['id']}")).json()["entries"]
    assert any(e["section_id"] == target["id"] for e in entries_before)

    r = await api.patch(f"/api/v1/sections/{target['id']}", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False
    # the stored timetable is untouched ...
    entries_after = (await api.get(f"/api/v1/timetables/{tt['id']}")).json()["entries"]
    assert entries_after == entries_before
    # ... and the next generation simply leaves the deactivated section out
    nxt = (await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": 20, "num_workers": 1})).json()
    assert nxt["status"] == "DRAFT", nxt
    new_entries = (await api.get(f"/api/v1/timetables/{nxt['id']}")).json()["entries"]
    assert new_entries and all(e["section_id"] != target["id"] for e in new_entries)


# ------------------------------------------------------------------------------- engine integration
async def test_only_current_year_active_sections_in_active_classes_reach_the_solver(api):
    sf = api.app.state.session_factory
    async with sf() as session:
        base = await load_problem(session)
    n = len(base.sections)
    assert n > 0

    # a different academic year becoming current removes every section from the solver; nothing is deleted
    y2 = await mk_year(api, name="2027-28", start_date="2027-06-01", end_date="2028-03-31")
    await api.patch(f"/api/v1/academic-years/{y2['id']}", json={"is_current": True})
    async with sf() as session:
        assert len((await load_problem(session)).sections) == 0
        assert len((await session.execute(select(m.SchoolClass))).scalars().all()) == n
    # new year's own sections are scheduled once created
    c = await mk_class(api, y2["id"], 6)
    await mk_section(api, c["id"], "Z")
    async with sf() as session:
        assert [s.name for s in (await load_problem(session)).sections] == ["6Z"]

    # switching back restores the original school; deactivating a class hides its sections
    first = next(y for y in (await api.get("/api/v1/academic-years")).json() if y["id"] != y2["id"])
    await api.patch(f"/api/v1/academic-years/{first['id']}", json={"is_current": True})
    async with sf() as session:
        assert len((await load_problem(session)).sections) == n
    cls = (await api.get("/api/v1/classes", params={"academic_year_id": first["id"]})).json()[0]
    await api.patch(f"/api/v1/classes/{cls['id']}", json={"active": False})
    async with sf() as session:
        assert len((await load_problem(session)).sections) < n


async def test_dashboard_counts_only_schedulable_sections(api):
    n = (await api.get("/api/v1/dashboard/summary")).json()["sections_active"]
    assert n == len((await api.get("/api/v1/sections")).json())
    y2 = await mk_year(api, name="2027-28", start_date="2027-06-01", end_date="2028-03-31")
    await api.patch(f"/api/v1/academic-years/{y2['id']}", json={"is_current": True})
    assert (await api.get("/api/v1/dashboard/summary")).json()["sections_active"] == 0
