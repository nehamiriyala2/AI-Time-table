"""Pure, ORM-free problem description shared by the solver and the validator.

The data loader converts database rows into these immutable dataclasses.  The
CP-SAT builders and the independent validator only ever see this layer, which
keeps scheduling logic separate from SQLAlchemy models and FastAPI.

MATHEMATICAL MODEL (summary; see docs/MODEL.md for the full statement)
---------------------------------------------------------------------
Sets   T teachers, C sections, S subjects, D working days, P teaching periods.
Eligible triples  E = {(t,c,s) : subject(t)=s, c in sections(t), (c,s) required}
Variable  X[t,c,s,d,p] in {0,1}  only for (t,c,s) in E, (d,p) a teaching slot
          where t is available.  No variable exists for impossible combos.
Aux       A[t,c,s]   teacher t is the teacher of (c,s)   (single-teacher rule)
          Y[t,c,s,d,p] a double block starts at (d,p) and occupies (d,p),(d,p+1)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, FrozenSet, List, Optional, Tuple


class PeriodKind(str, Enum):
    TEACHING = "TEACHING"
    BREAK = "BREAK"
    LUNCH = "LUNCH"


class PreferenceKind(str, Enum):
    AVOID = "AVOID"
    PREFER = "PREFER"


@dataclass(frozen=True)
class PeriodDef:
    number: int  # 1-based position in the school day, includes break rows
    kind: PeriodKind
    label: str = ""
    start: Optional[str] = None  # "HH:MM"
    end: Optional[str] = None

    @property
    def is_teaching(self) -> bool:
        return self.kind == PeriodKind.TEACHING


@dataclass(frozen=True)
class SubjectDef:
    id: int
    name: str
    difficulty: int = 1  # 1 easy .. 3 hard; used by the "spread difficult subjects" goal
    allow_consecutive: bool = False  # same subject in back-to-back periods is acceptable


@dataclass(frozen=True)
class SectionDef:
    id: int
    name: str  # e.g. "6A"


@dataclass(frozen=True)
class TeacherDef:
    id: int
    name: str
    subject_id: int  # primary (and only) teachable subject
    max_daily: int
    max_weekly: int
    max_consecutive: Optional[int] = None  # hard cap on back-to-back periods
    eligible_sections: FrozenSet[int] = frozenset()
    unavailable: FrozenSet[Tuple[int, int]] = frozenset()  # (day, period number)


@dataclass(frozen=True)
class RequirementDef:
    section_id: int
    subject_id: int
    weekly_periods: int
    double_blocks: int = 0  # how many of the weekly periods are 2-period blocks (each block = 2 periods)


@dataclass(frozen=True)
class PreferenceDef:
    section_id: Optional[int]
    subject_id: Optional[int]
    day: Optional[int]
    period: Optional[int]
    kind: PreferenceKind
    weight: int = 1


@dataclass(frozen=True)
class EntryRecord:
    """One scheduled lesson (a single period).  A double block is two entries sharing block_key."""

    section_id: int
    subject_id: int
    teacher_id: int
    day: int
    period: int
    block_key: Optional[str] = None
    id: Optional[int] = None


@dataclass
class ProblemData:
    days: Tuple[int, ...]
    periods: Tuple[PeriodDef, ...]
    teachers: Tuple[TeacherDef, ...]
    sections: Tuple[SectionDef, ...]
    subjects: Tuple[SubjectDef, ...]
    requirements: Tuple[RequirementDef, ...]
    preferences: Tuple[PreferenceDef, ...] = ()
    single_teacher_per_section_subject: bool = True
    #: lessons that must be reproduced unchanged (scoped generation keeps the rest of the school fixed)
    pinned: Tuple["EntryRecord", ...] = ()

    # lazily-built lookups -------------------------------------------------
    _cache: Dict[str, object] = field(default_factory=dict, repr=False, compare=False)

    @property
    def teaching_periods(self) -> Tuple[int, ...]:
        return tuple(p.number for p in self.periods if p.is_teaching)

    def period(self, number: int) -> Optional[PeriodDef]:
        return {p.number: p for p in self.periods}.get(number)

    def adjacent_teaching_pairs(self) -> List[Tuple[int, int]]:
        """(p, p+1) pairs where both are teaching periods (no break between)."""
        teaching = set(self.teaching_periods)
        return [(p, p + 1) for p in sorted(teaching) if (p + 1) in teaching]

    def teacher_map(self) -> Dict[int, TeacherDef]:
        return {t.id: t for t in self.teachers}

    def section_map(self) -> Dict[int, SectionDef]:
        return {s.id: s for s in self.sections}

    def subject_map(self) -> Dict[int, SubjectDef]:
        return {s.id: s for s in self.subjects}

    def eligible_teachers(self, section_id: int, subject_id: int) -> List[TeacherDef]:
        """Constraints C and D: right subject AND explicitly approved for the section."""
        return [
            t for t in self.teachers
            if t.subject_id == subject_id and section_id in t.eligible_sections
        ]

    def teacher_available(self, t: TeacherDef, day: int, period: int) -> bool:
        return (day, period) not in t.unavailable
