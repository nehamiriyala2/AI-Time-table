"""Behaviour that only a real PostgreSQL can prove: driver, JSONB, enforced constraints, row-level
locking races, and transaction rollback.  Schema comes from the Alembic migration."""
import asyncio
import dataclasses
import time

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.main import create_app
from app.scheduling import models as m
from app.scheduling.domain import EntryRecord
from app.scheduling.solver import solve_timetable
from app.scheduling.timetable_service import Conflict, TimetableService, Unprocessable
from httpx import ASGITransport, AsyncClient
from tests import fixtures as fx
from tests.conftest import FAST, SETTINGS, add_principal, token

pytestmark = pytest.mark.postgres


async def seed(sf):
    async with sf() as s:
        await fx.seed_db(s, fx.small_school())


async def count(sf, model, *where):
    async with sf() as s:
        return (await s.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


# ------------------------------------------------------------------ connection
async def test_connects_to_real_postgresql_through_asyncpg(pg_session_factory):
    async with pg_session_factory() as s:
        assert s.bind.dialect.name == "postgresql" and s.bind.dialect.driver == "asyncpg"
        version = (await s.execute(text("select version()"))).scalar_one()
        num = int((await s.execute(text("show server_version_num"))).scalar_one())
    assert version.startswith("PostgreSQL") and num >= 140000, version


async def test_json_columns_are_jsonb_and_queryable(pg_session_factory):
    async with pg_session_factory() as s:
        rows = (await s.execute(text(
            "select table_name, column_name, data_type from information_schema.columns "
            "where table_schema='public' and column_name in "
            "('diagnostics','solve_stats','last_validation','working_days')"))).all()
    assert len(rows) == 4 and {r[2] for r in rows} == {"jsonb"}
    async with pg_session_factory() as s:
        s.add(m.Timetable(version=1, status="FAILED", diagnostics={"precheck": [{"code": "X"}], "n": 3}))
        await s.commit()
        hit = (await s.execute(text("select count(*) from timetables where diagnostics @> '{\"n\": 3}'"))).scalar_one()
        assert hit == 1


# ------------------------------------------------------------------ constraints are enforced by the database
async def test_database_rejects_invalid_rows(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)

    async def must_fail(obj_factory, label):
        async with sf() as s:
            s.add_all(obj_factory())
            with pytest.raises(IntegrityError):
                await s.commit()
        return label

    tt = lambda **k: m.Timetable(**{"version": 50, "status": "DRAFT", **k})
    await must_fail(lambda: [tt(status="BOGUS")], "status check")
    await must_fail(lambda: [tt(version=0)], "version check")
    await must_fail(lambda: [m.SchoolSettings(id=2, working_days=[0])], "settings singleton")
    await must_fail(lambda: [m.SectionSubjectRequirement(section_id=1, subject_id=8, weekly_periods=0)], "weekly>=1")
    await must_fail(lambda: [m.SectionSubjectRequirement(section_id=1, subject_id=2, weekly_periods=3,
                                                         double_blocks=2)], "unique(section,subject) / double fits")
    await must_fail(lambda: [m.Teacher(name="x", primary_subject_id=999, max_daily_periods=6,
                                       max_weekly_periods=30)], "FK teacher.subject")
    await must_fail(lambda: [m.Subject(name="Telugu", code="TELX", difficulty=1)], "unique subject name")
    await must_fail(lambda: [m.Subject(name="New", code="NEWX", difficulty=7)], "difficulty range")
    async with sf() as s:
        sec = (await s.execute(select(m.SchoolClass))).scalars().first()
    from datetime import date
    await must_fail(lambda: [m.Subject(name="Zzz", code="S001", difficulty=1)], "unique subject code")
    await must_fail(lambda: [m.AcademicYear(name="2027-28", start_date=date(2027, 6, 1), end_date=date(2028, 3, 31),
                                            is_current=True)], "only one current academic year")
    await must_fail(lambda: [m.AcademicYear(name="bad", start_date=date(2027, 6, 1), end_date=date(2027, 6, 1))],
                    "academic year dates ordered")
    await must_fail(lambda: [m.GradeClass(academic_year_id=1, grade=sec.grade)], "one class per grade per year")
    await must_fail(lambda: [m.GradeClass(academic_year_id=999, grade=7)], "class needs a real academic year")
    await must_fail(lambda: [m.SchoolClass(class_id=sec.class_id, academic_year_id=1, grade=sec.grade, section=sec.section)],
                    "unique section label per class")
    await must_fail(lambda: [m.SchoolClass(class_id=sec.class_id, academic_year_id=1, grade=sec.grade + 1, section="Q")],
                    "section grade must equal its class's grade (composite FK)")
    await must_fail(lambda: [m.SchoolClass(class_id=sec.class_id, academic_year_id=999, grade=sec.grade, section="Q")],
                    "section year must equal its class's year (composite FK)")
    await must_fail(lambda: [m.SchoolClass(class_id=999, academic_year_id=1, grade=sec.grade, section="Q")],
                    "section needs a real class")
    await must_fail(lambda: [m.TeacherUnavailability(teacher_id=1, day=9, period=1)], "day range")
    await must_fail(lambda: [m.TeacherUnavailability(teacher_id=1, day=2, period=None),
                             m.TeacherUnavailability(teacher_id=1, day=2, period=None)],
                    "whole-day duplicate (partial unique index)")
    await must_fail(lambda: [m.PeriodSlot(number=40, kind="NAP")], "period kind")
    # two timetables may not be GENERATING / APPROVED at once, but FAILED ones are unlimited
    async with sf() as s:
        s.add_all([tt(version=60, status="FAILED"), tt(version=61, status="FAILED")])
        await s.commit()
    await must_fail(lambda: [tt(version=62, status="GENERATING"), tt(version=63, status="GENERATING")],
                    "one generating")
    await must_fail(lambda: [tt(version=64, status="APPROVED"), tt(version=65, status="APPROVED")], "one approved")
    await must_fail(lambda: [tt(version=60)], "unique version")
    await must_fail(lambda: [m.TimetableEntry(timetable_id=60, section_id=1, subject_id=1, teacher_id=9999,
                                              day=0, period=1)], "FK entry.teacher")
    await must_fail(lambda: [m.TimetableEntry(timetable_id=60, section_id=1, subject_id=1, teacher_id=1,
                                              day=9, period=1)], "entry day range")


async def test_cannot_delete_a_teacher_that_appears_in_a_timetable(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)
    svc = TimetableService(sf, SETTINGS)
    tt = await svc.generate("1", FAST)
    assert tt.status == "DRAFT"
    async with sf() as s:
        used = (await s.execute(select(m.TimetableEntry.teacher_id).limit(1))).scalar_one()
        with pytest.raises(IntegrityError):  # ON DELETE restrict: history cannot be orphaned
            await s.execute(text("delete from teachers where id = :i"), {"i": used})
            await s.commit()


# ------------------------------------------------------------------ concurrent generation
async def test_ten_simultaneous_reservations_exactly_one_wins(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)
    services = [TimetableService(sf, SETTINGS) for _ in range(10)]  # like 10 API workers
    results = await asyncio.gather(*[s.reserve("1") for s in services], return_exceptions=True)
    wins = [r for r in results if not isinstance(r, Exception)]
    assert len(wins) == 1, results
    assert all(isinstance(r, Conflict) for r in results if isinstance(r, Exception)), results
    assert await count(sf, m.Timetable) == 1
    assert await count(sf, m.Timetable, m.Timetable.status == "GENERATING") == 1


async def test_concurrent_generate_requests_over_http(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)
    await add_principal(sf)

    def slow(problem, params):
        time.sleep(1.0)
        return solve_timetable(problem, params)

    app = create_app(SETTINGS, sf, solver_fn=slow)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        body = {"time_limit_seconds": 20, "num_workers": 4, "random_seed": 1}
        rs = await asyncio.gather(*[c.post("/api/v1/timetables/generate", json=body) for _ in range(6)])
    codes = sorted(r.status_code for r in rs)
    assert codes == [200] + [409] * 5, codes
    assert await count(sf, m.Timetable) == 1
    assert await count(sf, m.Timetable, m.Timetable.status == "DRAFT") == 1


# ------------------------------------------------------------------ atomic approval
async def make_drafts(sf, n):
    """One real solve, then n extra DRAFT versions that copy its (valid) entries."""
    svc = TimetableService(sf, SETTINGS)
    base = await svc.generate("1", FAST)
    assert base.status == "DRAFT"
    ids = [base.id]
    rows = await svc.entries(base.id)
    for _ in range(n - 1):
        async with sf() as s:
            async with s.begin():
                ver = (await s.execute(select(func.max(m.Timetable.version)))).scalar_one() + 1
                t = m.Timetable(version=ver, status="DRAFT", solver_status="FEASIBLE")
                s.add(t)
                await s.flush()
                s.add_all(m.TimetableEntry(timetable_id=t.id, section_id=r.section_id, subject_id=r.subject_id,
                                           teacher_id=r.teacher_id, day=r.day, period=r.period,
                                           block_key=r.block_key) for r in rows)
                ids.append(t.id)
    return svc, ids


async def test_concurrent_approvals_never_leave_two_published(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)
    svc, ids = await make_drafts(sf, 3)
    first = await svc.approve(ids[0], "1")
    assert first.status == "APPROVED"
    for rnd in range(6):  # repeat to hit different interleavings
        contenders = ids[1:]
        results = await asyncio.gather(*[TimetableService(sf, SETTINGS).approve(i, "1") for i in contenders],
                                       return_exceptions=True)
        for r in results:
            assert not isinstance(r, Exception) or isinstance(r, (Conflict, Unprocessable)), repr(r)
        assert await count(sf, m.Timetable, m.Timetable.status == "APPROVED") == 1, results
        # reset: all but one back to DRAFT-able state is not needed; re-draft the losers for next round
        async with sf() as s:
            async with s.begin():
                await s.execute(text("update timetables set status='DRAFT' where status in ('SUPERSEDED') "
                                     "and id = any(:ids)"), {"ids": ids})
    assert await count(sf, m.TimetableEntry) > 0


async def test_failed_approval_rolls_back_the_demotion_of_the_published_version(pg_session_factory):
    """A trigger makes promoting draft B fail AFTER the previous approved version A was already demoted
    inside the same transaction.  Atomicity means A must still be APPROVED and B still DRAFT."""
    sf = pg_session_factory
    await seed(sf)
    svc, ids = await make_drafts(sf, 2)
    a, b = ids
    await svc.approve(a, "1")
    async with sf() as s:
        await s.execute(text(
            "create function refuse_b() returns trigger language plpgsql as $$ begin "
            "raise exception 'simulated failure while publishing'; end $$"))
        await s.execute(text(f"create trigger t_refuse before update on timetables for each row "
                             f"when (new.id = {b} and new.status = 'APPROVED') execute function refuse_b()"))
        await s.commit()
    with pytest.raises(Exception, match="simulated failure"):
        await svc.approve(b, "1")
    assert (await svc.get(a)).status == "APPROVED"  # demotion rolled back
    assert (await svc.get(b)).status == "DRAFT"
    assert await count(sf, m.Timetable, m.Timetable.status == "APPROVED") == 1


# ------------------------------------------------------------------ transaction rollback during generation
async def test_failed_commit_of_a_generation_leaves_no_partial_timetable(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)
    svc = TimetableService(sf, SETTINGS)
    tt = await svc.reserve("1")
    good = [EntryRecord(1, 1, 1, 0, 1), EntryRecord(1, 1, 1, 0, 2)]
    bad = good + [EntryRecord(1, 1, 9999, 0, 3)]  # teacher 9999 does not exist -> FK violation at flush
    with pytest.raises(IntegrityError):
        await svc._finish(tt.id, m.TimetableStatus.DRAFT, entries=bad, solver_status="OPTIMAL")
    assert await count(sf, m.TimetableEntry) == 0  # the two good rows were rolled back with the bad one
    assert (await svc.get(tt.id)).status == "GENERATING"  # status change rolled back too


async def test_generation_crash_is_recorded_as_failed_without_entries(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)

    def corrupt_ids(problem, params):
        out = solve_timetable(problem, params)
        out.entries[0] = dataclasses.replace(out.entries[0], teacher_id=9999)  # validator gate catches first
        return out

    tt = await TimetableService(sf, SETTINGS, solver_fn=corrupt_ids).generate("1", FAST)
    assert tt.status == "FAILED" and await count(sf, m.TimetableEntry) == 0
    # and the system is not wedged
    assert (await TimetableService(sf, SETTINGS).generate("1", FAST)).status == "DRAFT"


async def test_regeneration_preserves_previous_versions_in_postgres(pg_session_factory):
    sf = pg_session_factory
    await seed(sf)
    svc = TimetableService(sf, SETTINGS)
    v1 = await svc.generate("1", FAST)
    await svc.approve(v1.id, "1")
    n1 = await count(sf, m.TimetableEntry, m.TimetableEntry.timetable_id == v1.id)
    v2 = await svc.generate("1", dataclasses.replace(FAST, random_seed=11))
    assert (v2.version, (await svc.get(v1.id)).status) == (2, "APPROVED")
    await svc.approve(v2.id, "1")
    assert (await svc.get(v1.id)).status == "SUPERSEDED" and (await svc.get(v2.id)).status == "APPROVED"
    assert await count(sf, m.TimetableEntry, m.TimetableEntry.timetable_id == v1.id) == n1
