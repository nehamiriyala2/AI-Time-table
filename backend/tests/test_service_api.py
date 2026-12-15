import asyncio
import dataclasses
import time

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.main import create_app
from app.scheduling import models as m
from app.scheduling.domain import EntryRecord
from app.scheduling.solver import SolveOutcome, SolveParams, SolverStatus, solve_timetable
from app.scheduling.timetable_service import Conflict, TimetableService, Unprocessable
from tests import fixtures as fx
from tests.conftest import FAST, SETTINGS, token

GEN = {"time_limit_seconds": 20, "num_workers": 8, "random_seed": 7}


async def entry_count(sf, tt_id):
    async with sf() as s:
        return (await s.execute(select(func.count()).select_from(m.TimetableEntry)
                                .where(m.TimetableEntry.timetable_id == tt_id))).scalar_one()


# ----------------------------------------------------------------- auth
async def test_every_endpoint_requires_principal_auth(api):
    api.headers.pop("Authorization")
    calls = [("post", "/api/v1/timetables/generate", {}), ("get", "/api/v1/timetables/1", None),
             ("post", "/api/v1/timetables/1/validate", None), ("get", "/api/v1/timetables/1/teacher-view", None),
             ("get", "/api/v1/timetables/1/class-view", None), ("post", "/api/v1/timetables/1/approve", None),
             ("patch", "/api/v1/timetables/1/entries/1", {})]
    for method, url, body in calls:
        r = await api.request(method, url, json=body)
        assert r.status_code == 401, (method, url, r.status_code)
    api.headers["Authorization"] = f"Bearer {token(role='teacher')}"
    assert (await api.get("/api/v1/timetables/1")).status_code == 403
    api.headers["Authorization"] = "Bearer garbage"
    assert (await api.get("/api/v1/timetables/1")).status_code == 401
    # token signed with another secret
    from app.auth import create_access_token
    from app.config import Settings
    api.headers["Authorization"] = "Bearer " + create_access_token(Settings(jwt_secret="other"), "x")
    assert (await api.get("/api/v1/timetables/1")).status_code == 401


