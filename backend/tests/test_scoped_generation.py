"""Generate the timetable of ONE class (e.g. Grade 6) - optionally only some subjects - while the rest of the school
stays exactly as approved.  Runs on SQLite and PostgreSQL."""
from collections import Counter

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app import demo_seed
from app.scheduling import models as m
from app.main import create_app
from tests.conftest import SETTINGS, token

pytestmark = pytest.mark.asyncio
GEN = {"time_limit_seconds": 10, "num_workers": 8}


async def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


@pytest_asyncio.fixture
async def demo(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with session_factory() as s:
        await demo_seed.seed_demo(s, principal_password="demo-Password-1234")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        c.sections = {s["name"]: s["id"] for s in await ok(await c.get("/api/v1/sections"))}
        c.sf = session_factory
        c.teachers = {t["name"]: t["id"] for t in await ok(await c.get("/api/v1/teachers"))}
        c.subjects = {s["code"]: s["id"] for s in await ok(await c.get("/api/v1/subjects"))}
        yield c


def grade(c, g):
    return [c.sections[f"{g}A"], c.sections[f"{g}B"]]


async def gen(c, **extra):
    return await ok(await c.post("/api/v1/timetables/generate", json={**GEN, **extra}))


async def entries(c, tt_id):
    return (await ok(await c.get(f"/api/v1/timetables/{tt_id}")))["entries"]


def assert_no_clashes(rows):
    teacher = Counter((e["teacher_id"], e["day"], e["period"]) for e in rows)
    section = Counter((e["section_id"], e["day"], e["period"]) for e in rows)
    assert max(teacher.values()) == 1, "a teacher has two classes at the same time"
    assert max(section.values()) == 1, "a class has two lessons at the same time"


def key(e):
    return (e["section_id"], e["subject_id"], e["teacher_id"], e["day"], e["period"])


async def test_generate_only_grade_6(demo):
    tt = await gen(demo, section_ids=grade(demo, 6))
    assert tt["status"] == "DRAFT", tt
    rows = await entries(demo, tt["id"])
    assert {e["section_id"] for e in rows} == set(grade(demo, 6))
    assert len(rows) == 70                                        # 2 sections x 35 weekly lessons, all subjects
    assert_no_clashes(rows)
    v = await ok(await demo.post(f"/api/v1/timetables/{tt['id']}/validate"))
    assert v["is_valid"] is True and v["violations"] == []        # the independent validator, scoped to Grade 6
    cv = await ok(await demo.get(f"/api/v1/timetables/{tt['id']}/class-view"))
    assert sorted(g["owner_name"] for g in cv["sections"]) == ["6A", "6B"]
    approved = await ok(await demo.post(f"/api/v1/timetables/{tt['id']}/approve"))
    assert approved["status"] == "APPROVED"


async def test_next_class_is_scheduled_around_the_approved_one_without_teacher_clashes(demo):
    g6 = await gen(demo, section_ids=grade(demo, 6))
    await ok(await demo.post(f"/api/v1/timetables/{g6['id']}/approve"))
    kept = {key(e) for e in await entries(demo, g6["id"])}

    g7 = await gen(demo, section_ids=grade(demo, 7))
    assert g7["status"] == "DRAFT", g7
    rows = await entries(demo, g7["id"])
    assert {e["section_id"] for e in rows} == set(grade(demo, 6) + grade(demo, 7))
    assert {key(e) for e in rows if e["section_id"] in grade(demo, 6)} == kept     # Grade 6 untouched
    assert_no_clashes(rows)                      # Maths/English teachers shared by grades 6 and 7 are never double-booked
    assert (await ok(await demo.post(f"/api/v1/timetables/{g7['id']}/validate")))["is_valid"] is True
    # the approved Grade 6 timetable is still the published one
    assert (await ok(await demo.get(f"/api/v1/timetables/{g6['id']}")))["status"] == "APPROVED"
    await ok(await demo.post(f"/api/v1/timetables/{g7['id']}/approve"))
    assert (await ok(await demo.get(f"/api/v1/timetables/{g6['id']}")))["status"] == "SUPERSEDED"


async def test_only_selected_subjects_are_regenerated(demo):
    g6 = await gen(demo, section_ids=grade(demo, 6))
    await ok(await demo.post(f"/api/v1/timetables/{g6['id']}/approve"))
    before = await entries(demo, g6["id"])
    pick = [demo.subjects["MATH"], demo.subjects["SCI"]]
    again = await gen(demo, section_ids=grade(demo, 6), subject_ids=pick, random_seed=7)
    assert again["status"] == "DRAFT", again
    rows = await entries(demo, again["id"])
    assert len(rows) == len(before) == 70
    assert_no_clashes(rows)
    other = lambda rs: {key(e) for e in rs if e["subject_id"] not in pick}
    assert other(rows) == other(before)                          # subjects that were not selected are unchanged
    per = Counter((e["section_id"], e["subject_id"]) for e in rows)
    assert per[(demo.sections["6A"], demo.subjects["MATH"])] == 6 and per[(demo.sections["6B"], demo.subjects["SCI"])] == 5


async def test_a_subject_subset_on_a_fresh_school_is_valid_and_approvable(demo):
    pick = [demo.subjects["MATH"], demo.subjects["ENG"]]
    tt = await gen(demo, section_ids=grade(demo, 6), subject_ids=pick)
    assert tt["status"] == "DRAFT", tt
    rows = await entries(demo, tt["id"])
    assert len(rows) == 2 * (6 + 6) and {e["subject_id"] for e in rows} == set(pick)
    assert (await ok(await demo.post(f"/api/v1/timetables/{tt['id']}/approve")))["status"] == "APPROVED"


async def test_bad_scope_is_reported_and_stores_nothing(demo):
    bad = await gen(demo, section_ids=[999999])
    assert bad["status"] == "FAILED" and "Unknown" in bad["message"]
    assert (await entries(demo, bad["id"])) == []
    none = await gen(demo, section_ids=[])
    assert none["status"] == "FAILED"
    r = await demo.post("/api/v1/timetables/generate", json={**GEN, "subject_ids": [1]})
    assert r.status_code == 422


async def test_whole_school_generation_is_unchanged_without_a_scope(demo):
    tt = await gen(demo)
    assert tt["status"] == "DRAFT"
    assert len(await entries(demo, tt["id"])) == 350


async def test_preflight_can_be_scoped_to_one_class(demo):
    p = await ok(await demo.get("/api/v1/generation/preflight", params={"section_ids": grade(demo, 6)}))
    assert p["can_generate"] is True
    assert {s["section_name"] for s in p["sections"]} == {"6A", "6B"} and p["total_required_lessons"] == 70
    bad = await ok(await demo.get("/api/v1/generation/preflight", params={"section_ids": [999999]}))
    assert bad["can_generate"] is False and any(i["code"] == "BAD_SCOPE" for i in bad["issues"])


async def _also_assign(c, teacher, sections):
    async with c.sf() as s:
        s.add_all(m.TeacherSectionEligibility(teacher_id=c.teachers[teacher], section_id=sid, active=True) for sid in sections)
        await s.commit()


def _all_but(c, *names):
    return [i for n, i in c.teachers.items() if n not in names]


async def test_the_chosen_teacher_of_a_subject_is_the_one_who_teaches_it(demo):
    """Anitha and Venkat can both teach Grade 6 Maths; choosing Venkat (not Anitha) makes Venkat teach all of it."""
    await _also_assign(demo, "Venkat", grade(demo, 6))
    math = demo.subjects["MATH"]
    tt = await gen(demo, section_ids=grade(demo, 6), teacher_ids=_all_but(demo, "Anitha"))
    assert tt["status"] == "DRAFT", tt
    rows = await entries(demo, tt["id"])
    maths = [e for e in rows if e["subject_id"] == math]
    assert len(maths) == 12 and {e["teacher_id"] for e in maths} == {demo.teachers["Venkat"]}
    assert_no_clashes(rows)
    assert (await ok(await demo.post(f"/api/v1/timetables/{tt['id']}/validate")))["is_valid"] is True
    # and the other way round
    tt2 = await gen(demo, section_ids=grade(demo, 6), teacher_ids=_all_but(demo, "Venkat"))
    assert {e["teacher_id"] for e in await entries(demo, tt2["id"]) if e["subject_id"] == math} == {demo.teachers["Anitha"]}


async def test_choosing_several_teachers_lets_them_share_but_never_clash(demo):
    await _also_assign(demo, "Venkat", grade(demo, 6))
    tt = await gen(demo, section_ids=grade(demo, 6))        # nobody excluded: any assigned teacher may be used
    assert tt["status"] == "DRAFT"
    assert_no_clashes(await entries(demo, tt["id"]))


async def test_a_subject_with_no_selected_teacher_is_refused_with_a_clear_reason(demo):
    bad = await gen(demo, section_ids=grade(demo, 6), teacher_ids=_all_but(demo, "Suresh"))      # Suresh is the only English teacher of 6A
    assert bad["status"] == "FAILED" and "No selected teacher can teach English" in bad["message"]
    assert await entries(demo, bad["id"]) == []
    pre = await ok(await demo.get("/api/v1/generation/preflight", params={"section_ids": grade(demo, 6), "teacher_ids": _all_but(demo, "Suresh")}))
    assert pre["can_generate"] is False and any(i["code"] == "BAD_SCOPE" for i in pre["issues"])
    r = await demo.post("/api/v1/timetables/generate", json={**GEN, "teacher_ids": [1]})
    assert r.status_code == 422


async def test_classes_sharing_teachers_never_clash_even_without_approving_in_between(demo):
    """Grade 6 and Grade 7 share Maths/English teachers.  Generate Grade 6 (draft only), then Grade 7: the new draft
    keeps Grade 6 and schedules Grade 7 around it, so no teacher is ever in two classes at the same time."""
    g6 = await gen(demo, section_ids=grade(demo, 6))
    assert g6["status"] == "DRAFT"                                   # NOT approved
    g6_rows = await entries(demo, g6["id"])
    g7 = await gen(demo, section_ids=grade(demo, 7))
    assert g7["status"] == "DRAFT", g7
    rows = await entries(demo, g7["id"])
    assert {key(e) for e in rows if e["section_id"] in grade(demo, 6)} == {key(e) for e in g6_rows}
    assert {e["section_id"] for e in rows} == set(grade(demo, 6) + grade(demo, 7))
    shared = ({e["teacher_id"] for e in rows if e["section_id"] in grade(demo, 6)}
              & {e["teacher_id"] for e in rows if e["section_id"] in grade(demo, 7)})
    assert len(shared) >= 2                                          # the case is real: teachers teach both grades
    assert_no_clashes(rows)
    for t in shared:                                                 # explicit per-teacher check
        slots = [(e["day"], e["period"]) for e in rows if e["teacher_id"] == t]
        assert len(slots) == len(set(slots))
    assert (await ok(await demo.post(f"/api/v1/timetables/{g7['id']}/validate")))["is_valid"] is True
    pre = await ok(await demo.get("/api/v1/generation/preflight", params={"section_ids": grade(demo, 8)}))
    assert pre["baseline"]["id"] == g7["id"] and pre["baseline"]["status"] == "DRAFT"
