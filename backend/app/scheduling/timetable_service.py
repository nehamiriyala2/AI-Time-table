"""Stage 6 - orchestration: load -> pre-check -> solve (in a worker thread) -> independently
validate -> persist transactionally -> versioning / approval.

Invariants this module enforces:
  * An entry set is stored ONLY if the independent validator reports zero violations.
  * INFEASIBLE / UNKNOWN / MODEL_INVALID / ERROR never store entries (only a status row with
    diagnostics so the principal can see why).
  * A new generation never modifies or deletes an existing timetable version.
  * Only a DRAFT that validates *at approval time* can become APPROVED.
  * At most one generation runs at a time (DB partial unique index; works across processes).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from . import diagnostics
from . import models as m
from .data_loader import ConfigurationError, load_problem
from .domain import EntryRecord, ProblemData
from .scoping import GenerationScope, ScopeError, ScopedProblem, apply_scope, restrict_to_pairs
from .models import TimetableStatus as TS
from .solver import SolveOutcome, SolveParams, SolverStatus, solve_timetable
from .validator import ValidationReport, validate_timetable

log = logging.getLogger("scheduling.service")

SolverFn = Callable[[ProblemData, SolveParams], SolveOutcome]


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class Unprocessable(Exception):
    def __init__(self, message: str, report: Optional[ValidationReport] = None):
        super().__init__(message)
        self.report = report


def _now() -> datetime:
    return datetime.now(timezone.utc)


def report_to_json(rep: ValidationReport) -> Dict[str, Any]:
    return {"is_valid": rep.is_valid, "entries_checked": rep.entries_checked,
            "violation_counts": rep.by_code(), "violations": [v.as_dict() for v in rep.violations[:500]],
            "validated_at": _now().isoformat()}


class TimetableService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], settings: Settings,
                 solver_fn: SolverFn = solve_timetable) -> None:
        self._sf = session_factory
        self._settings = settings
        self._solver_fn = solver_fn
        self._background: set = set()

    # ------------------------------------------------------------------ generation
    async def reserve(self, created_by: str) -> m.Timetable:
        """Insert the GENERATING row.  The partial unique index makes a second concurrent
        reservation fail even across processes -> Conflict."""
        for attempt in range(3):
            async with self._sf() as session:
                await self._reap_stale(session)
                next_version = (await session.execute(select(func.coalesce(func.max(m.Timetable.version), 0)))
                                ).scalar_one() + 1
                tt = m.Timetable(version=next_version, status=TS.GENERATING.value, created_by=created_by)
                session.add(tt)
                try:
                    await session.commit()
                    return tt
                except IntegrityError:
                    await session.rollback()
                    running = (await session.execute(
                        select(m.Timetable.id).where(m.Timetable.status == TS.GENERATING.value))).first()
                    if running:
                        raise Conflict("A timetable generation is already in progress.")
                    log.warning("version race on reserve, retry %d", attempt)
        raise Conflict("Could not reserve a timetable version; please retry.")

    async def _reap_stale(self, session: AsyncSession) -> None:
        cutoff = _now() - timedelta(seconds=self._settings.generation_stale_after_seconds)
        res = await session.execute(
            update(m.Timetable)
            .where(m.Timetable.status == TS.GENERATING.value, m.Timetable.created_at < cutoff)
            .values(status=TS.FAILED.value, finished_at=_now(),
                    message="Generation abandoned (process stopped before finishing)."))
        if res.rowcount:
            log.warning("reaped %d stale GENERATING timetable(s)", res.rowcount)
            await session.commit()

    async def generate(self, created_by: str, params: SolveParams,
                       scope: Optional[GenerationScope] = None) -> m.Timetable:
        tt = await self.reserve(created_by)
        return await self.run_generation(tt.id, params, scope)

    def start_background(self, timetable_id: int, params: SolveParams,
                         scope: Optional[GenerationScope] = None) -> None:
        task = asyncio.create_task(self.run_generation(timetable_id, params, scope))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def run_generation(self, timetable_id: int, params: SolveParams,
                             scope: Optional[GenerationScope] = None) -> m.Timetable:
        """Never leaves the row in GENERATING: any error ends as FAILED."""
        try:
            return await self._run_generation(timetable_id, params, scope)
        except Exception as exc:  # noqa: BLE001
            log.exception("generation %s crashed", timetable_id)
            await self._finish(timetable_id, TS.FAILED, message=f"Unexpected error: {exc}")
            return await self.get(timetable_id)

    @staticmethod
    async def baseline_timetable(session: AsyncSession) -> Optional[m.Timetable]:
        """The timetable a class-wise generation builds on: the newest DRAFT or APPROVED version.  Every scoped draft
        already contains all lessons of its baseline, so the newest one carries the work done so far (e.g. Grade 6
        generated first, Grade 7 next) without having to approve in between."""
        return (await session.execute(
            select(m.Timetable).where(m.Timetable.status.in_([TS.DRAFT.value, TS.APPROVED.value]))
            .order_by(m.Timetable.id.desc()).limit(1))).scalar_one_or_none()

    async def approved_entries(self, session: AsyncSession) -> List[EntryRecord]:
        base = await self.baseline_timetable(session)
        tt_id = base.id if base is not None else None
        if tt_id is None:
            return []
        rows = (await session.execute(select(m.TimetableEntry).where(m.TimetableEntry.timetable_id == tt_id))
                ).scalars().all()
        return self.to_records(rows)

    async def _run_generation(self, timetable_id: int, params: SolveParams,
                              scope: Optional[GenerationScope] = None) -> m.Timetable:
        scoped: Optional[ScopedProblem] = None
        async with self._sf() as session:
            try:
                problem = await load_problem(session)
                if scope is not None:
                    scoped = apply_scope(problem, scope, await self.approved_entries(session))
                    problem = scoped.problem
            except (ConfigurationError, ScopeError) as exc:
                await self._finish(timetable_id, TS.FAILED, message=str(exc))
                return await self.get(timetable_id)

        issues = diagnostics.precheck(problem)
        diag: Dict[str, Any] = {"precheck": [i.as_dict() for i in issues]}
        if scoped is not None:
            diag["scope"] = {"pairs": [list(p) for p in scoped.scope_pairs],
                             "generated_sections": sorted(scope.section_ids),
                             "generated_subjects": sorted(scope.subject_ids) if scope.subject_ids else None,
                             "chosen_teachers": sorted(scope.teacher_ids) if scope.teacher_ids else None,
                             "kept_lessons": len(scoped.pinned)}
        if diagnostics.has_blocking_issues(issues):
            errs = [i.message for i in issues if i.severity == "error"]
            await self._finish(timetable_id, TS.INFEASIBLE, solver_status="NOT_RUN", diagnostics=diag,
                               message="Pre-solver validation found requirements that cannot be met: "
                                       + " | ".join(errs[:5]) + (" ..." if len(errs) > 5 else ""))
            return await self.get(timetable_id)

        # CPU bound: keep the event loop free.
        outcome = await asyncio.to_thread(self._solver_fn, problem, params)
        stats = {**outcome.stats, "wall_time_seconds": outcome.wall_time_seconds}

        if outcome.status.has_solution and scoped is not None:
            # classes that were not selected must come out exactly as they were
            kept = {(e.section_id, e.subject_id, e.teacher_id, e.day, e.period) for e in scoped.pinned}
            got = {(e.section_id, e.subject_id, e.teacher_id, e.day, e.period) for e in outcome.entries
                   if (e.section_id, e.subject_id) not in scoped.generate_pairs}
            if kept != got:
                await self._finish(timetable_id, TS.FAILED, solver_status=outcome.status.value, diagnostics=diag,
                                   solve_stats=stats,
                                   message="Internal error: existing lessons of other classes would have changed, "
                                           "so nothing was saved.")
                return await self.get(timetable_id)

        if outcome.status.has_solution:
            report = validate_timetable(problem, outcome.entries)  # never trust the solver
            if not report.is_valid:
                log.error("validator rejected solver output: %s", report.by_code())
                diag["violations"] = [v.as_dict() for v in report.violations[:200]]
                await self._finish(timetable_id, TS.FAILED, solver_status=outcome.status.value, diagnostics=diag,
                                   solve_stats=stats,
                                   message="Internal error: the independent validator rejected the solver's "
                                           "output, so nothing was saved. " + str(report.by_code()))
                return await self.get(timetable_id)
            diag["goal_penalties"] = outcome.goal_penalties
            diag["weights"] = outcome.stats.get("weights")
            await self._finish(timetable_id, TS.DRAFT, solver_status=outcome.status.value, entries=outcome.entries,
                               diagnostics=diag, solve_stats=stats, message=outcome.message,
                               objective=outcome.objective_value, bound=outcome.best_bound,
                               validation=report_to_json(report))
            return await self.get(timetable_id)

        if outcome.status == SolverStatus.INFEASIBLE:
            expl = await asyncio.to_thread(diagnostics.explain_infeasibility, problem)
            diag["infeasibility"] = expl.as_dict()
            msg = outcome.message
            if expl.core:
                msg += " Conflict: " + "; ".join(expl.core[:8])
            await self._finish(timetable_id, TS.INFEASIBLE, solver_status=outcome.status.value, diagnostics=diag,
                               solve_stats=stats, message=msg)
            return await self.get(timetable_id)

        # UNKNOWN / MODEL_INVALID / ERROR
        await self._finish(timetable_id, TS.FAILED, solver_status=outcome.status.value, diagnostics=diag,
                           solve_stats=stats, message=outcome.message or "Solver did not produce a timetable.")
        return await self.get(timetable_id)

    async def _finish(self, timetable_id: int, status: TS, *, solver_status: Optional[str] = None,
                      entries: Sequence[EntryRecord] = (), diagnostics: Optional[dict] = None,
                      solve_stats: Optional[dict] = None, message: Optional[str] = None,
                      objective: Optional[float] = None, bound: Optional[float] = None,
                      validation: Optional[dict] = None) -> None:
        """Single transaction: entries + status become visible together, or not at all."""
        async with self._sf() as session:
            async with session.begin():
                tt = await session.get(m.Timetable, timetable_id)
                if tt is None:
                    raise NotFound(f"timetable {timetable_id}")
                if entries:
                    session.add_all(m.TimetableEntry(
                        timetable_id=timetable_id, section_id=e.section_id, subject_id=e.subject_id,
                        teacher_id=e.teacher_id, day=e.day, period=e.period, block_key=e.block_key)
                        for e in entries)
                tt.status = status.value
                tt.solver_status = solver_status
                tt.message = message
                tt.diagnostics = diagnostics
                tt.solve_stats = solve_stats
                tt.objective_value = objective
                tt.best_bound = bound
                tt.last_validation = validation
                tt.finished_at = _now()

    # ------------------------------------------------------------------ reads
    async def get(self, timetable_id: int) -> m.Timetable:
        async with self._sf() as session:
            tt = await session.get(m.Timetable, timetable_id)
            if tt is None:
                raise NotFound(f"Timetable {timetable_id} not found")
            return tt

    async def list_all(self) -> List[m.Timetable]:
        async with self._sf() as session:
            rows = await session.execute(select(m.Timetable).order_by(m.Timetable.id.desc()))
            return list(rows.scalars().all())

    async def entries(self, timetable_id: int) -> List[m.TimetableEntry]:
        async with self._sf() as session:
            rows = (await session.execute(
                select(m.TimetableEntry).where(m.TimetableEntry.timetable_id == timetable_id)
                .order_by(m.TimetableEntry.section_id, m.TimetableEntry.day, m.TimetableEntry.period))).scalars().all()
            return list(rows)

    @staticmethod
    def to_records(rows: Sequence[m.TimetableEntry]) -> List[EntryRecord]:
        return [EntryRecord(section_id=r.section_id, subject_id=r.subject_id, teacher_id=r.teacher_id, day=r.day,
                            period=r.period, block_key=r.block_key, id=r.id) for r in rows]

    async def load_problem(self, timetable: Optional[m.Timetable] = None) -> ProblemData:
        """The current school data; for a timetable that was generated for part of the school, restricted to the
        (section, subject) pairs it covers, so it is validated and displayed against what it was built for."""
        async with self._sf() as session:
            problem = await load_problem(session)
        pairs = ((timetable.diagnostics or {}).get("scope") or {}).get("pairs") if timetable is not None else None
        return restrict_to_pairs(problem, pairs) if pairs else problem

    # ------------------------------------------------------------------ validate / approve / edit
    async def validate(self, timetable_id: int) -> ValidationReport:
        tt = await self.get(timetable_id)
        if tt.status in (TS.INFEASIBLE.value, TS.FAILED.value, TS.GENERATING.value):
            raise Unprocessable(f"Timetable {timetable_id} has status {tt.status} and contains no timetable "
                                f"to validate.")
        problem = await self.load_problem(tt)
        rep = validate_timetable(problem, self.to_records(await self.entries(timetable_id)))
        async with self._sf() as session:
            async with session.begin():
                row = await session.get(m.Timetable, timetable_id)
                row.last_validation = report_to_json(rep)
        return rep

    async def approve(self, timetable_id: int, approver: str) -> m.Timetable:
        """Re-validates against the *current* school data inside the approval; a stored earlier
        'valid' flag is never trusted."""
        tt = await self.get(timetable_id)
        if tt.status != TS.DRAFT.value:
            raise Unprocessable(f"Only a DRAFT timetable can be approved (this one is {tt.status}).")
        problem = await self.load_problem(tt)
        rows = await self.entries(timetable_id)
        if not rows:
            raise Unprocessable("Timetable has no entries.")
        rep = validate_timetable(problem, self.to_records(rows))
        if not rep.is_valid:
            async with self._sf() as session:
                async with session.begin():
                    (await session.get(m.Timetable, timetable_id)).last_validation = report_to_json(rep)
            raise Unprocessable(f"Cannot approve: {len(rep.violations)} hard-constraint violation(s) found.", rep)
        async with self._sf() as session:
            try:
                async with session.begin():
                    # demote the previous published version first (partial unique index allows one APPROVED)
                    await session.execute(update(m.Timetable).where(m.Timetable.status == TS.APPROVED.value)
                                          .values(status=TS.SUPERSEDED.value))
                    row = await session.get(m.Timetable, timetable_id)
                    if row.status != TS.DRAFT.value:
                        raise Conflict("Timetable changed while approving; retry.")
                    row.status = TS.APPROVED.value
                    row.approved_by = approver
                    row.approved_at = _now()
                    row.last_validation = report_to_json(rep)
            except IntegrityError:
                raise Conflict("Another approval happened concurrently; retry.")
        return await self.get(timetable_id)

    async def edit_entry(self, timetable_id: int, entry_id: int, *, teacher_id: Optional[int],
                         day: Optional[int], period: Optional[int]) -> m.TimetableEntry:
        """Manual edit of a single (non-double) lesson in a DRAFT.  The edit is stored even if it
        creates violations (so the principal can see them via /validate); approval is what is gated."""
        try:
            return await self._edit_entry(timetable_id, entry_id, teacher_id, day, period)
        except IntegrityError:
            raise Unprocessable("Edit references a teacher that does not exist.")

    async def _edit_entry(self, timetable_id, entry_id, teacher_id, day, period) -> m.TimetableEntry:
        async with self._sf() as session:
            async with session.begin():
                tt = await session.get(m.Timetable, timetable_id)
                if tt is None:
                    raise NotFound(f"Timetable {timetable_id} not found")
                if tt.status != TS.DRAFT.value:
                    raise Unprocessable(f"Only DRAFT timetables can be edited (this one is {tt.status}). "
                                        f"Regenerate to get a new editable version.")
                e = await session.get(m.TimetableEntry, entry_id)
                if e is None or e.timetable_id != timetable_id:
                    raise NotFound(f"Entry {entry_id} not found in timetable {timetable_id}")
                if e.block_key is not None:
                    raise Unprocessable("This lesson is part of a double period; edit of double blocks is not "
                                        "supported - regenerate instead.")
                if teacher_id is not None:
                    e.teacher_id = teacher_id
                if day is not None:
                    e.day = day
                if period is not None:
                    e.period = period
                e.manually_edited = True
                tt.last_validation = None
            return e
