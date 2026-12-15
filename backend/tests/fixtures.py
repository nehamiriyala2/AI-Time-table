"""Synthetic school data - FOR TESTS ONLY.  Production code never imports this module.

A spec is plain Python; it can be turned into a ProblemData directly (fast solver/validator tests)
or seeded into a database (service/API tests).  Ids are explicit so both paths agree."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Tuple

from app.scheduling import models as m
from app.scheduling.domain import (PeriodDef, PeriodKind, PreferenceDef, ProblemData, RequirementDef, SectionDef,
                                   SubjectDef, TeacherDef)

# name, difficulty, allow_consecutive
SUBJECTS = {
    "Telugu": (1, 1, False), "Hindi": (2, 1, False), "English": (3, 2, False), "Mathematics": (4, 3, False),
    "Science": (5, 3, False), "Social": (6, 2, False), "Physical Education": (7, 1, False),
    "Computer Lab": (8, 2, False),
}
# subject -> (weekly periods, double blocks)
WEEKLY = {"Telugu": (5, 0), "Hindi": (4, 0), "English": (5, 0), "Mathematics": (6, 0), "Science": (5, 0),
          "Social": (5, 0), "Physical Education": (2, 0), "Computer Lab": (2, 1)}

# 8 teaching periods a day, a short break after period 3 and lunch after period 7.
PERIODS = [(1, "TEACHING", "08:30", "09:10"), (2, "TEACHING", "09:10", "09:50"), (3, "TEACHING", "09:50", "10:30"),
           (4, "BREAK", "10:30", "10:45"), (5, "TEACHING", "10:45", "11:25"), (6, "TEACHING", "11:25", "12:05"),
           (7, "TEACHING", "12:05", "12:45"), (8, "LUNCH", "12:45", "13:30"), (9, "TEACHING", "13:30", "14:10"),
           (10, "TEACHING", "14:10", "14:50")]
TEACHING = [1, 2, 3, 5, 6, 7, 9, 10]


@dataclass
class TeacherSpec:
    id: int
    name: str
    subject: str
    sections: List[int]
    max_daily: int = 6
    max_weekly: int = 30
    max_consecutive: Optional[int] = None
    unavailable: List[Tuple[int, Optional[int]]] = field(default_factory=list)  # (day, period|None)


@dataclass
class SchoolSpec:
    days: List[int]
    sections: Dict[int, Tuple[int, str]]  # id -> (grade, letter)
    teachers: List[TeacherSpec]
    weekly: Dict[str, Tuple[int, int]] = field(default_factory=lambda: dict(WEEKLY))
    per_section_weekly: Dict[Tuple[int, str], Tuple[int, int]] = field(default_factory=dict)
    single_teacher: bool = True
    prefs: List[dict] = field(default_factory=list)
    subjects: Dict[str, Tuple[int, int, bool]] = field(default_factory=lambda: dict(SUBJECTS))

    def section_name(self, sid: int) -> str:
        g, l = self.sections[sid]
        return f"{g}{l}"


def _chunks(ids: List[int], n: int) -> List[List[int]]:
    out: List[List[int]] = [[] for _ in range(n)]
    for i, x in enumerate(ids):
        out[i % n].append(x)
    return out


def small_school(*, days=(0, 1, 2, 3, 4, 5)) -> SchoolSpec:
    """Grade 6, sections A and B: 8 subjects, 2 teachers for the heavy subjects."""
    sections = {1: (6, "A"), 2: (6, "B")}
    teachers: List[TeacherSpec] = []
    tid = 1
    for subj, n in [("Telugu", 1), ("Hindi", 1), ("English", 1), ("Mathematics", 2), ("Science", 1),
                    ("Social", 1), ("Physical Education", 1), ("Computer Lab", 1)]:
        for grp in _chunks([1, 2], n):
            teachers.append(TeacherSpec(tid, f"{subj[:4]}-T{tid}", subj, grp))
            tid += 1
    return SchoolSpec(days=list(days), sections=sections, teachers=teachers)


def full_school(*, days=(0, 1, 2, 3, 4, 5)) -> SchoolSpec:
    """Grades 6-10 x sections A,B = 10 sections solved together."""
    sections: Dict[int, Tuple[int, str]] = {}
    sid = 1
    for g in range(6, 11):
        for l in "AB":
            sections[sid] = (g, l)
            sid += 1
    ids = list(sections)
    plan = [("Telugu", 2), ("Hindi", 2), ("English", 2), ("Mathematics", 3), ("Science", 2), ("Social", 2),
            ("Physical Education", 1), ("Computer Lab", 1)]
    teachers: List[TeacherSpec] = []
    tid = 1
    for subj, n in plan:
        for grp in _chunks(ids, n):
            teachers.append(TeacherSpec(tid, f"{subj[:4]}-T{tid}", subj, grp, max_consecutive=4))
            tid += 1
    # realistic availability limits (kept satisfiable)
    teachers[0].unavailable.append((5, None))  # first Telugu teacher off Saturdays
    teachers[6].unavailable += [(0, 1), (1, 1)]  # an English teacher cannot do first period Mon/Tue
    return SchoolSpec(days=list(days), sections=sections, teachers=teachers)


def build_problem(spec: SchoolSpec) -> ProblemData:
    pids = [PeriodDef(n, PeriodKind(k), f"P{n}" if k == "TEACHING" else k.title(), s, e) for n, k, s, e in PERIODS]
    subj_ids = {name: v[0] for name, v in spec.subjects.items()}
    reqs: List[RequirementDef] = []
    for sid, key in spec.sections.items():
        for subj, (w, dbl) in spec.weekly.items():
            w, dbl = spec.per_section_weekly.get((sid, subj), (w, dbl))
            reqs.append(RequirementDef(sid, subj_ids[subj], w, dbl))
    teachers = []
    for t in spec.teachers:
        unav = set()
        for d, p in t.unavailable:
            unav.update((d, q) for q in ([p] if p is not None else [x[0] for x in PERIODS]))
        teachers.append(TeacherDef(t.id, t.name, subj_ids[t.subject], t.max_daily, t.max_weekly, t.max_consecutive,
                                   frozenset(t.sections), frozenset(unav)))
    from app.scheduling.domain import PreferenceKind
    prefs = tuple(PreferenceDef(p.get("section_id"), subj_ids.get(p.get("subject")), p.get("day"), p.get("period"),
                                PreferenceKind(p["kind"]), p.get("weight", 1)) for p in spec.prefs)
    return ProblemData(
        days=tuple(spec.days), periods=tuple(pids), teachers=tuple(teachers),
        sections=tuple(SectionDef(i, spec.section_name(i)) for i in spec.sections),
        subjects=tuple(SubjectDef(v[0], n, v[1], v[2]) for n, v in spec.subjects.items()),
        requirements=tuple(reqs), preferences=prefs, single_teacher_per_section_subject=spec.single_teacher)


async def seed_db(session, spec: SchoolSpec) -> None:
    """Persist a spec through the ORM (explicit ids so ProblemData ids match)."""
    session.add(m.SchoolSettings(id=1, working_days=list(spec.days),
                                 single_teacher_per_section_subject=spec.single_teacher))
    for n, k, s, e in PERIODS:
        session.add(m.PeriodSlot(number=n, kind=k, label=f"P{n}" if k == "TEACHING" else k.title(),
                                 start_time=s, end_time=e))
    session.add(m.AcademicYear(id=1, name="2026-27", start_date=date(2026, 6, 1), end_date=date(2027, 3, 31),
                               is_current=True))
    await session.flush()
    for g in sorted({g for g, _ in spec.sections.values()}):
        session.add(m.GradeClass(id=g, academic_year_id=1, grade=g))
    for name, (sid, diff, cons) in spec.subjects.items():
        session.add(m.Subject(id=sid, name=name, code=f"S{sid:03d}", difficulty=diff, allow_consecutive=cons))
    await session.flush()
    for sid, (g, l) in spec.sections.items():
        session.add(m.SchoolClass(id=sid, class_id=g, academic_year_id=1, grade=g, section=l))
    await session.flush()
    for t in spec.teachers:
        session.add(m.Teacher(id=t.id, name=t.name, primary_subject_id=spec.subjects[t.subject][0],
                              max_daily_periods=t.max_daily, max_weekly_periods=t.max_weekly,
                              max_consecutive_periods=t.max_consecutive))
    await session.flush()
    for t in spec.teachers:
        for sid in t.sections:
            session.add(m.TeacherSectionEligibility(teacher_id=t.id, section_id=sid))
        for d, p in t.unavailable:
            session.add(m.TeacherUnavailability(teacher_id=t.id, day=d, period=p))
    for sid in spec.sections:
        for subj, (w, dbl) in spec.weekly.items():
            w, dbl = spec.per_section_weekly.get((sid, subj), (w, dbl))
            session.add(m.SectionSubjectRequirement(section_id=sid, subject_id=spec.subjects[subj][0],
                                                    weekly_periods=w, double_blocks=dbl))
    for p in spec.prefs:
        session.add(m.SchedulingPreference(section_id=p.get("section_id"),
                                           subject_id=spec.subjects[p["subject"]][0] if p.get("subject") else None,
                                           day=p.get("day"), period=p.get("period"), kind=p["kind"],
                                           weight=p.get("weight", 1)))
    await session.commit()
    if session.bind.dialect.name == "postgresql":
        # explicit ids above leave the serial sequences behind; realign so later API inserts don't collide
        from sqlalchemy import text
        for table in ("subjects", "school_classes", "teachers", "academic_years", "grade_classes"):
            await session.execute(text(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT COALESCE(MAX(id), 1) FROM {table}))"))
        await session.commit()
