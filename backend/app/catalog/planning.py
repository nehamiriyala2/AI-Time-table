"""Teacher assignments, teacher availability, weekly subject requirements and the school's schedule structure.

Everything here is persisted in the tables the solver already reads (`teacher_section_eligibility`,
`teacher_unavailability` + the limits on `teachers`, `section_subject_requirements`, `school_settings`,
`period_slots`), so what the principal configures IS the timetable input - there is no parallel copy.

Validation is deliberately strict: an impossible configuration is rejected (HTTP 422/409) rather than stored and
left for the solver to fail on.  Anything that is merely risky is returned as a non-blocking `issues` entry.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_session, require_principal
from ..scheduling import models as m

router = APIRouter(prefix="/api/v1", tags=["planning"], dependencies=[Depends(require_principal)])

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SESSION_TYPES = ("REGULAR", "LAB", "PRACTICAL", "ACTIVITY")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _conflict(msg: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, msg)


def _bad(msg: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, msg)


async def _commit(session: AsyncSession, msg: str) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise _conflict(msg)


# =====================================================================================================
# Schedule structure (working days + bell schedule)
# =====================================================================================================
@dataclass
class Structure:
    configured: bool
    days: List[int] = field(default_factory=list)
    periods: List[m.PeriodSlot] = field(default_factory=list)
    single_teacher: bool = True

    @property
    def teaching(self) -> List[int]:
        return [p.number for p in self.periods if p.kind == "TEACHING"]

    @property
    def weekly_capacity(self) -> int:
        """Teaching slots one section has in a week."""
        return len(self.days) * len(self.teaching)

    @property
    def double_capacity(self) -> int:
        """Most double (two-adjacent-period) blocks one section can hold in a week, one day's runs summed."""
        t, runs, run = set(self.teaching), 0, 0
        for n in sorted(t):
            run = run + 1 if (n - 1) in t else 1
            runs += 1 if run % 2 == 0 else 0
        return len(self.days) * runs


async def load_structure(session: AsyncSession) -> Structure:
    settings = await session.get(m.SchoolSettings, 1)
    periods = list((await session.execute(select(m.PeriodSlot).order_by(m.PeriodSlot.number))).scalars().all())
    teaching = [p for p in periods if p.kind == "TEACHING"]
    if settings is None or not settings.working_days or not teaching:
        return Structure(configured=False, days=sorted(set(settings.working_days)) if settings and settings.working_days else [],
                         periods=periods, single_teacher=settings.single_teacher_per_section_subject if settings else True)
    return Structure(True, sorted(set(settings.working_days)), periods, settings.single_teacher_per_section_subject)


def _need_structure(st: Structure) -> None:
    if not st.configured:
        raise _conflict("The school's working days and period timings are not configured yet; "
                        "set them (PUT /api/v1/school-settings and /api/v1/period-slots) before this step")


class PeriodOut(BaseModel):
    number: int
    kind: str
    label: str
    start_time: Optional[str] = None
    end_time: Optional[str] = None


class StructureOut(BaseModel):
    configured: bool
    working_days: List[int]
    working_day_names: List[str]
    periods: List[PeriodOut]
    teaching_periods_per_day: int
    weekly_capacity: int
    double_capacity: int
    single_teacher_per_section_subject: bool


def _structure_out(st: Structure) -> StructureOut:
    return StructureOut(configured=st.configured, working_days=st.days, working_day_names=[DAY_NAMES[d] for d in st.days],
                        periods=[PeriodOut(number=p.number, kind=p.kind, label=p.label, start_time=p.start_time, end_time=p.end_time)
                                 for p in st.periods],
                        teaching_periods_per_day=len(st.teaching), weekly_capacity=st.weekly_capacity if st.configured else 0,
                        double_capacity=st.double_capacity if st.configured else 0,
                        single_teacher_per_section_subject=st.single_teacher)


@router.get("/schedule-structure", response_model=StructureOut)
async def get_schedule_structure(session: AsyncSession = Depends(get_session)):
    """Read-only view of what the solver will use. Nothing is defaulted: unconfigured shows `configured: false`."""
    return _structure_out(await load_structure(session))


class SchoolSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    working_days: List[int] = Field(min_length=1, max_length=7)
    single_teacher_per_section_subject: bool = True

    @field_validator("working_days")
    @classmethod
    def _days(cls, v):
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("working_days must be 0 (Monday) .. 6 (Sunday)")
        if len(set(v)) != len(v):
            raise ValueError("working_days must not repeat a day")
        return sorted(v)


async def _has_history(session: AsyncSession) -> bool:
    return (await session.execute(select(m.TimetableEntry.id).limit(1))).first() is not None


@router.put("/school-settings", response_model=StructureOut)
async def put_school_settings(body: SchoolSettingsIn, session: AsyncSession = Depends(get_session)):
    row = await session.get(m.SchoolSettings, 1)
    if row is not None and await _has_history(session) and sorted(set(row.working_days)) != body.working_days:
        raise _conflict("Timetables already exist, so the working days cannot change (it would reinterpret them)")
    if row is None:
        row = m.SchoolSettings(id=1)
        session.add(row)
    row.working_days = body.working_days
    row.single_teacher_per_section_subject = body.single_teacher_per_section_subject
    await _commit(session, "School settings could not be saved")
    return _structure_out(await load_structure(session))


class PeriodSlotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: int = Field(ge=1, le=30)
    kind: str
    label: str = Field("", max_length=40)
    start_time: Optional[str] = None
    end_time: Optional[str] = None

    @field_validator("kind")
    @classmethod
    def _k(cls, v):
        v = v.upper()
        if v not in ("TEACHING", "BREAK", "LUNCH"):
            raise ValueError("kind must be TEACHING, BREAK or LUNCH")
        return v

    @field_validator("start_time", "end_time")
    @classmethod
    def _t(cls, v):
        if v is not None and not _TIME_RE.match(v):
            raise ValueError("times must be HH:MM (24-hour)")
        return v


class PeriodSlotsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slots: List[PeriodSlotIn] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _shape(self):
        nums = [s.number for s in self.slots]
        if sorted(nums) != list(range(1, len(nums) + 1)):
            raise ValueError("period numbers must be 1..N with no gaps or repeats")
        if not any(s.kind == "TEACHING" for s in self.slots):
            raise ValueError("at least one slot must be a TEACHING period")
        prev_end = None
        for s in sorted(self.slots, key=lambda x: x.number):
            if (s.start_time is None) != (s.end_time is None):
                raise ValueError(f"slot {s.number}: give both start_time and end_time, or neither")
            if s.start_time:
                if s.end_time <= s.start_time:
                    raise ValueError(f"slot {s.number}: end_time must be after start_time")
                if prev_end and s.start_time < prev_end:
                    raise ValueError(f"slot {s.number} starts before the previous slot ends")
                prev_end = s.end_time
        return self


@router.put("/period-slots", response_model=StructureOut)
async def put_period_slots(body: PeriodSlotsIn, session: AsyncSession = Depends(get_session)):
    """Replace the bell schedule. Once timetables exist only labels/times may change, not numbers or kinds."""
    current = list((await session.execute(select(m.PeriodSlot).order_by(m.PeriodSlot.number))).scalars().all())
    if current and await _has_history(session):
        old = [(p.number, p.kind) for p in current]
        new = [(s.number, s.kind) for s in sorted(body.slots, key=lambda x: x.number)]
        if old != new:
            raise _conflict("Timetables already exist, so period numbers and kinds cannot change; only labels and times can")
    await session.execute(delete(m.PeriodSlot))
    for s in body.slots:
        session.add(m.PeriodSlot(number=s.number, kind=s.kind, label=s.label or (f"Period {s.number}" if s.kind == "TEACHING" else s.kind.title()),
                                 start_time=s.start_time, end_time=s.end_time))
    await _commit(session, "Period slots could not be saved")
    return _structure_out(await load_structure(session))


# =====================================================================================================
# Teacher assignments (teacher -> sections, for the teacher's primary subject)
# =====================================================================================================
class AssignmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    teacher_id: int = Field(ge=1)
    section_id: int = Field(ge=1)
    subject_id: Optional[int] = Field(None, ge=1, description="optional: must equal the teacher's primary subject")
    active: bool = True


class AssignmentBulkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    teacher_id: int = Field(ge=1)
    section_ids: List[int] = Field(min_length=1, max_length=200)
    subject_id: Optional[int] = Field(None, ge=1)

    @field_validator("section_ids")
    @classmethod
    def _unique(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("section_ids must not repeat a section")
        if any(i < 1 for i in v):
            raise ValueError("section_ids must be positive")
        return v


class AssignmentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section_id: Optional[int] = Field(None, ge=1)
    active: Optional[bool] = None


class AssignmentOut(BaseModel):
    id: int
    teacher_id: int
    teacher_name: str
    teacher_active: bool
    subject_id: int
    subject_name: str
    subject_active: bool
    section_id: int
    section_name: str
    section_active: bool
    grade: int
    academic_year_name: str
    active: bool
    #: periods/week the section needs of this teacher's subject (null = no weekly requirement configured yet)
    required_periods: Optional[int] = None


class BulkAssignOut(BaseModel):
    created: List[AssignmentOut]
    already_assigned: List[int]  # section ids that already had an assignment (left untouched)


async def _assignment_outs(session: AsyncSession, ids: Optional[Sequence[int]] = None, **flt) -> List[AssignmentOut]:
    A, T, S, C, Y = m.TeacherSectionEligibility, m.Teacher, m.Subject, m.SchoolClass, m.AcademicYear
    stmt = (select(A, T, S, C, Y.name, m.SectionSubjectRequirement.weekly_periods)
            .join(T, T.id == A.teacher_id).join(S, S.id == T.primary_subject_id).join(C, C.id == A.section_id)
            .join(Y, Y.id == C.academic_year_id)
            .outerjoin(m.SectionSubjectRequirement, (m.SectionSubjectRequirement.section_id == A.section_id)
                       & (m.SectionSubjectRequirement.subject_id == T.primary_subject_id))
            .order_by(T.name, C.grade, C.section))
    if ids is not None:
        stmt = stmt.where(A.id.in_(list(ids)))
    if flt.get("teacher_id") is not None:
        stmt = stmt.where(A.teacher_id == flt["teacher_id"])
    if flt.get("section_id") is not None:
        stmt = stmt.where(A.section_id == flt["section_id"])
    if flt.get("subject_id") is not None:
        stmt = stmt.where(T.primary_subject_id == flt["subject_id"])
    if flt.get("active") is not None:
        stmt = stmt.where(A.active.is_(flt["active"]))
    if flt.get("grade") is not None:
        stmt = stmt.where(C.grade == flt["grade"])
    if flt.get("q"):
        needle = flt["q"].strip().lower()
        from sqlalchemy import String, cast
        stmt = stmt.where(func.lower(T.name).contains(needle, autoescape=True)
                          | func.lower(cast(C.grade, String) + C.section).contains(needle, autoescape=True)
                          | func.lower(S.name).contains(needle, autoescape=True))
    rows = (await session.execute(stmt)).all()
    return [AssignmentOut(id=a.id, teacher_id=t.id, teacher_name=t.name, teacher_active=t.active, subject_id=s.id,
                          subject_name=s.name, subject_active=s.active, section_id=c.id, section_name=c.name,
                          section_active=c.active, grade=c.grade, academic_year_name=year, active=a.active, required_periods=req)
            for a, t, s, c, year, req in rows]


async def _check_assignable(session: AsyncSession, teacher_id: int, section_id: int, subject_id: Optional[int]):
    """Teacher, their primary subject and the section must all exist and be active; subject must match."""
    t = await session.get(m.Teacher, teacher_id)
    if t is None:
        raise _bad(f"teacher_id {teacher_id} does not exist")
    if not t.active:
        raise _bad(f"Teacher '{t.name}' is inactive and cannot be assigned")
    subj = await session.get(m.Subject, t.primary_subject_id)
    if subj is None or not subj.active:
        raise _bad(f"Teacher '{t.name}' teaches '{subj.name if subj else '?'}', which is inactive; reactivate it or change the teacher's subject")
    if subject_id is not None and subject_id != t.primary_subject_id:
        asked = await session.get(m.Subject, subject_id)
        raise _bad(f"Teacher '{t.name}' teaches '{subj.name}', not '{asked.name if asked else subject_id}'. "
                   "A teacher can only be assigned for their primary subject")
    sec = await session.get(m.SchoolClass, section_id)
    if sec is None:
        raise _bad(f"section_id {section_id} does not exist")
    if not sec.active:
        raise _bad(f"Section {sec.name} is inactive and cannot receive new assignments")
    return t, subj, sec


async def _find_assignment(session: AsyncSession, teacher_id: int, section_id: int, exclude_id: Optional[int] = None):
    stmt = select(m.TeacherSectionEligibility).where(m.TeacherSectionEligibility.teacher_id == teacher_id,
                                                      m.TeacherSectionEligibility.section_id == section_id)
    if exclude_id is not None:
        stmt = stmt.where(m.TeacherSectionEligibility.id != exclude_id)
    return (await session.execute(stmt)).scalars().first()


@router.get("/teacher-assignments", response_model=List[AssignmentOut])
async def list_assignments(teacher_id: Optional[int] = Query(None, ge=1), section_id: Optional[int] = Query(None, ge=1),
                           subject_id: Optional[int] = Query(None, ge=1), grade: Optional[int] = Query(None),
                           active: Optional[bool] = Query(None), q: Optional[str] = Query(None, max_length=60),
                           session: AsyncSession = Depends(get_session)):
    return await _assignment_outs(session, teacher_id=teacher_id, section_id=section_id, subject_id=subject_id,
                                  grade=grade, active=active, q=q)


class TeacherWorkload(BaseModel):
    teacher_id: int
    teacher_name: str
    teacher_active: bool
    subject_id: int
    subject_name: str
    max_daily_periods: int
    max_weekly_periods: int
    max_consecutive_periods: Optional[int] = None
    assigned_sections: List[str]
    assigned_section_count: int
    #: periods/week the assigned sections need of this teacher's subject (sections without a requirement count 0)
    required_weekly_periods: int
    sections_without_requirement: List[str]
    utilisation_percent: Optional[int] = None  # required / max_weekly
    overloaded: bool


@router.get("/teacher-assignments/workload", response_model=List[TeacherWorkload])
async def teacher_workload(active_only: bool = Query(True), session: AsyncSession = Depends(get_session)):
    """One row per teacher: assigned sections and the weekly load those assignments imply."""
    tq = select(m.Teacher, m.Subject.name).join(m.Subject, m.Subject.id == m.Teacher.primary_subject_id).order_by(m.Teacher.name)
    if active_only:
        tq = tq.where(m.Teacher.active.is_(True))
    teachers = (await session.execute(tq)).all()
    outs = await _assignment_outs(session, active=True)
    by_teacher: Dict[int, List[AssignmentOut]] = {}
    for a in outs:
        by_teacher.setdefault(a.teacher_id, []).append(a)
    result = []
    for t, subj_name in teachers:
        mine = by_teacher.get(t.id, [])
        need = sum(a.required_periods or 0 for a in mine)
        result.append(TeacherWorkload(
            teacher_id=t.id, teacher_name=t.name, teacher_active=t.active, subject_id=t.primary_subject_id, subject_name=subj_name,
            max_daily_periods=t.max_daily_periods, max_weekly_periods=t.max_weekly_periods,
            max_consecutive_periods=t.max_consecutive_periods, assigned_sections=[a.section_name for a in mine],
            assigned_section_count=len(mine), required_weekly_periods=need,
            sections_without_requirement=[a.section_name for a in mine if a.required_periods is None],
            utilisation_percent=round(100 * need / t.max_weekly_periods) if t.max_weekly_periods else None,
            overloaded=need > t.max_weekly_periods))
    return result


@router.get("/teacher-assignments/{assignment_id}", response_model=AssignmentOut)
async def get_assignment(assignment_id: int, session: AsyncSession = Depends(get_session)):
    out = await _assignment_outs(session, ids=[assignment_id])
    if not out:
        raise HTTPException(404, f"Assignment {assignment_id} not found")
    return out[0]


@router.post("/teacher-assignments", response_model=AssignmentOut, status_code=status.HTTP_201_CREATED)
async def create_assignment(body: AssignmentIn, session: AsyncSession = Depends(get_session)):
    t, _, sec = await _check_assignable(session, body.teacher_id, body.section_id, body.subject_id)
    dup = await _find_assignment(session, t.id, sec.id)
    if dup is not None:
        raise _conflict(f"{t.name} is already assigned to {sec.name}" + ("" if dup.active else " (inactive: reactivate it instead)"))
    a = m.TeacherSectionEligibility(teacher_id=t.id, section_id=sec.id, active=body.active)
    session.add(a)
    await _commit(session, f"{t.name} is already assigned to {sec.name}")
    return (await _assignment_outs(session, ids=[a.id]))[0]


@router.post("/teacher-assignments/bulk", response_model=BulkAssignOut, status_code=status.HTTP_201_CREATED)
async def create_assignments_bulk(body: AssignmentBulkIn, session: AsyncSession = Depends(get_session)):
    """Assign one teacher to several sections at once. All-or-nothing on validation; sections the teacher
    already has are skipped and reported, never duplicated."""
    created_ids, existing = [], []
    for sid in body.section_ids:
        t, _, sec = await _check_assignable(session, body.teacher_id, sid, body.subject_id)
        if await _find_assignment(session, t.id, sec.id) is not None:
            existing.append(sid)
            continue
        a = m.TeacherSectionEligibility(teacher_id=t.id, section_id=sec.id, active=True)
        session.add(a)
        await session.flush()
        created_ids.append(a.id)
    await _commit(session, "One of the assignments already exists")
    return BulkAssignOut(created=await _assignment_outs(session, ids=created_ids) if created_ids else [], already_assigned=existing)


@router.patch("/teacher-assignments/{assignment_id}", response_model=AssignmentOut)
async def update_assignment(assignment_id: int, body: AssignmentPatch, session: AsyncSession = Depends(get_session)):
    a = await session.get(m.TeacherSectionEligibility, assignment_id)
    if a is None:
        raise HTTPException(404, f"Assignment {assignment_id} not found")
    ch = body.model_dump(exclude_unset=True)
    if any(v is None for v in ch.values()):
        raise _bad("section_id and active cannot be null")
    new_section = ch.get("section_id", a.section_id)
    new_active = ch.get("active", a.active)
    if new_active and (new_section != a.section_id or not a.active):
        await _check_assignable(session, a.teacher_id, new_section, None)    # (re)activating or moving: must be valid now
    if new_section != a.section_id:
        dup = await _find_assignment(session, a.teacher_id, new_section, exclude_id=a.id)
        if dup is not None:
            sec = await session.get(m.SchoolClass, new_section)
            raise _conflict(f"This teacher is already assigned to {sec.name if sec else new_section}")
        if await session.get(m.SchoolClass, new_section) is None:
            raise _bad(f"section_id {new_section} does not exist")
    a.section_id, a.active = new_section, new_active
    await _commit(session, "This teacher is already assigned to that section")
    return (await _assignment_outs(session, ids=[a.id]))[0]


@router.delete("/teacher-assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(assignment_id: int, session: AsyncSession = Depends(get_session)):
    a = await session.get(m.TeacherSectionEligibility, assignment_id)
    if a is None:
        raise HTTPException(404, f"Assignment {assignment_id} not found")
    await session.delete(a)
    await _commit(session, "Assignment could not be deleted")


# =====================================================================================================
# Teacher availability + workload limits
# =====================================================================================================
class Cell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: int = Field(ge=0, le=6)
    period: int = Field(ge=1)


class LimitsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_daily_periods: int = Field(ge=0, le=12)
    max_weekly_periods: int = Field(ge=0, le=84)
    max_consecutive_periods: Optional[int] = Field(None, ge=1, le=12)

    @model_validator(mode="after")
    def _ok(self):
        if self.max_daily_periods > self.max_weekly_periods:
            raise ValueError("max_daily_periods cannot exceed max_weekly_periods")
        return self


class AvailabilityIn(BaseModel):
    """The grid, expressed as the cells the teacher is NOT available for (absent = available)."""
    model_config = ConfigDict(extra="forbid")
    unavailable: List[Cell] = Field(default_factory=list, max_length=500)
    limits: Optional[LimitsIn] = None


class Issue(BaseModel):
    level: str  # "error" | "warning"
    code: str
    message: str


class DayOut(BaseModel):
    day: int
    name: str
    available: Dict[str, bool]  # period number (string) -> available?


class AvailabilityOut(BaseModel):
    teacher_id: int
    teacher_name: str
    configured: bool
    working_days: List[int]
    periods: List[PeriodOut]  # teaching periods only: these are the grid's columns
    days: List[DayOut]
    limits: LimitsIn
    available_periods_per_week: int
    available_per_day: Dict[str, int]
    effective_weekly_capacity: int  # what the limits + availability allow together
    required_weekly_periods: int    # implied by this teacher's active assignments
    issues: List[Issue]


async def _availability(session: AsyncSession, t: m.Teacher) -> AvailabilityOut:
    st = await load_structure(session)
    rows = (await session.execute(select(m.TeacherUnavailability).where(m.TeacherUnavailability.teacher_id == t.id))).scalars().all()
    teaching = st.teaching
    blocked = set()
    for r in rows:
        for p in (teaching if r.period is None else [r.period]):
            blocked.add((r.day, p))
    days = [DayOut(day=d, name=DAY_NAMES[d], available={str(p): (d, p) not in blocked for p in teaching}) for d in st.days]
    per_day = {str(d.day): sum(d.available.values()) for d in days}
    week = sum(per_day.values())
    limits = LimitsIn.model_construct(max_daily_periods=t.max_daily_periods, max_weekly_periods=t.max_weekly_periods,
                                      max_consecutive_periods=t.max_consecutive_periods)
    eff = min(t.max_weekly_periods, sum(min(t.max_daily_periods, n) for n in per_day.values()))
    demand = sum(a.required_periods or 0 for a in await _assignment_outs(session, teacher_id=t.id, active=True))

    issues: List[Issue] = []
    if not st.configured:
        issues.append(Issue(level="error", code="STRUCTURE_NOT_CONFIGURED",
                            message="Working days and period timings are not configured, so there is no grid to fill in."))
    else:
        if t.max_weekly_periods > week:
            issues.append(Issue(level="warning", code="WEEKLY_LIMIT_ABOVE_AVAILABILITY",
                                message=f"Weekly limit {t.max_weekly_periods} is higher than the {week} periods this teacher is available."))
        best_day = max(per_day.values(), default=0)
        if t.max_daily_periods > best_day:
            issues.append(Issue(level="warning", code="DAILY_LIMIT_ABOVE_AVAILABILITY",
                                message=f"Daily limit {t.max_daily_periods} is higher than the most periods available on any day ({best_day})."))
        if demand > eff:
            issues.append(Issue(level="error", code="DEMAND_EXCEEDS_CAPACITY",
                                message=f"Assigned sections need {demand} periods/week but availability and limits allow at most {eff}. "
                                        "A timetable cannot be generated until this is resolved."))
        elif demand and demand > 0.9 * eff:
            issues.append(Issue(level="warning", code="DEMAND_NEAR_CAPACITY",
                                message=f"Assigned sections need {demand} of the {eff} periods/week this teacher can give; scheduling will be tight."))
    return AvailabilityOut(teacher_id=t.id, teacher_name=t.name, configured=st.configured, working_days=st.days,
                           periods=[PeriodOut(number=p.number, kind=p.kind, label=p.label, start_time=p.start_time, end_time=p.end_time)
                                    for p in st.periods if p.kind == "TEACHING"],
                           days=days, limits=limits, available_periods_per_week=week, available_per_day=per_day,
                           effective_weekly_capacity=eff, required_weekly_periods=demand, issues=issues)


async def _get_teacher(session: AsyncSession, teacher_id: int) -> m.Teacher:
    t = await session.get(m.Teacher, teacher_id)
    if t is None:
        raise HTTPException(404, f"Teacher {teacher_id} not found")
    return t


@router.get("/teachers/{teacher_id}/availability", response_model=AvailabilityOut)
async def get_availability(teacher_id: int, session: AsyncSession = Depends(get_session)):
    return await _availability(session, await _get_teacher(session, teacher_id))


@router.put("/teachers/{teacher_id}/availability", response_model=AvailabilityOut)
async def put_availability(teacher_id: int, body: AvailabilityIn, session: AsyncSession = Depends(get_session)):
    """Replace the teacher's whole grid (and optionally their workload limits) in one transaction."""
    t = await _get_teacher(session, teacher_id)
    st = await load_structure(session)
    _need_structure(st)
    teaching = set(st.teaching)
    seen = set()
    for c in body.unavailable:
        if c.day not in st.days:
            raise _bad(f"{DAY_NAMES[c.day]} is not a working day")
        if c.period not in teaching:
            raise _bad(f"Period {c.period} is not a teaching period (breaks and lunch are never scheduled)")
        if (c.day, c.period) in seen:
            raise _bad(f"{DAY_NAMES[c.day]} period {c.period} is listed twice")
        seen.add((c.day, c.period))
    await session.execute(delete(m.TeacherUnavailability).where(m.TeacherUnavailability.teacher_id == t.id))
    for d in st.days:
        cells = sorted(p for (dd, p) in seen if dd == d)
        if not cells:
            continue
        if set(cells) == teaching:
            session.add(m.TeacherUnavailability(teacher_id=t.id, day=d, period=None))   # whole day off
        else:
            session.add_all(m.TeacherUnavailability(teacher_id=t.id, day=d, period=p) for p in cells)
    if body.limits is not None:
        t.max_daily_periods = body.limits.max_daily_periods
        t.max_weekly_periods = body.limits.max_weekly_periods
        t.max_consecutive_periods = body.limits.max_consecutive_periods
    await _commit(session, "Availability could not be saved")
    await session.refresh(t)
    return await _availability(session, t)


# =====================================================================================================
# Weekly subject requirements (per section), incl. double / lab / practical sessions
# =====================================================================================================
class ReqItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_id: int = Field(ge=1)
    weekly_periods: int = Field(ge=1, le=60)
    double_blocks: int = Field(0, ge=0, le=30)
    session_type: str = "REGULAR"

    @field_validator("session_type")
    @classmethod
    def _st(cls, v):
        v = v.upper()
        if v not in SESSION_TYPES:
            raise ValueError(f"session_type must be one of {', '.join(SESSION_TYPES)}")
        return v


class ReqIn(ReqItem):
    section_id: int = Field(ge=1)


class ReqPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weekly_periods: Optional[int] = Field(None, ge=1, le=60)
    double_blocks: Optional[int] = Field(None, ge=0, le=30)
    session_type: Optional[str] = None

    @field_validator("session_type")
    @classmethod
    def _st(cls, v):
        if v is None:
            return v
        v = v.upper()
        if v not in SESSION_TYPES:
            raise ValueError(f"session_type must be one of {', '.join(SESSION_TYPES)}")
        return v


class ReqBulkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirements: List[ReqItem] = Field(max_length=60)


class ReqOut(BaseModel):
    id: int
    section_id: int
    section_name: str
    subject_id: int
    subject_name: str
    subject_code: str
    subject_active: bool
    weekly_periods: int
    double_blocks: int
    double_periods: int     # periods taken by the double blocks (2 per block)
    single_periods: int     # the rest
    session_type: str
    eligible_teachers: int  # active teachers assigned to this section for this subject


class SectionRequirements(BaseModel):
    section_id: int
    section_name: str
    capacity: int            # teaching slots in the section's week
    allocated: int
    remaining: int
    double_capacity: int
    doubles_allocated: int
    requirements: List[ReqOut]
    issues: List[Issue]


def _validate_item(st: Structure, item: ReqItem, subj: m.Subject, label: str) -> None:
    pre = f"{label}: " if label else ""
    if not subj.active:
        raise _bad(f"{pre}subject '{subj.name}' is inactive")
    if item.weekly_periods > st.weekly_capacity:
        raise _bad(f"{pre}{item.weekly_periods} periods/week exceeds the {st.weekly_capacity} teaching slots a section has in a week "
                   f"({len(st.days)} days x {len(st.teaching)} periods)")
    if item.double_blocks * 2 > item.weekly_periods:
        raise _bad(f"{pre}{item.double_blocks} double block(s) need {item.double_blocks * 2} periods, more than the {item.weekly_periods} weekly periods")
    if item.double_blocks and not st.double_capacity:
        raise _bad(f"{pre}double periods are impossible: no two teaching periods are adjacent (a break separates them all)")
    if item.double_blocks > st.double_capacity:
        raise _bad(f"{pre}{item.double_blocks} double blocks exceed the {st.double_capacity} a section's week can hold")
    if item.session_type in ("LAB", "PRACTICAL") and item.double_blocks < 1:
        raise _bad(f"{pre}a {item.session_type.lower()} session is a double period: set double_blocks to at least 1")


def _validate_total(st: Structure, items: Sequence[ReqItem], section_name: str) -> None:
    total = sum(i.weekly_periods for i in items)
    if total > st.weekly_capacity:
        raise _bad(f"Section {section_name}: the subjects add up to {total} periods/week but the week only has "
                   f"{st.weekly_capacity} teaching slots ({total - st.weekly_capacity} too many)")
    if sum(i.double_blocks for i in items) > st.double_capacity:
        raise _bad(f"Section {section_name}: {sum(i.double_blocks for i in items)} double blocks in total exceed the "
                   f"{st.double_capacity} a week can hold")


async def _req_outs(session: AsyncSession, **flt) -> List[ReqOut]:
    R, S, C = m.SectionSubjectRequirement, m.Subject, m.SchoolClass
    stmt = select(R, S, C).join(S, S.id == R.subject_id).join(C, C.id == R.section_id).order_by(C.grade, C.section, S.name)
    for col, key in ((R.section_id, "section_id"), (R.subject_id, "subject_id"), (C.grade, "grade"), (C.academic_year_id, "academic_year_id")):
        if flt.get(key) is not None:
            stmt = stmt.where(col == flt[key])
    if flt.get("ids") is not None:
        stmt = stmt.where(R.id.in_(flt["ids"]))
    rows = (await session.execute(stmt)).all()
    # active teachers assigned per (section, subject)
    A, T = m.TeacherSectionEligibility, m.Teacher
    cnt = {(sid, subj): n for sid, subj, n in (await session.execute(
        select(A.section_id, T.primary_subject_id, func.count()).join(T, T.id == A.teacher_id)
        .where(A.active.is_(True), T.active.is_(True)).group_by(A.section_id, T.primary_subject_id))).all()}
    return [ReqOut(id=r.id, section_id=c.id, section_name=c.name, subject_id=s.id, subject_name=s.name, subject_code=s.code,
                   subject_active=s.active, weekly_periods=r.weekly_periods, double_blocks=r.double_blocks,
                   double_periods=2 * r.double_blocks, single_periods=r.weekly_periods - 2 * r.double_blocks,
                   session_type=r.session_type, eligible_teachers=cnt.get((c.id, s.id), 0)) for r, s, c in rows]


async def _section_summary(session: AsyncSession, sec: m.SchoolClass) -> SectionRequirements:
    st = await load_structure(session)
    reqs = await _req_outs(session, section_id=sec.id)
    allocated = sum(r.weekly_periods for r in reqs)
    cap = st.weekly_capacity if st.configured else 0
    issues: List[Issue] = []
    if not st.configured:
        issues.append(Issue(level="error", code="STRUCTURE_NOT_CONFIGURED", message="Working days and periods are not configured; capacity is unknown."))
    elif allocated > cap:
        issues.append(Issue(level="error", code="OVER_CAPACITY", message=f"{allocated} periods allocated but only {cap} slots exist."))
    elif allocated < cap and reqs:
        issues.append(Issue(level="warning", code="FREE_PERIODS", message=f"{cap - allocated} of {cap} slots are not allocated to any subject; "
                                                                           "the generator leaves them empty."))
    for r in reqs:
        if r.eligible_teachers == 0:
            issues.append(Issue(level="error", code="NO_TEACHER", message=f"No active teacher is assigned to {r.section_name} for {r.subject_name}."))
        if not r.subject_active:
            issues.append(Issue(level="warning", code="SUBJECT_INACTIVE", message=f"{r.subject_name} is inactive and will not be scheduled."))
    return SectionRequirements(section_id=sec.id, section_name=sec.name, capacity=cap, allocated=allocated,
                               remaining=cap - allocated, double_capacity=st.double_capacity if st.configured else 0,
                               doubles_allocated=sum(r.double_blocks for r in reqs), requirements=reqs, issues=issues)


async def _get_section(session: AsyncSession, section_id: int) -> m.SchoolClass:
    s = await session.get(m.SchoolClass, section_id)
    if s is None:
        raise HTTPException(404, f"Section {section_id} not found")
    return s


async def _load_subjects(session: AsyncSession, ids: Sequence[int]) -> Dict[int, m.Subject]:
    found = {s.id: s for s in (await session.execute(select(m.Subject).where(m.Subject.id.in_(list(set(ids)))))).scalars()}
    missing = sorted(set(ids) - set(found))
    if missing:
        raise _bad(f"subject_id {missing[0]} does not exist")
    return found


class SectionOverview(BaseModel):
    section_id: int
    section_name: str
    grade: int
    academic_year_name: str
    active: bool
    subjects: int
    capacity: int
    allocated: int
    remaining: int
    subjects_without_teacher: int


@router.get("/requirements/overview", response_model=List[SectionOverview])
async def requirements_overview(academic_year_id: Optional[int] = Query(None, ge=1), grade: Optional[int] = Query(None),
                                session: AsyncSession = Depends(get_session)):
    """One row per section: how much of its week is allocated. Drives the section-wise allocation table."""
    st = await load_structure(session)
    stmt = (select(m.SchoolClass, m.AcademicYear.name).join(m.AcademicYear, m.AcademicYear.id == m.SchoolClass.academic_year_id)
            .order_by(m.SchoolClass.academic_year_id.desc(), m.SchoolClass.grade, m.SchoolClass.section))
    if academic_year_id is not None:
        stmt = stmt.where(m.SchoolClass.academic_year_id == academic_year_id)
    if grade is not None:
        stmt = stmt.where(m.SchoolClass.grade == grade)
    secs = (await session.execute(stmt)).all()
    reqs = await _req_outs(session, academic_year_id=academic_year_id, grade=grade)
    by_sec: Dict[int, List[ReqOut]] = {}
    for r in reqs:
        by_sec.setdefault(r.section_id, []).append(r)
    cap = st.weekly_capacity if st.configured else 0
    out = []
    for sec, year in secs:
        mine = by_sec.get(sec.id, [])
        alloc = sum(r.weekly_periods for r in mine)
        out.append(SectionOverview(section_id=sec.id, section_name=sec.name, grade=sec.grade, academic_year_name=year, active=sec.active,
                                   subjects=len(mine), capacity=cap, allocated=alloc, remaining=cap - alloc,
                                   subjects_without_teacher=sum(1 for r in mine if r.eligible_teachers == 0)))
    return out


@router.get("/requirements", response_model=List[ReqOut])
async def list_requirements(section_id: Optional[int] = Query(None, ge=1), subject_id: Optional[int] = Query(None, ge=1),
                            grade: Optional[int] = Query(None), academic_year_id: Optional[int] = Query(None, ge=1),
                            session: AsyncSession = Depends(get_session)):
    return await _req_outs(session, section_id=section_id, subject_id=subject_id, grade=grade, academic_year_id=academic_year_id)


@router.get("/requirements/{requirement_id}", response_model=ReqOut)
async def get_requirement(requirement_id: int, session: AsyncSession = Depends(get_session)):
    out = await _req_outs(session, ids=[requirement_id])
    if not out:
        raise HTTPException(404, f"Requirement {requirement_id} not found")
    return out[0]


async def _existing_items(session: AsyncSession, section_id: int, exclude_id: Optional[int] = None) -> List[ReqItem]:
    rows = (await session.execute(select(m.SectionSubjectRequirement).where(m.SectionSubjectRequirement.section_id == section_id))).scalars().all()
    return [ReqItem(subject_id=r.subject_id, weekly_periods=r.weekly_periods, double_blocks=r.double_blocks, session_type=r.session_type)
            for r in rows if r.id != exclude_id]


@router.post("/requirements", response_model=ReqOut, status_code=status.HTTP_201_CREATED)
async def create_requirement(body: ReqIn, session: AsyncSession = Depends(get_session)):
    sec = await session.get(m.SchoolClass, body.section_id)
    if sec is None:
        raise _bad(f"section_id {body.section_id} does not exist")
    if not sec.active:
        raise _bad(f"Section {sec.name} is inactive")
    subj = (await _load_subjects(session, [body.subject_id]))[body.subject_id]
    st = await load_structure(session)
    _need_structure(st)
    if (await session.execute(select(m.SectionSubjectRequirement.id).where(
            m.SectionSubjectRequirement.section_id == sec.id, m.SectionSubjectRequirement.subject_id == subj.id))).first():
        raise _conflict(f"{sec.name} already has a requirement for {subj.name}; edit it instead")
    _validate_item(st, body, subj, "")
    _validate_total(st, [*await _existing_items(session, sec.id), body], sec.name)
    r = m.SectionSubjectRequirement(section_id=sec.id, subject_id=subj.id, weekly_periods=body.weekly_periods,
                                    double_blocks=body.double_blocks, session_type=body.session_type)
    session.add(r)
    await _commit(session, f"{sec.name} already has a requirement for {subj.name}")
    return (await _req_outs(session, ids=[r.id]))[0]


@router.patch("/requirements/{requirement_id}", response_model=ReqOut)
async def update_requirement(requirement_id: int, body: ReqPatch, session: AsyncSession = Depends(get_session)):
    r = await session.get(m.SectionSubjectRequirement, requirement_id)
    if r is None:
        raise HTTPException(404, f"Requirement {requirement_id} not found")
    ch = body.model_dump(exclude_unset=True)
    if any(v is None for v in ch.values()):
        raise _bad("fields cannot be null")
    item = ReqItem(subject_id=r.subject_id, weekly_periods=ch.get("weekly_periods", r.weekly_periods),
                   double_blocks=ch.get("double_blocks", r.double_blocks), session_type=ch.get("session_type", r.session_type))
    sec = await session.get(m.SchoolClass, r.section_id)
    subj = await session.get(m.Subject, r.subject_id)
    st = await load_structure(session)
    _need_structure(st)
    _validate_item(st, item, subj, "")
    _validate_total(st, [*await _existing_items(session, r.section_id, exclude_id=r.id), item], sec.name)
    r.weekly_periods, r.double_blocks, r.session_type = item.weekly_periods, item.double_blocks, item.session_type
    await _commit(session, "Requirement could not be saved")
    return (await _req_outs(session, ids=[r.id]))[0]


@router.delete("/requirements/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_requirement(requirement_id: int, session: AsyncSession = Depends(get_session)):
    r = await session.get(m.SectionSubjectRequirement, requirement_id)
    if r is None:
        raise HTTPException(404, f"Requirement {requirement_id} not found")
    await session.delete(r)
    await _commit(session, "Requirement could not be deleted")


@router.get("/sections/{section_id}/requirements", response_model=SectionRequirements)
async def get_section_requirements(section_id: int, session: AsyncSession = Depends(get_session)):
    return await _section_summary(session, await _get_section(session, section_id))


async def _replace_requirements(session: AsyncSession, sec: m.SchoolClass, items: Sequence[ReqItem]) -> SectionRequirements:
    """Validate the WHOLE set first; only then swap it in (one transaction), so a bad set changes nothing."""
    if not sec.active:
        raise _bad(f"Section {sec.name} is inactive")
    st = await load_structure(session)
    _need_structure(st)
    ids = [i.subject_id for i in items]
    if len(set(ids)) != len(ids):
        raise _bad("a subject appears more than once")
    subjects = await _load_subjects(session, ids) if ids else {}
    for it in items:
        _validate_item(st, it, subjects[it.subject_id], subjects[it.subject_id].name)
    _validate_total(st, items, sec.name)
    await session.execute(delete(m.SectionSubjectRequirement).where(m.SectionSubjectRequirement.section_id == sec.id))
    session.add_all(m.SectionSubjectRequirement(section_id=sec.id, subject_id=i.subject_id, weekly_periods=i.weekly_periods,
                                                double_blocks=i.double_blocks, session_type=i.session_type) for i in items)
    await _commit(session, "Requirements could not be saved")
    return await _section_summary(session, sec)


@router.put("/sections/{section_id}/requirements", response_model=SectionRequirements)
async def put_section_requirements(section_id: int, body: ReqBulkIn, session: AsyncSession = Depends(get_session)):
    """Bulk configuration: replace this section's whole weekly allocation atomically."""
    return await _replace_requirements(session, await _get_section(session, section_id), body.requirements)


@router.post("/sections/{section_id}/requirements/copy-from/{source_id}", response_model=SectionRequirements)
async def copy_section_requirements(section_id: int, source_id: int, session: AsyncSession = Depends(get_session)):
    """Give this section the same weekly allocation as another (replaces what it has)."""
    if section_id == source_id:
        raise _bad("source and target sections are the same")
    target = await _get_section(session, section_id)
    await _get_section(session, source_id)
    return await _replace_requirements(session, target, await _existing_items(session, source_id))
