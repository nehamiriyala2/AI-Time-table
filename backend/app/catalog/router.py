"""Master-data endpoints added for the frontend phase (see FRONTEND_API_GAPS.md).

Principal-only.  Additive: nothing here touches the scheduling engine.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_session, require_principal
from ..scheduling import models as m

router = APIRouter(prefix="/api/v1", tags=["catalog"], dependencies=[Depends(require_principal)])


# ------------------------------------------------------------------ teachers
class TeacherIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    primary_subject_id: int = Field(ge=1)
    max_daily_periods: int = Field(6, ge=0, le=12)
    max_weekly_periods: int = Field(30, ge=0, le=84)
    max_consecutive_periods: Optional[int] = Field(None, ge=1, le=12)
    active: bool = True

    @model_validator(mode="after")
    def _consistent(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("name must not be blank")
        if self.max_daily_periods > self.max_weekly_periods:
            raise ValueError("max_daily_periods cannot exceed max_weekly_periods")
        return self


class TeacherPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    primary_subject_id: Optional[int] = Field(None, ge=1)
    max_daily_periods: Optional[int] = Field(None, ge=0, le=12)
    max_weekly_periods: Optional[int] = Field(None, ge=0, le=84)
    max_consecutive_periods: Optional[int] = Field(None, ge=1, le=12)
    active: Optional[bool] = None


class TeacherOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    primary_subject_id: int
    primary_subject_name: Optional[str] = None
    max_daily_periods: int
    max_weekly_periods: int
    max_consecutive_periods: Optional[int] = None
    active: bool


async def _out(session: AsyncSession, t: m.Teacher) -> TeacherOut:
    subj = await session.get(m.Subject, t.primary_subject_id)
    o = TeacherOut.model_validate(t)
    o.primary_subject_name = subj.name if subj else None
    return o


async def _require_subject(session: AsyncSession, subject_id: int) -> None:
    subj = await session.get(m.Subject, subject_id)
    if subj is None:
        raise HTTPException(422, f"primary_subject_id {subject_id} does not exist")
    if not subj.active:
        raise HTTPException(422, f"Subject '{subj.name}' is inactive and cannot be assigned to a teacher")


@router.get("/teachers", response_model=List[TeacherOut])
async def list_teachers(active: Optional[bool] = Query(None), q: Optional[str] = Query(None, max_length=120),
                        session: AsyncSession = Depends(get_session)):
    stmt = (select(m.Teacher, m.Subject.name).join(m.Subject, m.Subject.id == m.Teacher.primary_subject_id)
            .order_by(m.Teacher.name, m.Teacher.id))
    if active is not None:
        stmt = stmt.where(m.Teacher.active.is_(active))
    if q:
        stmt = stmt.where(func.lower(m.Teacher.name).contains(q.strip().lower(), autoescape=True))
    out = []
    for t, subject_name in (await session.execute(stmt)).all():
        o = TeacherOut.model_validate(t)
        o.primary_subject_name = subject_name
        out.append(o)
    return out


@router.get("/teachers/{teacher_id}", response_model=TeacherOut)
async def get_teacher(teacher_id: int, session: AsyncSession = Depends(get_session)):
    t = await session.get(m.Teacher, teacher_id)
    if t is None:
        raise HTTPException(404, f"Teacher {teacher_id} not found")
    return await _out(session, t)


@router.post("/teachers", response_model=TeacherOut, status_code=status.HTTP_201_CREATED)
async def create_teacher(body: TeacherIn, session: AsyncSession = Depends(get_session)):
    await _require_subject(session, body.primary_subject_id)
    t = m.Teacher(**body.model_dump())
    session.add(t)
    await session.commit()
    return await _out(session, t)


@router.patch("/teachers/{teacher_id}", response_model=TeacherOut)
async def update_teacher(teacher_id: int, body: TeacherPatch, session: AsyncSession = Depends(get_session)):
    t = await session.get(m.Teacher, teacher_id)
    if t is None:
        raise HTTPException(404, f"Teacher {teacher_id} not found")
    changes = body.model_dump(exclude_unset=True)
    for k in ("name", "active", "primary_subject_id", "max_daily_periods", "max_weekly_periods"):
        if k in changes and changes[k] is None:
            raise HTTPException(422, f"{k} cannot be null")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise HTTPException(422, "name must not be blank")
    if "primary_subject_id" in changes and changes["primary_subject_id"] != t.primary_subject_id:
        await _require_subject(session, changes["primary_subject_id"])
    daily = changes.get("max_daily_periods", t.max_daily_periods)
    weekly = changes.get("max_weekly_periods", t.max_weekly_periods)
    if daily > weekly:
        raise HTTPException(422, "max_daily_periods cannot exceed max_weekly_periods")
    for k, v in changes.items():
        setattr(t, k, v)
    await session.commit()
    return await _out(session, t)


@router.delete("/teachers/{teacher_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_teacher(teacher_id: int, session: AsyncSession = Depends(get_session)):
    """Hard delete.  Refused (409) while the teacher appears in any stored timetable: deactivate instead."""
    t = await session.get(m.Teacher, teacher_id)
    if t is None:
        raise HTTPException(404, f"Teacher {teacher_id} not found")
    used = (await session.execute(
        select(func.count()).select_from(m.TimetableEntry).where(m.TimetableEntry.teacher_id == teacher_id))).scalar_one()
    if used:
        raise HTTPException(409, "Teacher is referenced by stored timetables; deactivate instead of deleting")
    try:
        await session.delete(t)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "Teacher is referenced by stored timetables; deactivate instead of deleting")


# ------------------------------------------------------------------ dashboard
class DashboardOut(BaseModel):
    teachers_total: int
    teachers_active: int
    subjects_total: int
    sections_active: int
    requirements_total: int
    timetables_total: int
    approved_timetable_id: Optional[int] = None
    latest_timetable_id: Optional[int] = None


@router.get("/dashboard/summary", response_model=DashboardOut)
async def dashboard_summary(session: AsyncSession = Depends(get_session)):
    async def count(stmt):
        return (await session.execute(stmt)).scalar_one()

    approved = (await session.execute(
        select(m.Timetable.id).where(m.Timetable.status == m.TimetableStatus.APPROVED.value))).scalar_one_or_none()
    latest = (await session.execute(select(func.max(m.Timetable.id)))).scalar_one()
    return DashboardOut(
        teachers_total=await count(select(func.count()).select_from(m.Teacher)),
        teachers_active=await count(select(func.count()).select_from(m.Teacher).where(m.Teacher.active.is_(True))),
        subjects_total=await count(select(func.count()).select_from(m.Subject)),
        sections_active=await count(
            select(func.count()).select_from(m.SchoolClass)
            .join(m.GradeClass, m.GradeClass.id == m.SchoolClass.class_id)
            .join(m.AcademicYear, m.AcademicYear.id == m.GradeClass.academic_year_id)
            .where(m.SchoolClass.active.is_(True), m.GradeClass.active.is_(True), m.AcademicYear.is_current.is_(True))),
        requirements_total=await count(select(func.count()).select_from(m.SectionSubjectRequirement)),
        timetables_total=await count(select(func.count()).select_from(m.Timetable)),
        approved_timetable_id=approved, latest_timetable_id=latest)
