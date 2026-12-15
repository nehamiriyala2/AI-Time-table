"""ABC High School demonstration data (development only).

Run with:  ENVIRONMENT=development python -m app.cli seed-demo

* Idempotent: every record is found by its natural key (subject code, teacher name, section label, ...) and created only
  when missing, so running it twice changes nothing.  Existing records are never overwritten or deleted.
* Everything goes through the real tables; nothing is hard-coded in the frontend.
* Refuses to run when ENVIRONMENT=production.

FEASIBILITY (checked by `feasibility_report`, and again by the solver's own precheck at generation time)
------------------------------------------------------------------------------------------------------
Week: Monday-Saturday (6 days) x 7 teaching periods = 42 slots per section; 10 sections => 420 slots.
Weekly demand per section: Maths 6, English 6, Science 5, Social Studies 5, Telugu 5, Hindi 4, Computer Science 2,
Physical Education 2 = 35 periods (7 free periods per section).  School-wide demand = 350 lessons.

Eight teachers cannot cover this: Mathematics alone needs 60 periods a week (10 sections x 6) and a teacher is capped at
28.  So 8 additional dummy teachers are seeded (marked EXTRA below): the original eight are all kept, nothing is relaxed.

    Mathematics   60 periods  Anitha (4 sections, 24), Venkat* (3, 18), Meena* (3, 18)
    English       60           Suresh (4, 24), Divya* (3, 18), Ravi* (3, 18)
    Science       50           Lakshmi (5, 25), Harsha* (5, 25)
    Social St.    50           Ramesh (5, 25), Sowmya* (5, 25)
    Telugu        50           Priya (5, 25), Naveen* (5, 25)
    Hindi         40           Kiran (5, 20), Pooja* (5, 20)
    Computer Sc.  20           Swathi (10, 20)
    Phys. Educ.   20           Mahesh (10, 20)         (* = additional teacher)

Every teacher is capped at 28 periods/week, 6/day, 3 consecutive.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .accounts import service as accounts
from .accounts.models import User
from .scheduling import models as m

DEMO_PRINCIPAL_EMAIL = "principal@abc-high.demo"
SCHOOL_NAME = "ABC High School"
YEAR = ("2026-27", date(2026, 6, 1), date(2027, 3, 31))
GRADES = (6, 7, 8, 9, 10)
LABELS = ("A", "B")
WORKING_DAYS = [0, 1, 2, 3, 4, 5]  # Monday-Saturday

#: (number, kind, label, start, end).  7 teaching periods a day; the break and lunch are never scheduled.
PERIODS: List[Tuple[int, str, str, str, str]] = [
    (1, "TEACHING", "Period 1", "09:00", "09:45"), (2, "TEACHING", "Period 2", "09:45", "10:30"),
    (3, "TEACHING", "Period 3", "10:30", "11:15"), (4, "BREAK", "Short break", "11:15", "11:30"),
    (5, "TEACHING", "Period 4", "11:30", "12:15"), (6, "TEACHING", "Period 5", "12:15", "13:00"),
    (7, "LUNCH", "Lunch", "13:00", "13:45"), (8, "TEACHING", "Period 6", "13:45", "14:30"),
    (9, "TEACHING", "Period 7", "14:30", "15:15"),
]

#: code, name, description, difficulty(1-3), practical
SUBJECTS = [
    ("MATH", "Mathematics", "Arithmetic, algebra and geometry", 3, False),
    ("ENG", "English", "Language and literature", 2, False),
    ("SCI", "Science", "Physics, chemistry and biology", 3, False),
    ("SOC", "Social Studies", "History, geography and civics", 2, False),
    ("TEL", "Telugu", "First language", 2, False),
    ("HIN", "Hindi", "Second language", 1, False),
    ("CS", "Computer Science", "Computing, with a weekly lab session", 2, True),
    ("PE", "Physical Education", "Sports and fitness", 1, False),
]

MAX_DAILY, MAX_WEEKLY, MAX_CONSECUTIVE = 6, 28, 3
SECTIONS = [f"{g}{l}" for g in GRADES for l in LABELS]  # 6A .. 10B, in order

#: teacher -> (subject code, sections taught, is additional teacher)
TEACHERS: Dict[str, Tuple[str, List[str], bool]] = {
    "Anitha": ("MATH", SECTIONS[0:4], False), "Venkat": ("MATH", SECTIONS[4:7], True), "Meena": ("MATH", SECTIONS[7:10], True),
    "Suresh": ("ENG", SECTIONS[0:4], False), "Divya": ("ENG", SECTIONS[4:7], True), "Ravi": ("ENG", SECTIONS[7:10], True),
    "Lakshmi": ("SCI", SECTIONS[0:5], False), "Harsha": ("SCI", SECTIONS[5:10], True),
    "Ramesh": ("SOC", SECTIONS[0:5], False), "Sowmya": ("SOC", SECTIONS[5:10], True),
    "Priya": ("TEL", SECTIONS[0:5], False), "Naveen": ("TEL", SECTIONS[5:10], True),
    "Kiran": ("HIN", SECTIONS[0:5], False), "Pooja": ("HIN", SECTIONS[5:10], True),
    "Swathi": ("CS", SECTIONS, False), "Mahesh": ("PE", SECTIONS, False),
}

#: realistic constraints (day 0 = Monday).  period None = whole day.
UNAVAILABLE: Dict[str, List[Tuple[int, Optional[int]]]] = {
    "Priya": [(5, 8), (5, 9)],            # no Saturday afternoon
    "Suresh": [(2, 1), (2, 2)],           # Wednesday first two periods
    "Lakshmi": [(5, 8), (5, 9)],
    "Swathi": [(0, 8), (0, 9)],           # Monday afternoon
    "Kiran": [(3, 1)],
    "Mahesh": [(1, 8), (1, 9)],
}


def requirement(subject: str, grade: int) -> Tuple[int, int, str]:
    """(weekly periods, double blocks, session type) for a subject in a grade."""
    return {
        "MATH": (6, 0, "REGULAR"), "ENG": (6, 0, "REGULAR"), "SOC": (5, 0, "REGULAR"), "TEL": (5, 0, "REGULAR"),
        "HIN": (4, 0, "REGULAR"),
        "SCI": (5, 1, "LAB") if grade >= 9 else (5, 0, "REGULAR"),   # science lab double in grades 9-10
        "CS": (2, 1, "PRACTICAL"),                                       # one computer-lab double a week
        "PE": (2, 1, "ACTIVITY"),                                        # one double sports session a week
    }[subject]


@dataclass
class SeedReport:
    created: Dict[str, int] = field(default_factory=dict)
    kept: Dict[str, int] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    principal_password: Optional[str] = None  # only set when the principal was created with a generated password

    def made(self, kind: str) -> None:
        self.created[kind] = self.created.get(kind, 0) + 1

    def had(self, kind: str) -> None:
        self.kept[kind] = self.kept.get(kind, 0) + 1

    @property
    def total_created(self) -> int:
        return sum(self.created.values())


def feasibility_report() -> Dict[str, object]:
    """Pure arithmetic over the seed definition: proves the data is not obviously impossible."""
    teaching = sum(1 for p in PERIODS if p[1] == "TEACHING")
    capacity = len(WORKING_DAYS) * teaching
    per_section = {s: requirement(s, 6)[0] for s in (c for c, *_ in SUBJECTS)}
    demand = sum(per_section.values())
    load: Dict[str, int] = {}
    for name, (subj, secs, _extra) in TEACHERS.items():
        load[name] = sum(requirement(subj, int(s[:-1]))[0] for s in secs)
    by_subject: Dict[str, int] = {}
    for sec in SECTIONS:
        for code, *_ in SUBJECTS:
            by_subject[code] = by_subject.get(code, 0) + requirement(code, int(sec[:-1]))[0]
    return {"sections": len(SECTIONS), "weekly_capacity_per_section": capacity, "weekly_demand_per_section": demand,
            "free_periods_per_section": capacity - demand, "total_lessons": demand * len(SECTIONS),
            "teacher_load": load, "max_teacher_load": max(load.values()), "teacher_weekly_limit": MAX_WEEKLY,
            "demand_by_subject": by_subject}


async def seed_demo(session: AsyncSession, *, principal_email: str = DEMO_PRINCIPAL_EMAIL,
                    principal_password: Optional[str] = None) -> SeedReport:
    rep = SeedReport()

    # --- principal -----------------------------------------------------------------------------------------------
    if (await session.execute(select(User).where(User.email == principal_email))).scalar_one_or_none():
        rep.had("principal")
    else:
        pw = principal_password or secrets.token_urlsafe(14) + "9a"
        await accounts.create_principal(session, principal_email, pw)
        rep.made("principal")
        if principal_password is None:
            rep.principal_password = pw

    # --- academic year, classes, sections ---------------------------------------------------------------------------
    year = (await session.execute(select(m.AcademicYear).where(m.AcademicYear.name == YEAR[0]))).scalar_one_or_none()
    if year is None:
        has_current = (await session.execute(select(m.AcademicYear).where(m.AcademicYear.is_current.is_(True)))).first()
        year = m.AcademicYear(name=YEAR[0], start_date=YEAR[1], end_date=YEAR[2], is_current=not has_current)
        session.add(year)
        await session.flush()
        rep.made("academic_year")
    else:
        rep.had("academic_year")
    if not year.is_current:
        rep.notes.append(f"Academic year {year.name} is not the current year; the solver only schedules the current year.")

    sections: Dict[str, m.SchoolClass] = {}
    for g in GRADES:
        gc = (await session.execute(select(m.GradeClass).where(
            m.GradeClass.academic_year_id == year.id, m.GradeClass.grade == g))).scalar_one_or_none()
        if gc is None:
            gc = m.GradeClass(academic_year_id=year.id, grade=g, active=True)
            session.add(gc)
            await session.flush()
            rep.made("class")
        else:
            rep.had("class")
        for label in LABELS:
            sec = (await session.execute(select(m.SchoolClass).where(
                m.SchoolClass.class_id == gc.id, m.SchoolClass.section == label))).scalar_one_or_none()
            if sec is None:
                sec = m.SchoolClass(class_id=gc.id, academic_year_id=year.id, grade=g, section=label, active=True)
                session.add(sec)
                await session.flush()
                rep.made("section")
            else:
                rep.had("section")
            sections[f"{g}{label}"] = sec

    # --- subjects ---------------------------------------------------------------------------------------------------
    subjects: Dict[str, m.Subject] = {}
    for code, name, desc, diff, practical in SUBJECTS:
        s = (await session.execute(select(m.Subject).where((m.Subject.code == code) | (m.Subject.name == name)))).scalars().first()
        if s is None:
            s = m.Subject(code=code, name=name, description=desc, difficulty=diff, allow_consecutive=practical,
                          is_practical=practical, active=True)
            session.add(s)
            await session.flush()
            rep.made("subject")
        else:
            rep.had("subject")
        subjects[code] = s

    # --- school week and bell schedule: only when nothing is configured (never overwrite the principal's choices) --------
    settings = await session.get(m.SchoolSettings, 1)
    has_slots = (await session.execute(select(m.PeriodSlot.number).limit(1))).first() is not None
    if settings is None:
        session.add(m.SchoolSettings(id=1, working_days=WORKING_DAYS, single_teacher_per_section_subject=True))
        rep.made("school_settings")
    else:
        rep.had("school_settings")
        if sorted(settings.working_days) != WORKING_DAYS:
            rep.notes.append(f"Working days are already configured as {sorted(settings.working_days)}; left unchanged.")
    if not has_slots:
        for n, kind, label, start, end in PERIODS:
            session.add(m.PeriodSlot(number=n, kind=kind, label=label, start_time=start, end_time=end))
            rep.made("period_slot")
    else:
        rep.had("period_slots")
        rep.notes.append("Period slots already exist; left unchanged.")
    await session.flush()

    # --- teachers, assignments, availability ---------------------------------------------------------------------------
    for name, (code, secs, extra) in TEACHERS.items():
        t = (await session.execute(select(m.Teacher).where(m.Teacher.name == name))).scalars().first()
        if t is None:
            t = m.Teacher(name=name, primary_subject_id=subjects[code].id, max_daily_periods=MAX_DAILY,
                          max_weekly_periods=MAX_WEEKLY, max_consecutive_periods=MAX_CONSECUTIVE, active=True)
            session.add(t)
            await session.flush()
            rep.made("teacher")
            # availability is only seeded together with a newly created teacher, never over the principal's edits
            for day, period in UNAVAILABLE.get(name, []):
                session.add(m.TeacherUnavailability(teacher_id=t.id, day=day, period=period))
                rep.made("unavailability")
        else:
            rep.had("teacher")
        for label in secs:
            sid = sections[label].id
            exists = (await session.execute(select(m.TeacherSectionEligibility.id).where(
                m.TeacherSectionEligibility.teacher_id == t.id, m.TeacherSectionEligibility.section_id == sid))).first()
            if exists is None:
                session.add(m.TeacherSectionEligibility(teacher_id=t.id, section_id=sid, active=True))
                rep.made("assignment")
            else:
                rep.had("assignment")

    # --- weekly requirements ---------------------------------------------------------------------------------------------
    for label, sec in sections.items():
        for code, *_ in SUBJECTS:
            weekly, doubles, kind = requirement(code, sec.grade)
            exists = (await session.execute(select(m.SectionSubjectRequirement.id).where(
                m.SectionSubjectRequirement.section_id == sec.id, m.SectionSubjectRequirement.subject_id == subjects[code].id))).first()
            if exists is None:
                session.add(m.SectionSubjectRequirement(section_id=sec.id, subject_id=subjects[code].id, weekly_periods=weekly,
                                                        double_blocks=doubles, session_type=kind))
                rep.made("requirement")
            else:
                rep.had("requirement")
    await session.commit()
    return rep
