"""Alembic migrations against a real, empty PostgreSQL database."""
import asyncpg
import pytest

from app.database import Base, import_all_models
from tests.conftest import CREATED_DBS, _admin_exec, _plain, run_alembic, run_sync, url_for_db

pytestmark = pytest.mark.postgres


async def empty_db(admin_url, name):
    CREATED_DBS.append(name)  # dropped at session end (see conftest)
    await _admin_exec(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    await _admin_exec(admin_url, f'CREATE DATABASE "{name}"')
    return url_for_db(admin_url, name)


async def q(url, sql, *args):
    c = await asyncpg.connect(_plain(url))
    try:
        return await c.fetch(sql, *args)
    finally:
        await c.close()


def tables(url):
    rows = run_sync(q(url, "select tablename from pg_tables where schemaname='public'"))
    return {r[0] for r in rows}


def test_fresh_database_initialises_upgrades_downgrades_and_upgrades_again(pg_admin_url):
    if pg_admin_url is None:
        pytest.skip("no PostgreSQL")
    import_all_models()
    expected = set(Base.metadata.tables)
    url = run_sync(empty_db(pg_admin_url, "tt_migration_check"))
    try:
        assert tables(url) == set()
        r = run_alembic(url, "upgrade", "head")
        assert r.returncode == 0, r.stderr
        assert tables(url) == expected | {"alembic_version"}
        # the ORM models and the migrated schema describe the same database (no drift)
        r = run_alembic(url, "check")
        assert r.returncode == 0, r.stdout + r.stderr
        cur = run_alembic(url, "current")
        assert "0003 (head)" in cur.stdout + cur.stderr
        # structural facts that matter in production
        idx = {r[0]: r[1] for r in run_sync(q(url, "select indexname, indexdef from pg_indexes where schemaname='public'"))}
        assert "GENERATING" in idx["uq_one_generating"] and "APPROVED" in idx["uq_one_approved"]
        assert "UNIQUE" in idx["uq_one_generating"] and "UNIQUE" in idx["uq_one_approved"]
        assert "UNIQUE" in idx["uq_teacher_unavailability_whole_day"]
        fks = run_sync(q(url, "select count(*) from information_schema.table_constraints "
                              "where constraint_type='FOREIGN KEY' and table_schema='public'"))[0][0]
        assert fks == 14  # 12 original + grade_classes->academic_years + section->class (composite)
        # downgrade leaves nothing but the version table
        r = run_alembic(url, "downgrade", "base")
        assert r.returncode == 0, r.stderr
        assert tables(url) == {"alembic_version"}
        r = run_alembic(url, "upgrade", "head")
        assert r.returncode == 0, r.stderr
        assert tables(url) == expected | {"alembic_version"}
        # upgrade is idempotent
        assert run_alembic(url, "upgrade", "head").returncode == 0
    finally:
        pass  # database is removed with the others at session end


def test_offline_sql_generation_for_dba_review(pg_admin_url):
    if pg_admin_url is None:
        pytest.skip("no PostgreSQL")
    r = run_alembic(url_for_db(pg_admin_url, "postgres"), "upgrade", "head", "--sql")
    assert r.returncode == 0, r.stderr
    assert "CREATE TABLE timetables" in r.stdout and "CREATE UNIQUE INDEX uq_one_approved" in r.stdout
    assert "WHERE status = 'APPROVED'" in r.stdout


def test_alembic_refuses_non_postgres_and_missing_urls():
    r = run_alembic("sqlite+aiosqlite:///x.db", "upgrade", "head")
    assert r.returncode != 0 and "postgresql+asyncpg" in (r.stdout + r.stderr)
    r = run_alembic("", "upgrade", "head")
    assert r.returncode != 0 and "DATABASE_URL" in (r.stdout + r.stderr)


def test_upgrade_preserves_existing_timetable_data_and_backfills_structure(pg_admin_url):
    """A database created by migration 0001 and already holding a school + a stored timetable is upgraded to 0002
    without losing or rewriting any of it."""
    if pg_admin_url is None:
        pytest.skip("no PostgreSQL")
    url = run_sync(empty_db(pg_admin_url, "tt_migration_data"))
    assert run_alembic(url, "upgrade", "0001").returncode == 0

    async def seed_old_schema():
        c = await asyncpg.connect(_plain(url))
        try:
            await c.execute("insert into subjects (id, name, difficulty, allow_consecutive) values (1,'Maths',3,false),(2,'Art',1,true)")
            await c.execute("insert into school_classes (id, grade, section, active) values (1,6,'A',true),(2,6,'B',true),(3,8,'A',false)")
            await c.execute("insert into teachers (id,name,primary_subject_id,max_daily_periods,max_weekly_periods,active) "
                            "values (1,'Asha',1,6,30,true)")
            await c.execute("insert into timetables (id,version,status,created_at) values (1,1,'APPROVED',now())")
            await c.execute("insert into timetable_entries (timetable_id,section_id,subject_id,teacher_id,day,period,manually_edited) "
                            "values (1,1,1,1,0,1,false),(1,2,1,1,0,2,false)")
        finally:
            await c.close()
    run_sync(seed_old_schema())

    r = run_alembic(url, "upgrade", "head")
    assert r.returncode == 0, r.stderr

    entries = run_sync(q(url, "select section_id, subject_id, teacher_id, day, period from timetable_entries order by id"))
    assert [tuple(e) for e in entries] == [(1, 1, 1, 0, 1), (2, 1, 1, 0, 2)]
    assert run_sync(q(url, "select status from timetables"))[0][0] == "APPROVED"
    subj = run_sync(q(url, "select id, name, code, active, is_practical from subjects order by id"))
    assert [tuple(s) for s in subj] == [(1, "Maths", "S001", True, False), (2, "Art", "S002", True, False)]

    secs = run_sync(q(url, "select s.id, s.grade, s.section, s.active, g.grade, y.name, y.is_current "
                           "from school_classes s join grade_classes g on g.id = s.class_id and g.academic_year_id = s.academic_year_id "
                           "join academic_years y on y.id = s.academic_year_id order by s.id"))
    assert [(r[0], r[1], r[2], r[3]) for r in secs] == [(1, 6, "A", True), (2, 6, "B", True), (3, 8, "A", False)]
    assert all(r[1] == r[4] and r[5] == "Migrated" and r[6] is True for r in secs)
    assert run_sync(q(url, "select count(*) from grade_classes"))[0][0] == 2          # grades 6 and 8
    assert run_sync(q(url, "select count(*) from academic_years"))[0][0] == 1

    assert run_alembic(url, "check").returncode == 0                                   # models == migrated schema
    # downgrade restores the 0001 shape and keeps the timetable
    r = run_alembic(url, "downgrade", "0001")
    assert r.returncode == 0, r.stderr
    assert "academic_years" not in tables(url) and "grade_classes" not in tables(url)
    assert run_sync(q(url, "select count(*) from timetable_entries"))[0][0] == 2
    assert [tuple(r) for r in run_sync(q(url, "select grade, section from school_classes order by id"))] == [(6, "A"), (6, "B"), (8, "A")]


def test_upgrade_on_an_empty_school_invents_no_rows(pg_admin_url):
    if pg_admin_url is None:
        pytest.skip("no PostgreSQL")
    url = run_sync(empty_db(pg_admin_url, "tt_migration_empty"))
    assert run_alembic(url, "upgrade", "head").returncode == 0
    for table in ("academic_years", "grade_classes", "school_classes", "subjects"):
        assert run_sync(q(url, f"select count(*) from {table}"))[0][0] == 0, table


def test_0003_preserves_existing_assignments_and_requirements(pg_admin_url):
    """A 0002 database that already holds teacher-section links and weekly requirements keeps every one of them:
    links become active assignments with fresh surrogate ids, requirements become REGULAR sessions."""
    if pg_admin_url is None:
        pytest.skip("no PostgreSQL")
    url = run_sync(empty_db(pg_admin_url, "tt_migration_0003"))
    assert run_alembic(url, "upgrade", "0002").returncode == 0

    async def seed():
        c = await asyncpg.connect(_plain(url))
        try:
            await c.execute("insert into academic_years (id,name,start_date,end_date,is_current) values (1,'2026-27','2026-06-01','2027-03-31',true)")
            await c.execute("insert into grade_classes (id,academic_year_id,grade,active) values (1,1,6,true)")
            await c.execute("insert into subjects (id,name,code,difficulty,allow_consecutive,active,is_practical) "
                            "values (1,'Maths','MAT',3,false,true,false),(2,'Lab','LAB',2,true,true,true)")
            await c.execute("insert into school_classes (id,grade,section,active,class_id,academic_year_id) values (1,6,'A',true,1,1),(2,6,'B',true,1,1)")
            await c.execute("insert into teachers (id,name,primary_subject_id,max_daily_periods,max_weekly_periods,active) values (1,'Asha',1,6,30,true)")
            await c.execute("insert into teacher_section_eligibility (teacher_id,section_id) values (1,1),(1,2)")
            await c.execute("insert into section_subject_requirements (section_id,subject_id,weekly_periods,double_blocks) values (1,1,6,0),(1,2,4,1)")
        finally:
            await c.close()
    run_sync(seed())

    r = run_alembic(url, "upgrade", "head")
    assert r.returncode == 0, r.stderr
    rows = [tuple(x) for x in run_sync(q(url, "select teacher_id, section_id, active from teacher_section_eligibility order by section_id"))]
    assert rows == [(1, 1, True), (1, 2, True)]
    ids = [x[0] for x in run_sync(q(url, "select id from teacher_section_eligibility"))]
    assert len(set(ids)) == 2 and all(i is not None for i in ids)                     # surrogate keys were assigned
    reqs = [tuple(x) for x in run_sync(q(url, "select section_id, subject_id, weekly_periods, double_blocks, session_type "
                                              "from section_subject_requirements order by subject_id"))]
    assert reqs == [(1, 1, 6, 0, "REGULAR"), (1, 2, 4, 1, "REGULAR")]
    assert run_alembic(url, "check").returncode == 0                                   # models == migrated schema
    # the new uniqueness and check constraints are enforced by the database itself
    async def violate():
        c = await asyncpg.connect(_plain(url))
        out = []
        try:
            for sql in ("insert into teacher_section_eligibility (teacher_id,section_id,active) values (1,1,true)",
                        "update section_subject_requirements set session_type='NAP' where subject_id=1"):
                try:
                    await c.execute(sql)
                    out.append("accepted")
                except asyncpg.PostgresError as e:
                    out.append(type(e).__name__)
        finally:
            await c.close()
        return out
    assert run_sync(violate()) == ["UniqueViolationError", "CheckViolationError"]
    # downgrade keeps the links and requirements
    r = run_alembic(url, "downgrade", "0002")
    assert r.returncode == 0, r.stderr
    assert [tuple(x) for x in run_sync(q(url, "select teacher_id, section_id from teacher_section_eligibility order by section_id"))] == [(1, 1), (1, 2)]
    assert run_sync(q(url, "select count(*) from section_subject_requirements"))[0][0] == 2