# ----------------------------------------------------------------- end-to-end happy path
async def test_generate_view_validate_approve_flow(api):
    r = await api.post("/api/v1/timetables/generate", json=GEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "DRAFT" and body["version"] == 1
    assert body["is_proven_optimal"] == (body["solver_status"] == "OPTIMAL")
    tid = body["id"]

    full = (await api.get(f"/api/v1/timetables/{tid}")).json()
    assert len(full["entries"]) == 68 and full["last_validation"]["is_valid"] is True

    v = (await api.post(f"/api/v1/timetables/{tid}/validate")).json()
    assert v["is_valid"] and v["violations"] == []

    cv = (await api.get(f"/api/v1/timetables/{tid}/class-view")).json()
    assert [s["owner_name"] for s in cv["sections"]] == ["6A", "6B"]
    grid = cv["sections"][0]
    assert sum(len(r["cells"]) for r in grid["rows"]) == grid["total_periods"] == 34
    for row in grid["rows"]:
        if row["kind"] != "TEACHING":
            assert row["cells"] == {}, "breaks must be empty in the view too"
    tv = (await api.get(f"/api/v1/timetables/{tid}/teacher-view")).json()
    assert sum(t["total_periods"] for t in tv["teachers"]) == 68

    a = await api.post(f"/api/v1/timetables/{tid}/approve")
    assert a.status_code == 200 and a.json()["status"] == "APPROVED" and a.json()["approved_by"] == "1"


async def test_manual_edit_that_breaks_a_rule_blocks_approval(api):
    tid = (await api.post("/api/v1/timetables/generate", json=GEN)).json()["id"]
    entries = (await api.get(f"/api/v1/timetables/{tid}")).json()["entries"]
    e = next(x for x in entries if x["block_key"] is None)
    r = await api.patch(f"/api/v1/timetables/{tid}/entries/{e['id']}", json={"period": 4})  # lunch/break slot
    assert r.status_code == 200 and r.json()["manually_edited"] is True
    v = (await api.post(f"/api/v1/timetables/{tid}/validate")).json()
    assert not v["is_valid"] and "BREAK_VIOLATION" in v["violation_counts"]
    a = await api.post(f"/api/v1/timetables/{tid}/approve")
    assert a.status_code == 422 and "BREAK_VIOLATION" in a.json()["detail"]["violation_counts"]
    st = (await api.get(f"/api/v1/timetables/{tid}")).json()["status"]
    assert st == "DRAFT"  # not published
    # restoring the lesson makes it approvable again
    await api.patch(f"/api/v1/timetables/{tid}/entries/{e['id']}", json={"period": e["period"]})
    assert (await api.post(f"/api/v1/timetables/{tid}/approve")).status_code == 200


async def test_editing_double_block_member_is_refused(api):
    tid = (await api.post("/api/v1/timetables/generate", json=GEN)).json()["id"]
    e = next(x for x in (await api.get(f"/api/v1/timetables/{tid}")).json()["entries"] if x["block_key"])
    assert (await api.patch(f"/api/v1/timetables/{tid}/entries/{e['id']}", json={"day": 0})).status_code == 422


async def test_unknown_timetable_is_404_and_bad_request_is_422(api):
    assert (await api.get("/api/v1/timetables/999")).status_code == 404
    assert (await api.post("/api/v1/timetables/generate", json={"time_limit_seconds": -1})).status_code == 422
    assert (await api.post("/api/v1/timetables/generate", json={"weights": {"nope": 1}})).status_code == 422


# ----------------------------------------------------------------- infeasible: nothing saved
async def test_infeasible_run_stores_diagnostics_but_no_entries(session_factory):
    spec = fx.small_school()
    for t in spec.teachers:
        if t.subject == "Mathematics":
            t.max_weekly = 5
    async with session_factory() as s:
        await fx.seed_db(s, spec)
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        body = (await c.post("/api/v1/timetables/generate", json=GEN)).json()
        assert body["status"] == "INFEASIBLE" and body["solver_status"] == "NOT_RUN"
        assert "Mathematics requires 12 weekly periods, but available teacher capacity is only 10" in body["message"]
        assert await entry_count(session_factory, body["id"]) == 0
        assert (await c.post(f"/api/v1/timetables/{body['id']}/approve")).status_code == 422
        assert (await c.post(f"/api/v1/timetables/{body['id']}/validate")).status_code == 422
        assert (await c.get(f"/api/v1/timetables/{body['id']}/class-view")).status_code == 409


async def test_solver_proven_infeasible_includes_unsat_core(session_factory):
    from tests.test_diagnostics import _tight_two_subject_spec
    async with session_factory() as s:
        await fx.seed_db(s, _tight_two_subject_spec())
    svc = TimetableService(session_factory, SETTINGS)
    tt = await svc.generate("p", FAST)
    assert tt.status == "INFEASIBLE" and tt.solver_status == "INFEASIBLE"
    core = tt.diagnostics["infeasibility"]
    assert core["proven_infeasible"] and any("Mathematics" in c for c in core["core"])
    assert "Conflict:" in tt.message and await entry_count(session_factory, tt.id) == 0


# ----------------------------------------------------------------- test 15: timeouts never publish invalid timetables
async def test_15a_unknown_after_timeout_stores_nothing_and_is_not_approvable(session_factory, seeded):
    def timeout_solver(problem, params):
        return SolveOutcome(SolverStatus.UNKNOWN, message="timeout, no solution", wall_time_seconds=0.01)

    svc = TimetableService(session_factory, SETTINGS, solver_fn=timeout_solver)
    tt = await svc.generate("p", FAST)
    assert tt.status == "FAILED" and tt.solver_status == "UNKNOWN"
    assert await entry_count(session_factory, tt.id) == 0
    with pytest.raises(Unprocessable):
        await svc.approve(tt.id, "p")


async def test_15b_real_solver_with_tiny_time_limit_never_yields_invalid_stored_timetable(session_factory):
    async with session_factory() as s:
        await fx.seed_db(s, fx.full_school())
    svc = TimetableService(session_factory, SETTINGS)
    tt = await svc.generate("p", SolveParams(time_limit_seconds=0.05, num_workers=1, random_seed=1))
    assert tt.status in ("DRAFT", "FAILED")  # a 50ms budget may or may not find a first solution
    if tt.status == "DRAFT":
        assert tt.solver_status in ("FEASIBLE", "OPTIMAL")
        rep = await svc.validate(tt.id)
        assert rep.is_valid  # whatever was stored is hard-constraint clean
    else:
        assert await entry_count(session_factory, tt.id) == 0
    # the status label must be truthful about optimality
    assert (tt.solver_status == "OPTIMAL") == (tt.status == "DRAFT" and "Optimal timetable" in tt.message)


async def test_15c_corrupt_solver_output_is_rejected_by_validator_gate(session_factory, seeded):
    def lying_solver(problem, params):
        good = solve_timetable(problem, FAST)
        bad = list(good.entries)
        bad[0] = dataclasses.replace(bad[0], period=4)  # lesson in the break
        return dataclasses.replace(good, entries=bad)

    svc = TimetableService(session_factory, SETTINGS, solver_fn=lying_solver)
    tt = await svc.generate("p", FAST)
    assert tt.status == "FAILED" and "validator rejected" in tt.message
    assert await entry_count(session_factory, tt.id) == 0
    assert any(v["code"] == "BREAK_VIOLATION" for v in tt.diagnostics["violations"])


async def test_solver_exception_ends_failed_not_stuck_generating(session_factory, seeded):
    def boom(problem, params):
        raise RuntimeError("segfault-ish")

    svc = TimetableService(session_factory, SETTINGS, solver_fn=boom)
    tt = await svc.generate("p", FAST)
    assert tt.status == "FAILED" and "segfault-ish" in tt.message
    # and a new generation is possible afterwards (lock released)
    svc2 = TimetableService(session_factory, SETTINGS)
    assert (await svc2.generate("p", FAST)).status == "DRAFT"


async def test_missing_configuration_fails_cleanly(session_factory):
    svc = TimetableService(session_factory, SETTINGS)
    tt = await svc.generate("p", FAST)
    assert tt.status == "FAILED" and "working days are not configured" in tt.message


# ----------------------------------------------------------------- test 16: versioning
async def test_16_regeneration_creates_new_version_and_keeps_approved_one(session_factory, seeded):
    svc = TimetableService(session_factory, SETTINGS)
    v1 = await svc.generate("p", FAST)
    await svc.approve(v1.id, "principal-1")
    before = [(e.section_id, e.subject_id, e.teacher_id, e.day, e.period) for e in await svc.entries(v1.id)]

    v2 = await svc.generate("p", dataclasses.replace(FAST, random_seed=99))
    assert v2.version == v1.version + 1 and v2.id != v1.id and v2.status == "DRAFT"
    again = await svc.get(v1.id)
    assert again.status == "APPROVED"  # untouched while v2 is only a draft
    assert before == [(e.section_id, e.subject_id, e.teacher_id, e.day, e.period) for e in await svc.entries(v1.id)]

    await svc.approve(v2.id, "principal-1")
    assert (await svc.get(v2.id)).status == "APPROVED"
    assert (await svc.get(v1.id)).status == "SUPERSEDED"  # retained, not deleted
    assert await entry_count(session_factory, v1.id) == len(before)  # history preserved

    # a failed regeneration also leaves the published version alone
    failing = TimetableService(session_factory, SETTINGS, solver_fn=lambda p, q: SolveOutcome(SolverStatus.UNKNOWN))
    v3 = await failing.generate("p", FAST)
    assert v3.status == "FAILED" and (await svc.get(v2.id)).status == "APPROVED"


async def test_db_allows_only_one_approved_timetable(session_factory, seeded):
    from sqlalchemy.exc import IntegrityError
    svc = TimetableService(session_factory, SETTINGS)
    a = await svc.generate("p", FAST)
    b = await svc.generate("p", dataclasses.replace(FAST, random_seed=5))
    await svc.approve(a.id, "p")
    async with session_factory() as s:
        row = await s.get(m.Timetable, b.id)
        row.status = "APPROVED"  # bypass the service on purpose
        with pytest.raises(IntegrityError):
            await s.commit()


# ----------------------------------------------------------------- concurrency
async def test_duplicate_generation_requests_cannot_create_conflicting_versions(session_factory, seeded):
    def slow(problem, params):
        time.sleep(0.8)
        return solve_timetable(problem, params)

    svc = TimetableService(session_factory, SETTINGS, solver_fn=slow)
    results = await asyncio.gather(*[svc.generate("p", FAST) for _ in range(4)], return_exceptions=True)
    ok = [r for r in results if not isinstance(r, Exception)]
    conflicts = [r for r in results if isinstance(r, Conflict)]
    assert len(ok) == 1 and len(conflicts) == 3, results
    async with session_factory() as s:
        n = (await s.execute(select(func.count()).select_from(m.Timetable))).scalar_one()
    assert n == 1  # the rejected requests left no rows behind


async def test_two_service_instances_share_the_db_level_guard(session_factory, seeded):
    """Simulates two API workers: separate service objects, same database."""
    a, b = TimetableService(session_factory, SETTINGS), TimetableService(session_factory, SETTINGS)
    await a.reserve("p")
    with pytest.raises(Conflict):
        await b.reserve("p")


async def test_stale_generating_row_is_reclaimed(session_factory, seeded):
    from datetime import datetime, timedelta, timezone
    svc = TimetableService(session_factory, SETTINGS)
    tt = await svc.reserve("p")
    async with session_factory() as s:
        row = await s.get(m.Timetable, tt.id)
        row.created_at = datetime.now(timezone.utc) - timedelta(days=1)
        await s.commit()
    nxt = await svc.generate("p", FAST)  # does not raise Conflict
    assert nxt.status == "DRAFT" and (await svc.get(tt.id)).status == "FAILED"


async def test_background_generation_returns_202_then_completes(api, session_factory):
    r = await api.post("/api/v1/timetables/generate", json={**GEN, "run_in_background": True})
    assert r.status_code == 202 and r.json()["status"] == "GENERATING"
    tid = r.json()["id"]
    second = await api.post("/api/v1/timetables/generate", json=GEN)
    assert second.status_code == 409  # still running -> no conflicting version
    for _ in range(100):
        st = (await api.get(f"/api/v1/timetables/{tid}")).json()["status"]
        if st != "GENERATING":
            break
        await asyncio.sleep(0.2)
    assert st == "DRAFT"


async def test_event_loop_stays_responsive_during_a_long_solve(session_factory):
    """Real 10-section solve (~10 s). A heartbeat coroutine must keep ticking while it runs."""
    async with session_factory() as s:
        await fx.seed_db(s, fx.full_school())
    svc = TimetableService(session_factory, SETTINGS)
    gaps, stop = [], False

    async def heartbeat():
        last = time.perf_counter()
        while not stop:
            await asyncio.sleep(0.05)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    hb = asyncio.create_task(heartbeat())
    tt = await svc.generate("p", SolveParams(time_limit_seconds=60, num_workers=8, random_seed=7))
    stop = True
    await hb
    assert tt.status == "DRAFT"
    assert len(gaps) > 20 and max(gaps) < 1.0, f"event loop stalled: max gap {max(gaps):.2f}s"
    assert (await svc.validate(tt.id)).is_valid
