"""Generation workflow support: pre-generation review, timetable history, validated move/swap, PDF export, dashboard overview.

Additive to the existing `/timetables` API (generate, validate, approve, class/teacher views are unchanged and reused).

* /generation/preflight   what would be generated and whether it can be - computed from the SAME data the solver loads,
                          with the solver's own `precheck` as the source of blocking errors.
* /timetable-history      every stored version with who created/approved it (from the stored rows; no audit table exists).
* /timetables/{id}/entries/{entry}/move and /entries/swap
                          DRAFT-only edits that are applied only if the independent validator finds NO violation afterwards.
* /timetables/{id}/export/class.pdf, /teacher.pdf   rendered from stored entries.
* /dashboard/overview     additive dashboard facts.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..accounts.models import User
from ..auth import get_session, require_principal
from ..scheduling import diagnostics, models as m, pdf_export, views
from ..scheduling.data_loader import ConfigurationError, load_problem
from ..scheduling.domain import EntryRecord
from ..scheduling.models import TimetableStatus as TS
from ..scheduling.timetable_service import NotFound, TimetableService, report_to_json
from ..scheduling.scoping import GenerationScope, ScopeError, apply_scope
from ..scheduling.validator import validate_timetable

router = APIRouter(prefix="/api/v1", tags=["generation"], dependencies=[Depends(require_principal)])
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _svc(request: Request) -> TimetableService:
    return request.app.state.timetable_service


# =============================================================================================== pre-generation review
class PreflightIssue(BaseModel):
    level: str  # "error" blocks generation; "warning" does not
    code: str
    message: str


class PreflightSection(BaseModel):
    section_id: int
    section_name: str
    grade: int
    required_periods: int
    capacity: int
    subjects: int
    free_periods: int


class PreflightTeacher(BaseModel):
    teacher_id: int
    teacher_name: str
    subject_id: Optional[int] = None
    subject_name: str
    sections: List[str]
    assigned_demand: int          # periods/week the assigned sections need of this teacher's subject
    weekly_capacity: int          # what availability + daily/weekly limits allow
    max_weekly_periods: int
    unavailable_slots: int
    over_capacity: bool


class PreflightOut(BaseModel):
    can_generate: bool
    generation_in_progress: bool
    configured: bool
    academic_year: Optional[str] = None
    working_days: List[int] = []
    working_day_names: List[str] = []
    periods: List[Dict[str, object]] = []
    teaching_periods_per_day: int = 0
    total_required_lessons: int = 0
    total_available_slots: int = 0
    sections: List[PreflightSection] = []
    teachers: List[PreflightTeacher] = []
    issues: List[PreflightIssue] = []
    baseline: Optional[Dict[str, object]] = None   # the version a class-wise generation keeps the other classes from
    checked_by: str = "diagnostics.precheck (necessary conditions only: no errors does not prove a schedule exists)"


async def _approved_baseline(session: AsyncSession):
    base = await TimetableService.baseline_timetable(session)
    if base is None:
        return []
    rows = (await session.execute(select(m.TimetableEntry).where(m.TimetableEntry.timetable_id == base.id))).scalars().all()
    return TimetableService.to_records(rows)


@router.get("/generation/preflight", response_model=PreflightOut)
async def preflight(session: AsyncSession = Depends(get_session),
                    section_ids: Optional[List[int]] = Query(None, description="Review generation for only these sections"),
                    subject_ids: Optional[List[int]] = Query(None),
                    teacher_ids: Optional[List[int]] = Query(None)):
    running = (await session.execute(select(m.Timetable.id).where(m.Timetable.status == TS.GENERATING.value))).first() is not None
    try:
        problem = await load_problem(session)
    except ConfigurationError as e:
        return PreflightOut(can_generate=False, generation_in_progress=running, configured=False,
                            issues=[PreflightIssue(level="error", code="NOT_CONFIGURED", message=str(e))])
    scope_issue: Optional[PreflightIssue] = None
    base_tt = await TimetableService.baseline_timetable(session)
    baseline_info = {"id": base_tt.id, "version": base_tt.version, "status": base_tt.status} if base_tt else None
    if section_ids is not None:
        try:
            baseline = await _approved_baseline(session)
            problem = apply_scope(problem, GenerationScope(frozenset(section_ids), frozenset(subject_ids) if subject_ids is not None else None, frozenset(teacher_ids) if teacher_ids is not None else None), baseline).problem
        except ScopeError as e:
            scope_issue = PreflightIssue(level="error", code="BAD_SCOPE", message=str(e))
    year = (await session.execute(select(m.AcademicYear.name).where(m.AcademicYear.is_current.is_(True)))).scalar_one_or_none()
    teaching = problem.teaching_periods
    capacity = len(problem.days) * len(teaching)
    subjects = problem.subject_map()
    grade_of = {s.id: s.grade for s in (await session.execute(select(m.SchoolClass))).scalars()}

    issues: List[PreflightIssue] = []
    if year is None:
        issues.append(PreflightIssue(level="error", code="NO_CURRENT_YEAR", message="No academic year is marked as current, so no section can be scheduled."))
    if not problem.sections:
        issues.append(PreflightIssue(level="error", code="NO_SECTIONS", message="There are no active sections in active classes of the current academic year."))
    if scope_issue:
        issues.append(scope_issue)
    if running:
        issues.append(PreflightIssue(level="error", code="GENERATION_RUNNING", message="A timetable generation is already in progress."))
    for i in diagnostics.precheck(problem):
        issues.append(PreflightIssue(level=i.severity, code=i.code, message=i.message))

    req_by_section: Dict[int, int] = {}
    subj_by_section: Dict[int, int] = {}
    for r in problem.requirements:
        req_by_section[r.section_id] = req_by_section.get(r.section_id, 0) + r.weekly_periods
        subj_by_section[r.section_id] = subj_by_section.get(r.section_id, 0) + 1
    sections = []
    for s in problem.sections:
        req = req_by_section.get(s.id, 0)
        if req == 0:
            issues.append(PreflightIssue(level="warning", code="SECTION_NO_REQUIREMENTS",
                                         message=f"Section {s.name} has no weekly subject requirements, so it will get an empty timetable."))
        sections.append(PreflightSection(section_id=s.id, section_name=s.name, grade=grade_of.get(s.id, 0), required_periods=req,
                                         capacity=capacity, subjects=subj_by_section.get(s.id, 0), free_periods=capacity - req))
    teachers = []
    section_names = problem.section_map()
    for t in problem.teachers:
        demand = sum(r.weekly_periods for r in problem.requirements if r.subject_id == t.subject_id and r.section_id in t.eligible_sections)
        cap = diagnostics.teacher_weekly_capacity(problem, t)
        over = demand > cap
        teachers.append(PreflightTeacher(
            teacher_id=t.id, teacher_name=t.name, subject_id=t.subject_id, subject_name=subjects[t.subject_id].name if t.subject_id in subjects else "?",
            sections=sorted(section_names[x].name for x in t.eligible_sections if x in section_names), assigned_demand=demand,
            weekly_capacity=cap, max_weekly_periods=t.max_weekly, unavailable_slots=len(t.unavailable), over_capacity=over))
        if not t.eligible_sections:
            issues.append(PreflightIssue(level="warning", code="TEACHER_NOT_ASSIGNED", message=f"Teacher {t.name} is not assigned to any section."))
        elif over:
            issues.append(PreflightIssue(level="error", code="TEACHER_OVER_CAPACITY",
                                         message=f"Teacher {t.name} is assigned sections needing {demand} periods/week but can teach at most {cap} (availability and limits)."))
    ok = not any(i.level == "error" for i in issues)
    return PreflightOut(
        can_generate=ok, generation_in_progress=running, configured=True, academic_year=year, working_days=list(problem.days),
        working_day_names=[DAY_NAMES[d] for d in problem.days],
        periods=[{"number": p.number, "kind": p.kind.value, "label": p.label, "start": p.start, "end": p.end} for p in problem.periods],
        teaching_periods_per_day=len(teaching), total_required_lessons=sum(req_by_section.values()),
        total_available_slots=capacity * len(problem.sections), sections=sections, teachers=teachers, issues=issues, baseline=baseline_info)


# =============================================================================================== history
class HistoryItem(BaseModel):
    id: int
    version: int
    status: str
    solver_status: Optional[str] = None
    is_proven_optimal: bool = False
    message: Optional[str] = None
    entries: int
    is_valid: Optional[bool] = None       # from the last stored validation; None = not validated yet
    created_at: Optional[str] = None
    created_by_email: Optional[str] = None
    approved_at: Optional[str] = None
    approved_by_email: Optional[str] = None


async def _emails(session: AsyncSession) -> Dict[str, str]:
    return {str(u.id): u.email for u in (await session.execute(select(User))).scalars()}


@router.get("/timetable-history", response_model=List[HistoryItem])
async def history(session: AsyncSession = Depends(get_session)):
    emails = await _emails(session)
    counts = dict((await session.execute(select(m.TimetableEntry.timetable_id, func.count()).group_by(m.TimetableEntry.timetable_id))).all())
    out = []
    for tt in (await session.execute(select(m.Timetable).order_by(m.Timetable.id.desc()))).scalars():
        lv = tt.last_validation or {}
        out.append(HistoryItem(
            id=tt.id, version=tt.version, status=tt.status, solver_status=tt.solver_status, is_proven_optimal=tt.solver_status == "OPTIMAL",
            message=tt.message, entries=counts.get(tt.id, 0), is_valid=lv.get("is_valid") if lv else None,
            created_at=tt.created_at.isoformat() if tt.created_at else None, created_by_email=emails.get(tt.created_by or ""),
            approved_at=tt.approved_at.isoformat() if tt.approved_at else None, approved_by_email=emails.get(tt.approved_by or "")))
    return out


# =============================================================================================== dashboard
class Activity(BaseModel):
    at: Optional[str]
    kind: str
    text: str
    timetable_id: int


class TimetableBrief(BaseModel):
    id: int
    version: int
    status: str
    solver_status: Optional[str] = None
    is_valid: Optional[bool] = None
    at: Optional[str] = None
    by_email: Optional[str] = None


class OverviewOut(BaseModel):
    school_name: str = "ABC High School"
    academic_year: Optional[str] = None
    sections_total: int
    classes_total: int
    periods_per_day: Optional[int] = None
    working_days: int
    structure_configured: bool
    generation_in_progress: bool
    latest: Optional[TimetableBrief] = None
    approved: Optional[TimetableBrief] = None
    recent_activity: List[Activity] = []


@router.get("/dashboard/overview", response_model=OverviewOut)
async def overview(session: AsyncSession = Depends(get_session)):
    emails = await _emails(session)
    year = (await session.execute(select(m.AcademicYear).where(m.AcademicYear.is_current.is_(True)))).scalar_one_or_none()
    sections = (await session.execute(
        select(func.count()).select_from(m.SchoolClass).join(m.GradeClass, m.GradeClass.id == m.SchoolClass.class_id)
        .join(m.AcademicYear, m.AcademicYear.id == m.GradeClass.academic_year_id)
        .where(m.SchoolClass.active.is_(True), m.GradeClass.active.is_(True), m.AcademicYear.is_current.is_(True)))).scalar_one()
    classes = (await session.execute(
        select(func.count()).select_from(m.GradeClass).join(m.AcademicYear, m.AcademicYear.id == m.GradeClass.academic_year_id)
        .where(m.GradeClass.active.is_(True), m.AcademicYear.is_current.is_(True)))).scalar_one()
    settings = await session.get(m.SchoolSettings, 1)
    teaching = (await session.execute(select(func.count()).select_from(m.PeriodSlot).where(m.PeriodSlot.kind == "TEACHING"))).scalar_one()
    tts = (await session.execute(select(m.Timetable).order_by(m.Timetable.id.desc()))).scalars().all()

    def brief(tt, approved=False):
        if tt is None:
            return None
        lv = tt.last_validation or {}
        when = tt.approved_at if approved else tt.created_at
        return TimetableBrief(id=tt.id, version=tt.version, status=tt.status, solver_status=tt.solver_status,
                              is_valid=lv.get("is_valid") if lv else None, at=when.isoformat() if when else None,
                              by_email=emails.get((tt.approved_by if approved else tt.created_by) or ""))

    events: List[Activity] = []
    for tt in tts:
        events.append(Activity(at=tt.created_at.isoformat() if tt.created_at else None, kind="generated", timetable_id=tt.id,
                               text=f"Version {tt.version} generated: {tt.status.lower()}"
                                    + (f" (solver {tt.solver_status})" if tt.solver_status else "")))
        if tt.approved_at:
            events.append(Activity(at=tt.approved_at.isoformat(), kind="approved", timetable_id=tt.id,
                                   text=f"Version {tt.version} approved by {emails.get(tt.approved_by or '', 'a principal')}"))
    events.sort(key=lambda e: e.at or "", reverse=True)
    return OverviewOut(
        academic_year=year.name if year else None, sections_total=sections, classes_total=classes, periods_per_day=teaching or None,
        working_days=len(settings.working_days) if settings else 0, structure_configured=bool(settings and teaching),
        generation_in_progress=any(t.status == TS.GENERATING.value for t in tts),
        latest=brief(tts[0]) if tts else None, approved=brief(next((t for t in tts if t.status == TS.APPROVED.value), None), approved=True),
        recent_activity=events[:8])


# =============================================================================================== validated move / swap
class MoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: int = Field(ge=0, le=6)
    period: int = Field(ge=1)


class SwapIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_id: int = Field(ge=1)
    other_entry_id: int = Field(ge=1)


class EditResult(BaseModel):
    timetable_id: int
    changed: List[Dict[str, int]]
    is_valid: bool
    entries_checked: int


async def _draft_entries(svc: TimetableService, timetable_id: int):
    try:
        tt = await svc.get(timetable_id)
    except NotFound as e:
        raise HTTPException(404, str(e))
    if tt.status != TS.DRAFT.value:
        raise HTTPException(422, f"Only a DRAFT timetable can be edited (this one is {tt.status}). Generate a new draft to make changes.")
    return await svc.entries(timetable_id)


async def _apply(svc: TimetableService, timetable_id: int, rows, moves: Dict[int, tuple]) -> EditResult:
    """moves: entry_id -> (day, period).  Persist only if the whole resulting timetable passes the validator."""
    by_id = {r.id: r for r in rows}
    for eid in moves:
        if eid not in by_id:
            raise HTTPException(404, f"Entry {eid} not found in timetable {timetable_id}")
        if by_id[eid].block_key is not None:
            raise HTTPException(422, "This lesson is part of a double period. Double blocks are one session and cannot be moved or swapped; generate a new draft instead.")
    problem = await svc.load_problem(await svc.get(timetable_id))
    proposed = [EntryRecord(section_id=r.section_id, subject_id=r.subject_id, teacher_id=r.teacher_id,
                            day=moves[r.id][0] if r.id in moves else r.day, period=moves[r.id][1] if r.id in moves else r.period,
                            block_key=r.block_key, id=r.id) for r in rows]
    rep = validate_timetable(problem, proposed)
    if not rep.is_valid:
        raise HTTPException(422, {"message": f"Rejected: this change would create {len(rep.violations)} hard-constraint violation(s). Nothing was changed.",
                                  "violations": [v.as_dict() for v in rep.violations[:50]], "violation_counts": rep.by_code()})
    async with svc._sf() as session:  # noqa: SLF001 - same package family; one transaction for the edit
        async with session.begin():
            tt = await session.get(m.Timetable, timetable_id)
            if tt is None or tt.status != TS.DRAFT.value:
                raise HTTPException(409, "The timetable changed while editing; reload and retry.")
            for eid, (day, period) in moves.items():
                e = await session.get(m.TimetableEntry, eid)
                e.day, e.period, e.manually_edited = day, period, True
            tt.last_validation = report_to_json(rep)
    return EditResult(timetable_id=timetable_id, is_valid=True, entries_checked=rep.entries_checked,
                      changed=[{"entry_id": eid, "day": d, "period": p} for eid, (d, p) in moves.items()])


@router.post("/timetables/{timetable_id}/entries/swap", response_model=EditResult)
async def swap_entries(timetable_id: int, body: SwapIn, request: Request):
    """Exchange the slots of two single lessons of the SAME section."""
    svc = _svc(request)
    rows = await _draft_entries(svc, timetable_id)
    by_id = {r.id: r for r in rows}
    a, b = by_id.get(body.entry_id), by_id.get(body.other_entry_id)
    if a is None or b is None:
        raise HTTPException(404, "Both entries must exist in this timetable")
    if a.id == b.id:
        raise HTTPException(422, "Choose two different lessons to swap")
    if a.section_id != b.section_id:
        raise HTTPException(422, "Only two lessons of the same section can be swapped")
    return await _apply(svc, timetable_id, rows, {a.id: (b.day, b.period), b.id: (a.day, a.period)})


@router.post("/timetables/{timetable_id}/entries/{entry_id}/move", response_model=EditResult)
async def move_entry(timetable_id: int, entry_id: int, body: MoveIn, request: Request):
    """Move one single lesson to an empty slot of its section (swap with a lesson using /entries/swap)."""
    svc = _svc(request)
    rows = await _draft_entries(svc, timetable_id)
    e = next((r for r in rows if r.id == entry_id), None)
    if e is None:
        raise HTTPException(404, f"Entry {entry_id} not found in timetable {timetable_id}")
    if (body.day, body.period) == (e.day, e.period):
        raise HTTPException(422, "The lesson is already in that slot")
    if any(r.section_id == e.section_id and r.day == body.day and r.period == body.period for r in rows):
        raise HTTPException(422, "That slot is not empty for this section: use swap to exchange two lessons")
    return await _apply(svc, timetable_id, rows, {e.id: (body.day, body.period)})


# =============================================================================================== PDF export
async def _published(svc: TimetableService, timetable_id: int):
    try:
        tt = await svc.get(timetable_id)
    except NotFound as e:
        raise HTTPException(404, str(e))
    if tt.status in (TS.GENERATING.value, TS.FAILED.value, TS.INFEASIBLE.value):
        raise HTTPException(409, f"Timetable {timetable_id} is {tt.status}; there is no schedule to export.")
    return tt, await svc.load_problem(tt), svc.to_records(await svc.entries(timetable_id))


def _pdf(data: bytes, name: str) -> Response:
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/timetables/{timetable_id}/export/class.pdf")
async def export_class(timetable_id: int, request: Request, section_id: Optional[int] = Query(None, ge=1)):
    """One section (section_id given) or the whole school (omitted): one landscape page per section."""
    tt, problem, records = await _published(_svc(request), timetable_id)
    view = views.class_view(problem, timetable_id, records)
    grids = [g for g in view.sections if section_id is None or g.owner_id == section_id]
    if section_id is not None and not grids:
        raise HTTPException(404, f"Section {section_id} is not part of this timetable")
    label = f"Version {tt.version} ({tt.status.title()})"
    name = f"timetable-v{tt.version}-{grids[0].owner_name if section_id is not None else 'whole-school'}.pdf"
    return _pdf(pdf_export.render(grids, view.days, title="Class timetable", subtitle=label, kind="class"), name)


@router.get("/timetables/{timetable_id}/export/teacher.pdf")
async def export_teacher(timetable_id: int, request: Request, teacher_id: Optional[int] = Query(None, ge=1)):
    tt, problem, records = await _published(_svc(request), timetable_id)
    view = views.teacher_view(problem, timetable_id, records)
    grids = [g for g in view.teachers if teacher_id is None or g.owner_id == teacher_id]
    if teacher_id is not None and not grids:
        raise HTTPException(404, f"Teacher {teacher_id} is not part of this timetable")
    label = f"Version {tt.version} ({tt.status.title()})"
    name = f"timetable-v{tt.version}-{grids[0].owner_name if teacher_id is not None else 'all-teachers'}.pdf"
    return _pdf(pdf_export.render(grids, view.days, title="Teacher timetable", subtitle=label, kind="teacher"), name)
