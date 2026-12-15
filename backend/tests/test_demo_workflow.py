"""ABC High School demo: idempotent seed, preflight, real OR-Tools generation, independent validation, approval,
versioning, validated move/swap and PDF export.  Runs on SQLite and PostgreSQL (the `backend` fixture parameter)."""
import asyncio
from collections import Counter, defaultdict

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app import demo_seed
from app.accounts.models import User
from app.main import create_app
from app.scheduling import models as m
from tests.conftest import SETTINGS, token

pytestmark = pytest.mark.asyncio
GEN = {"time_limit_seconds": 10, "num_workers": 8}
TEACHING = [1, 2, 3, 5, 6, 8, 9]


async def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


async def counts(sf):
    async with sf() as s:
        out = {}
        for model in (m.Teacher, m.Subject, m.SchoolClass, m.GradeClass, m.AcademicYear, m.TeacherSectionEligibility,
                      m.TeacherUnavailability, m.SectionSubjectRequirement, m.PeriodSlot, m.SchoolSettings):
            out[model.__tablename__] = (await s.execute(select(func.count()).select_from(model))).scalar_one()
        return out


@pytest_asyncio.fixture
async def client(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        c.sf = session_factory
        yield c


@pytest_asyncio.fixture
async def demo(client):
    async with client.sf() as s:
        client.report = await demo_seed.seed_demo(s, principal_password="demo-Password-1234")
    return client


# --------------------------------------------------------------------------------------------------- the seed
async def test_seed_creates_the_documented_school(demo):
    c = await counts(demo.sf)
    assert c["teachers"] == 16 and c["subjects"] == 8 and c["school_classes"] == 10 and c["grade_classes"] == 5
    assert c["teacher_section_eligibility"] == 10 * 6 + 20          # six subjects with one teacher per section + CS and PE (10 each)
    assert c["section_subject_requirements"] == 80 and c["period_slots"] == 9 and c["academic_years"] == 1
    secs = await ok(await demo.get("/api/v1/sections"))
    assert sorted(s["name"] for s in secs) == sorted(f"{g}{l}" for g in range(6, 11) for l in "AB")
    names = {t["name"] for t in await ok(await demo.get("/api/v1/teachers"))}
    assert {"Anitha", "Suresh", "Lakshmi", "Ramesh", "Priya", "Kiran", "Swathi", "Mahesh"} <= names      # the eight originals
    assert {"Venkat", "Meena", "Divya", "Ravi", "Harsha", "Sowmya", "Naveen", "Pooja"} <= names           # documented extras
    anitha = next(t for t in await ok(await demo.get("/api/v1/teachers")) if t["name"] == "Anitha")
    assert anitha["primary_subject_name"] == "Mathematics"


async def test_seed_is_idempotent(demo):
    before = await counts(demo.sf)
    async with demo.sf() as s:
        again = await demo_seed.seed_demo(s, principal_password="demo-Password-1234")
    assert again.total_created == 0 and again.principal_password is None
    assert await counts(demo.sf) == before
    async with demo.sf() as s:
        users = (await s.execute(select(func.count()).select_from(User))).scalar_one()
    assert users == 2                                  # fixture principal + the demo principal, never a third


async def test_seed_never_overwrites_principal_edits(demo):
    t = next(t for t in await ok(await demo.get("/api/v1/teachers")) if t["name"] == "Anitha")
    await ok(await demo.patch(f"/api/v1/teachers/{t['id']}", json={"max_weekly_periods": 26}))
    async with demo.sf() as s:
        await demo_seed.seed_demo(s)
    assert (await ok(await demo.get(f"/api/v1/teachers/{t['id']}")))["max_weekly_periods"] == 26


async def test_seed_feasibility_arithmetic_is_honest():
    r = demo_seed.feasibility_report()
    assert r["total_lessons"] == 350 <= r["weekly_capacity_per_section"] * r["sections"] == 420
    assert r["max_teacher_load"] <= r["teacher_weekly_limit"]
    assert all(r["demand_by_subject"][c] > 0 for c, *_ in demo_seed.SUBJECTS)


async def test_seed_refuses_production(monkeypatch, capsys):
    from app import cli
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/none")
    assert await asyncio.to_thread(cli.main, ["seed-demo"]) == 1
    assert "refuses to run" in capsys.readouterr().err


# --------------------------------------------------------------------------------------------------- preflight
async def test_preflight_of_the_seeded_school_allows_generation(demo):
    p = await ok(await demo.get("/api/v1/generation/preflight"))
    assert p["can_generate"] is True and p["academic_year"] == "2026-27"
    assert p["total_required_lessons"] == 350 and p["total_available_slots"] == 420 and p["teaching_periods_per_day"] == 7
    assert len(p["sections"]) == 10 and len(p["teachers"]) == 16 and p["working_day_names"][0] == "Monday"
    assert not [i for i in p["issues"] if i["level"] == "error"]
    assert max(t["assigned_demand"] for t in p["teachers"]) == 25 and not any(t["over_capacity"] for t in p["teachers"])
    assert [x["kind"] for x in p["periods"]].count("BREAK") == 1


async def test_preflight_blocks_an_unconfigured_school(client):
    p = await ok(await client.get("/api/v1/generation/preflight"))
    assert p["can_generate"] is False and p["configured"] is False and p["issues"][0]["level"] == "error"


async def test_preflight_names_a_missing_assignment_and_blocks(demo):
    a = next(x for x in await ok(await demo.get("/api/v1/teacher-assignments", params={"q": "Swathi"})) if x["section_name"] == "10B")
    assert (await demo.delete(f"/api/v1/teacher-assignments/{a['id']}")).status_code == 204
    p = await ok(await demo.get("/api/v1/generation/preflight"))
    assert p["can_generate"] is False
    assert any(i["code"] == "NO_ELIGIBLE_TEACHER" and "10B" in i["message"] and "Computer Science" in i["message"] for i in p["issues"])


async def test_preflight_blocks_a_teacher_without_enough_capacity(demo):
    t = next(t for t in await ok(await demo.get("/api/v1/teachers")) if t["name"] == "Mahesh")
    await ok(await demo.put(f"/api/v1/teachers/{t['id']}/availability", json={"unavailable": [], "limits": {"max_daily_periods": 2, "max_weekly_periods": 10, "max_consecutive_periods": 2}}))
    p = await ok(await demo.get("/api/v1/generation/preflight"))
    assert p["can_generate"] is False
    assert any(i["code"] == "TEACHER_OVER_CAPACITY" and "Mahesh" in i["message"] for i in p["issues"])
    r = await demo.post("/api/v1/timetables/generate", json={"time_limit_seconds": 10, "num_workers": 1})
    body = await ok(r)
    assert body["status"] == "INFEASIBLE" and body["solver_status"] == "NOT_RUN"           # never claims a schedule
    assert (await ok(await demo.get(f"/api/v1/timetables/{body['id']}")))["entries"] == []


# --------------------------------------------------------------------------------------------------- real generation
@pytest_asyncio.fixture
async def generated(demo):
    tt = await ok(await demo.post("/api/v1/timetables/generate", json=GEN))
    assert tt["status"] == "DRAFT", tt
    full = await ok(await demo.get(f"/api/v1/timetables/{tt['id']}"))
    demo.tt, demo.entries = full, full["entries"]
    return demo


async def test_generation_is_a_real_valid_solver_result(generated):
    tt = generated.tt
    assert tt["solver_status"] in ("OPTIMAL", "FEASIBLE")
    assert tt["is_proven_optimal"] == (tt["solver_status"] == "OPTIMAL")                    # never claimed unless proven
    assert len(generated.entries) == 350
    v = await ok(await generated.post(f"/api/v1/timetables/{tt['id']}/validate"))
    assert v["is_valid"] is True and v["violation_counts"] == {} and v["entries_checked"] == 350


async def test_generated_timetable_obeys_every_hard_constraint_independently_of_the_validator(generated):
    E = generated.entries
    assert len({(e["teacher_id"], e["day"], e["period"]) for e in E}) == 350                  # no teacher double-booked
    assert len({(e["section_id"], e["day"], e["period"]) for e in E}) == 350                  # no section double-booked
    assert {e["period"] for e in E} <= set(TEACHING)                                          # never in break (4) or lunch (7)
    assert {e["day"] for e in E} <= set(range(6))
    teachers = {t["id"]: t for t in await ok(await generated.get("/api/v1/teachers"))}
    async with generated.sf() as s:
        unav = defaultdict(set)
        for u in (await s.execute(select(m.TeacherUnavailability))).scalars():
            unav[u.teacher_id].add((u.day, u.period))
        reqs = {(r.section_id, r.subject_id): r for r in (await s.execute(select(m.SectionSubjectRequirement))).scalars()}
        assigned = {(a.teacher_id, a.section_id) for a in (await s.execute(select(m.TeacherSectionEligibility))).scalars()}
    for e in E:
        assert (e["day"], e["period"]) not in unav[e["teacher_id"]]                           # availability honoured
        assert teachers[e["teacher_id"]]["primary_subject_id"] == e["subject_id"]            # only their own subject
        assert (e["teacher_id"], e["section_id"]) in assigned                                  # only assigned sections
    got = Counter((e["section_id"], e["subject_id"]) for e in E)
    assert got == Counter({k: r.weekly_periods for k, r in reqs.items()})                      # weekly requirements met exactly
    per_day, per_week = Counter(), Counter()
    for e in E:
        per_day[(e["teacher_id"], e["day"])] += 1
        per_week[e["teacher_id"]] += 1
    for (tid, _d), n in per_day.items():
        assert n <= teachers[tid]["max_daily_periods"]
    for tid, n in per_week.items():
        assert n <= teachers[tid]["max_weekly_periods"]
    for tid in teachers:                                                                       # max consecutive periods
        for d in range(6):
            ps = sorted(e["period"] for e in E if e["teacher_id"] == tid and e["day"] == d)
            run = best = 0
            prev = None
            for p in ps:
                run = run + 1 if prev is not None and p == prev + 1 else 1      # engine rule: a break or lunch ends a run
                best, prev = max(best, run), p
            assert best <= teachers[tid]["max_consecutive_periods"], (tid, d, ps)


async def test_double_periods_are_single_logical_adjacent_blocks(generated):
    blocks = defaultdict(list)
    for e in generated.entries:
        if e["block_key"]:
            blocks[e["block_key"]].append(e)
    assert len(blocks) == 10 * 2 + 4                      # CS + PE in all 10 sections, science lab in the four grade 9-10 sections
    for key, es in blocks.items():
        assert len(es) == 2
        a, b = sorted(es, key=lambda e: e["period"])
        assert (a["day"], a["section_id"], a["teacher_id"], a["subject_id"]) == (b["day"], b["section_id"], b["teacher_id"], b["subject_id"])
        assert TEACHING.index(b["period"]) == TEACHING.index(a["period"]) + 1               # no break or lunch between the halves


async def test_views_are_built_from_the_saved_timetable(generated):
    tid = generated.tt["id"]
    cv = await ok(await generated.get(f"/api/v1/timetables/{tid}/class-view"))
    assert len(cv["sections"]) == 10 and all(g["total_periods"] == 35 for g in cv["sections"])
    tv = await ok(await generated.get(f"/api/v1/timetables/{tid}/teacher-view"))
    assert sum(g["total_periods"] for g in tv["teachers"]) == 350
    kinds = [r["kind"] for r in cv["sections"][0]["rows"]]
    assert kinds == ["TEACHING"] * 3 + ["BREAK"] + ["TEACHING"] * 2 + ["LUNCH"] + ["TEACHING"] * 2


# --------------------------------------------------------------------------------------------------- approval and versions
async def test_approval_publishing_and_version_history(generated):
    first = generated.tt["id"]
    appr = await ok(await generated.post(f"/api/v1/timetables/{first}/approve"))
    assert appr["status"] == "APPROVED" and appr["approved_by"] == "1" and appr["approved_at"]
    # a new generation is a NEW draft; the approved one is untouched
    second = await ok(await generated.post("/api/v1/timetables/generate", json={**GEN, "random_seed": 3}))
    assert second["status"] == "DRAFT" and second["version"] == appr["version"] + 1
    assert (await ok(await generated.get(f"/api/v1/timetables/{first}")))["status"] == "APPROVED"
    hist = await ok(await generated.get("/api/v1/timetable-history"))
    assert [h["status"] for h in hist] == ["DRAFT", "APPROVED"]
    assert hist[1]["approved_by_email"] == "principal@school.test" and hist[1]["entries"] == 350 and hist[1]["is_valid"] is True
    # approving the replacement supersedes (never deletes) the old one
    await ok(await generated.post(f"/api/v1/timetables/{second['id']}/approve"))
    hist = await ok(await generated.get("/api/v1/timetable-history"))
    assert [h["status"] for h in hist] == ["APPROVED", "SUPERSEDED"] and hist[1]["entries"] == 350
    assert (await generated.post(f"/api/v1/timetables/{first}/approve")).status_code == 422          # superseded cannot be re-approved


async def test_an_invalid_timetable_cannot_be_approved_and_the_old_approval_survives(generated):
    first = generated.tt["id"]
    await ok(await generated.post(f"/api/v1/timetables/{first}/approve"))
    second = await ok(await generated.post("/api/v1/timetables/generate", json={**GEN, "random_seed": 5}))
    assert second["status"] == "DRAFT", second          # a solver time-out here would show up as its real status
    entries = (await ok(await generated.get(f"/api/v1/timetables/{second['id']}")))["entries"]
    a, b = entries[0], next(e for e in entries if e["section_id"] != entries[0]["section_id"] and e["block_key"] is None and entries[0]["block_key"] is None)
    # the legacy unchecked PATCH can create a clash on purpose; approval must refuse it
    r = await generated.patch(f"/api/v1/timetables/{second['id']}/entries/{b['id']}", json={"teacher_id": a["teacher_id"], "day": a["day"], "period": a["period"]})
    if r.status_code == 200:
        r2 = await generated.post(f"/api/v1/timetables/{second['id']}/approve")
        assert r2.status_code == 422 and r2.json()["detail"]["violations"]
    assert (await ok(await generated.get(f"/api/v1/timetables/{first}")))["status"] == "APPROVED"


# --------------------------------------------------------------------------------------------------- validated editing
def _single(entries, section=None, skip=()):
    return [e for e in entries if e["block_key"] is None and (section is None or e["section_id"] == section) and e["id"] not in skip]


async def test_swap_that_stays_valid_is_saved_and_revalidated(generated):
    tid = generated.tt["id"]
    E = generated.entries
    sec = E[0]["section_id"]
    pool = _single(E, sec)
    done = None
    for i, a in enumerate(pool):                          # find any pair whose swap the validator accepts
        for b in pool[i + 1:]:
            r = await generated.post(f"/api/v1/timetables/{tid}/entries/swap", json={"entry_id": a["id"], "other_entry_id": b["id"]})
            if r.status_code == 200:
                done = (a, b, r.json())
                break
        if done:
            break
    assert done, "expected at least one valid swap in a section with free periods and several teachers"
    a, b, res = done
    assert res["is_valid"] is True and {c["entry_id"] for c in res["changed"]} == {a["id"], b["id"]}
    after = {e["id"]: e for e in (await ok(await generated.get(f"/api/v1/timetables/{tid}")))["entries"]}
    assert (after[a["id"]]["day"], after[a["id"]]["period"]) == (b["day"], b["period"]) and after[a["id"]]["manually_edited"]
    assert (await ok(await generated.post(f"/api/v1/timetables/{tid}/validate")))["is_valid"] is True


async def test_an_invalid_swap_is_rejected_and_nothing_changes(generated):
    tid = generated.tt["id"]
    E = generated.entries
    busy = {(e["teacher_id"], e["day"], e["period"]) for e in E}
    pair = None
    for a in _single(E):                       # a swap that would put a's teacher where they already teach another section
        for b in _single(E, a["section_id"], skip=(a["id"],)):
            if (a["day"], a["period"]) != (b["day"], b["period"]) and (a["teacher_id"], b["day"], b["period"]) in busy:
                pair = (a, b)
                break
        if pair:
            break
    assert pair, "a school this full always contains a swap that would double-book a teacher"
    a, b = pair
    r = await generated.post(f"/api/v1/timetables/{tid}/entries/swap", json={"entry_id": a["id"], "other_entry_id": b["id"]})
    detail = r.json()["detail"]
    assert r.status_code == 422 and "Nothing was changed" in detail["message"] and "TEACHER_CLASH" in detail["violation_counts"]
    same = {e["id"]: (e["day"], e["period"], e["manually_edited"]) for e in (await ok(await generated.get(f"/api/v1/timetables/{tid}")))["entries"]}
    assert same[a["id"]] == (a["day"], a["period"], False) and same[b["id"]] == (b["day"], b["period"], False)
    assert (await ok(await generated.post(f"/api/v1/timetables/{tid}/validate")))["is_valid"] is True       # still the valid draft


async def test_a_move_into_a_slot_the_teacher_is_unavailable_is_rejected(generated):
    tid = generated.tt["id"]
    E = generated.entries
    async with generated.sf() as s:
        unav = [(u.teacher_id, u.day, u.period) for u in (await s.execute(select(m.TeacherUnavailability))).scalars()]
    occupied = {(e["section_id"], e["day"], e["period"]) for e in E}
    for tid_, day, period in unav:
        for e in _single(E):
            if e["teacher_id"] == tid_ and (e["section_id"], day, period) not in occupied and period in TEACHING:
                r = await generated.post(f"/api/v1/timetables/{tid}/entries/{e['id']}/move", json={"day": day, "period": period})
                assert r.status_code == 422 and "TEACHER_UNAVAILABLE" in r.json()["detail"]["violation_counts"]
                return
    pytest.fail("expected a lesson whose teacher is unavailable in some empty slot of its section")


async def test_move_rules(generated):
    tid = generated.tt["id"]
    E = generated.entries
    a = _single(E)[0]
    assert (await generated.post(f"/api/v1/timetables/{tid}/entries/{a['id']}/move", json={"day": a["day"], "period": a["period"]})).status_code == 422
    occupied = next(e for e in E if e["section_id"] == a["section_id"] and e["id"] != a["id"])
    assert "not empty" in (await generated.post(f"/api/v1/timetables/{tid}/entries/{a['id']}/move", json={"day": occupied["day"], "period": occupied["period"]})).json()["detail"]
    dbl = next(e for e in E if e["block_key"])
    r = await generated.post(f"/api/v1/timetables/{tid}/entries/{dbl['id']}/move", json={"day": 0, "period": 1})
    assert r.status_code in (404, 422) and ("double" in r.text or "empty" in r.text or "not empty" in r.text or "violation" in r.text)
    r = await generated.post(f"/api/v1/timetables/{tid}/entries/swap", json={"entry_id": dbl["id"], "other_entry_id": next(e for e in E if e["section_id"] == dbl["section_id"] and not e["block_key"])["id"]})
    assert r.status_code == 422 and "double" in r.json()["detail"]
    other_sec = next(e for e in E if e["section_id"] != a["section_id"] and not e["block_key"])
    assert (await generated.post(f"/api/v1/timetables/{tid}/entries/swap", json={"entry_id": a["id"], "other_entry_id": other_sec["id"]})).status_code == 422
    assert (await generated.post(f"/api/v1/timetables/{tid}/entries/swap", json={"entry_id": a["id"], "other_entry_id": a["id"]})).status_code == 422
    assert (await generated.post(f"/api/v1/timetables/{tid}/entries/9999999/move", json={"day": 0, "period": 1})).status_code == 404
    assert (await generated.post(f"/api/v1/timetables/{tid}/entries/{a['id']}/move", json={"day": 9, "period": 1})).status_code == 422


async def test_approved_timetables_cannot_be_edited(generated):
    tid = generated.tt["id"]
    await ok(await generated.post(f"/api/v1/timetables/{tid}/approve"))
    a = _single(generated.entries)[0]
    r = await generated.post(f"/api/v1/timetables/{tid}/entries/{a['id']}/move", json={"day": 0, "period": 1})
    assert r.status_code == 422 and "DRAFT" in r.json()["detail"]


# --------------------------------------------------------------------------------------------------- export, dashboard, auth
async def test_pdf_export_of_saved_timetable(generated):
    tid = generated.tt["id"]
    secs = {s["name"]: s["id"] for s in await ok(await generated.get("/api/v1/sections"))}
    r = await generated.get(f"/api/v1/timetables/{tid}/export/class.pdf", params={"section_id": secs["6A"]})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "6A" in r.headers["content-disposition"] and r.content.rstrip().endswith(b"%%EOF")
    whole = await generated.get(f"/api/v1/timetables/{tid}/export/class.pdf")
    assert whole.content.startswith(b"%PDF") and len(whole.content) > len(r.content)
    t = next(t for t in await ok(await generated.get("/api/v1/teachers")) if t["name"] == "Priya")
    r = await generated.get(f"/api/v1/timetables/{tid}/export/teacher.pdf", params={"teacher_id": t["id"]})
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and "Priya" in r.headers["content-disposition"]
    assert (await generated.get(f"/api/v1/timetables/{tid}/export/class.pdf", params={"section_id": 99999})).status_code == 404
    assert (await generated.get("/api/v1/timetables/99999/export/class.pdf")).status_code == 404


async def test_export_refuses_a_timetable_without_a_schedule(demo):
    t = next(t for t in await ok(await demo.get("/api/v1/teachers")) if t["name"] == "Mahesh")
    await ok(await demo.put(f"/api/v1/teachers/{t['id']}/availability", json={"unavailable": [], "limits": {"max_daily_periods": 1, "max_weekly_periods": 2}}))
    bad = await ok(await demo.post("/api/v1/timetables/generate", json={"time_limit_seconds": 5, "num_workers": 1}))
    assert bad["status"] == "INFEASIBLE"
    assert (await demo.get(f"/api/v1/timetables/{bad['id']}/export/class.pdf")).status_code == 409


async def test_dashboard_overview_reflects_real_state(demo):
    o = await ok(await demo.get("/api/v1/dashboard/overview"))
    assert (o["sections_total"], o["classes_total"], o["periods_per_day"], o["working_days"]) == (10, 5, 7, 6)
    assert o["latest"] is None and o["approved"] is None and o["recent_activity"] == [] and o["structure_configured"] is True
    tt = await ok(await demo.post("/api/v1/timetables/generate", json=GEN))
    o = await ok(await demo.get("/api/v1/dashboard/overview"))
    assert o["latest"]["id"] == tt["id"] and o["latest"]["is_valid"] is True and o["approved"] is None
    await ok(await demo.post(f"/api/v1/timetables/{tt['id']}/approve"))
    o = await ok(await demo.get("/api/v1/dashboard/overview"))
    assert o["approved"]["id"] == tt["id"] and o["approved"]["by_email"] == "principal@school.test"
    assert [a["kind"] for a in o["recent_activity"]][:2] == ["approved", "generated"] or {a["kind"] for a in o["recent_activity"]} == {"approved", "generated"}


async def test_new_endpoints_require_a_principal(session_factory):
    app = create_app(SETTINGS, session_factory)
    urls = [("get", "/api/v1/generation/preflight"), ("get", "/api/v1/timetable-history"), ("get", "/api/v1/dashboard/overview"),
            ("post", "/api/v1/timetables/1/entries/swap"), ("post", "/api/v1/timetables/1/entries/1/move"),
            ("get", "/api/v1/timetables/1/export/class.pdf"), ("get", "/api/v1/timetables/1/export/teacher.pdf")]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for method, url in urls:
            assert (await getattr(c, method)(url)).status_code == 401, url
            assert (await getattr(c, method)(url, headers={"Authorization": f"Bearer {token(role='teacher')}"})).status_code == 403, url
