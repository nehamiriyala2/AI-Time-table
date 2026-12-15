"""Loads the whole scheduling problem from the database in a fixed number of queries
(9 SELECTs, no per-teacher/per-section round trips)."""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Set, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import models as m
from .domain import (PeriodDef, PeriodKind, PreferenceDef, PreferenceKind, ProblemData, RequirementDef,
                     SectionDef, SubjectDef, TeacherDef)


class ConfigurationError(Exception):
    """School data is missing or inconsistent such that no problem can be built."""


async def load_problem(session: AsyncSession) -> ProblemData:
    settings = (await session.execute(select(m.SchoolSettings).where(m.SchoolSettings.id == 1))).scalar_one_or_none()
    if settings is None or not settings.working_days:
        raise ConfigurationError("School working days are not configured.")
    period_rows = (await session.execute(select(m.PeriodSlot).order_by(m.PeriodSlot.number))).scalars().all()
    if not period_rows:
        raise ConfigurationError("The daily period timings are not configured.")
    teachers = (await session.execute(select(m.Teacher).where(m.Teacher.active.is_(True)))).scalars().all()
    subjects = (await session.execute(select(m.Subject))).scalars().all()
    # Only the current academic year is scheduled; sections of past/future years and of deactivated classes are kept
    # in the database (history) but never reach the solver.
    sections = (await session.execute(
        select(m.SchoolClass)
        .join(m.GradeClass, (m.GradeClass.id == m.SchoolClass.class_id))
        .join(m.AcademicYear, m.AcademicYear.id == m.GradeClass.academic_year_id)
        .where(m.SchoolClass.active.is_(True), m.GradeClass.active.is_(True), m.AcademicYear.is_current.is_(True))
        .order_by(m.SchoolClass.id))).scalars().all()
    elig_rows = (await session.execute(select(m.TeacherSectionEligibility).where(
        m.TeacherSectionEligibility.active.is_(True)))).scalars().all()
    unav_rows = (await session.execute(select(m.TeacherUnavailability))).scalars().all()
    req_rows = (await session.execute(select(m.SectionSubjectRequirement))).scalars().all()
    pref_rows = (await session.execute(select(m.SchedulingPreference))).scalars().all()

    periods = tuple(
        PeriodDef(number=r.number, kind=PeriodKind(r.kind), label=r.label, start=r.start_time, end=r.end_time)
        for r in period_rows)
    all_period_numbers = [p.number for p in periods]

    section_ids = {s.id for s in sections}
    retired_subjects = {s.id for s in subjects if not s.active}  # deactivated subjects are no longer scheduled
    eligible: Dict[int, Set[int]] = defaultdict(set)
    for e in elig_rows:
        if e.section_id in section_ids:
            eligible[e.teacher_id].add(e.section_id)
    unavailable: Dict[int, Set[Tuple[int, int]]] = defaultdict(set)
    for u in unav_rows:
        if u.period is None:
            unavailable[u.teacher_id].update((u.day, p) for p in all_period_numbers)
        else:
            unavailable[u.teacher_id].add((u.day, u.period))

    return ProblemData(
        days=tuple(sorted(set(settings.working_days))),
        periods=periods,
        teachers=tuple(
            TeacherDef(id=t.id, name=t.name, subject_id=t.primary_subject_id, max_daily=t.max_daily_periods,
                       max_weekly=t.max_weekly_periods, max_consecutive=t.max_consecutive_periods,
                       eligible_sections=frozenset(eligible.get(t.id, ())),
                       unavailable=frozenset(unavailable.get(t.id, ())))
            for t in teachers),
        sections=tuple(SectionDef(id=s.id, name=s.name) for s in sections),
        subjects=tuple(SubjectDef(id=s.id, name=s.name, difficulty=s.difficulty,
                                  allow_consecutive=s.allow_consecutive) for s in subjects),
        requirements=tuple(
            RequirementDef(section_id=r.section_id, subject_id=r.subject_id, weekly_periods=r.weekly_periods,
                           double_blocks=r.double_blocks)
            for r in req_rows if r.section_id in section_ids and r.subject_id not in retired_subjects),
        preferences=tuple(
            PreferenceDef(section_id=p.section_id, subject_id=p.subject_id, day=p.day, period=p.period,
                          kind=PreferenceKind(p.kind), weight=p.weight)
            for p in pref_rows),
        single_teacher_per_section_subject=settings.single_teacher_per_section_subject,
    )
