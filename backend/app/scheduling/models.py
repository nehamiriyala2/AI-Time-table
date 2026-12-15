"""SQLAlchemy ORM models.

No pre-existing schema was found in the project, so these tables are new.  Types
are dialect-neutral (JSON becomes JSONB on PostgreSQL) so the same models run on
PostgreSQL in production and SQLite in the unit tests.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy import (JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
                        String, Text, UniqueConstraint, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimetableStatus(str, Enum):
    GENERATING = "GENERATING"  # solver running; at most one such row at a time
    DRAFT = "DRAFT"  # generated, hard-constraint valid at generation time, awaiting review
    INFEASIBLE = "INFEASIBLE"  # proven (or pre-check proven) impossible; no entries stored
    FAILED = "FAILED"  # UNKNOWN/timeout/model error/validator rejection; no entries stored
    APPROVED = "APPROVED"  # published; at most one such row at a time
    SUPERSEDED = "SUPERSEDED"  # formerly approved, replaced by a newer approved version


class Teacher(Base):
    __tablename__ = "teachers"
    __table_args__ = (
        CheckConstraint("max_daily_periods >= 0 and max_weekly_periods >= 0", name="load_non_negative"),
        CheckConstraint("max_consecutive_periods is null or max_consecutive_periods >= 1", name="consecutive_positive"),
        Index("ix_teachers_primary_subject_id", "primary_subject_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    primary_subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    max_daily_periods: Mapped[int] = mapped_column(Integer, default=6)
    max_weekly_periods: Mapped[int] = mapped_column(Integer, default=30)
    max_consecutive_periods: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = (CheckConstraint("difficulty between 1 and 3", name="difficulty_range"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)  # stored upper-case, e.g. MATH
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    difficulty: Mapped[int] = mapped_column(Integer, default=1)  # 1..3
    allow_consecutive: Mapped[bool] = mapped_column(Boolean, default=False)
    is_practical: Mapped[bool] = mapped_column(Boolean, default=False)  # laboratory / practical classification
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # inactive = retired, kept for history


class AcademicYear(Base):
    __tablename__ = "academic_years"
    __table_args__ = (
        CheckConstraint("end_date > start_date", name="dates_ordered"),
        # exactly one year may be "current": that is the one the solver schedules
        Index("uq_one_current_academic_year", "is_current", unique=True,
              postgresql_where=text("is_current"), sqlite_where=text("is_current")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(20), unique=True)  # e.g. 2026-27
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)


class GradeClass(Base):
    """A grade (e.g. Grade 6) in one academic year.  Its sections are rows of `school_classes`."""

    __tablename__ = "grade_classes"
    __table_args__ = (
        UniqueConstraint("academic_year_id", "grade"),
        # target of the composite FK that keeps a section's grade/year identical to its class's
        UniqueConstraint("id", "academic_year_id", "grade", name="uq_grade_classes_identity"),
        CheckConstraint("grade between 1 and 12", name="grade_range"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    academic_year_id: Mapped[int] = mapped_column(ForeignKey("academic_years.id", ondelete="RESTRICT"))
    grade: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class SchoolClass(Base):
    """A SECTION such as 6A: the unit the solver schedules (every timetable table references this id).

    It belongs to exactly one GradeClass and therefore one academic year; `grade` and `academic_year_id` are
    copies kept equal to the class's by a composite foreign key."""

    __tablename__ = "school_classes"
    __table_args__ = (
        UniqueConstraint("class_id", "section"),
        CheckConstraint("grade between 1 and 12", name="grade_range"),
        ForeignKeyConstraint(["class_id", "academic_year_id", "grade"],
                             ["grade_classes.id", "grade_classes.academic_year_id", "grade_classes.grade"],
                             ondelete="RESTRICT", name="fk_school_classes_class_id_grade_classes"),
        Index("ix_school_classes_academic_year_id", "academic_year_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(Integer)
    academic_year_id: Mapped[int] = mapped_column(Integer)
    grade: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(8))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    @property
    def name(self) -> str:
        return f"{self.grade}{self.section}"


class TeacherSectionEligibility(Base):
    """An ASSIGNMENT: the teacher (teaching their primary subject) is approved for this section.
    Inactive assignments are kept for the record but are invisible to the solver."""

    __tablename__ = "teacher_section_eligibility"
    __table_args__ = (
        UniqueConstraint("teacher_id", "section_id"),
        Index("ix_teacher_section_eligibility_section_id", "section_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id", ondelete="CASCADE"))
    section_id: Mapped[int] = mapped_column(ForeignKey("school_classes.id", ondelete="CASCADE"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class TeacherUnavailability(Base):
    """Slots a teacher cannot work.  period NULL = the whole day.  No row = available."""

    __tablename__ = "teacher_unavailability"
    __table_args__ = (
        UniqueConstraint("teacher_id", "day", "period"),
        # NULL periods are never equal in a plain UNIQUE, so whole-day rows need their own guard
        Index("uq_teacher_unavailability_whole_day", "teacher_id", "day", unique=True,
              postgresql_where=text("period IS NULL"), sqlite_where=text("period IS NULL")),
        CheckConstraint("day between 0 and 6", name="day_range"),
        CheckConstraint("period is null or period >= 1", name="period_positive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id", ondelete="CASCADE"), index=True)
    day: Mapped[int] = mapped_column(Integer)  # 0 = Monday .. 6 = Sunday
    period: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class SchoolSettings(Base):
    """Single-row configuration (id = 1)."""

    __tablename__ = "school_settings"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    working_days: Mapped[List[int]] = mapped_column(JSONType, default=lambda: [0, 1, 2, 3, 4, 5])
    single_teacher_per_section_subject: Mapped[bool] = mapped_column(Boolean, default=True)


class PeriodSlot(Base):
    """Bell schedule: teaching periods plus break/lunch rows, same every working day."""

    __tablename__ = "period_slots"
    __table_args__ = (
        CheckConstraint("kind in ('TEACHING', 'BREAK', 'LUNCH')", name="kind_valid"),
        CheckConstraint("number >= 1", name="number_positive"),
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)  # 1-based, includes breaks
    kind: Mapped[str] = mapped_column(String(10), default="TEACHING")  # TEACHING | BREAK | LUNCH
    label: Mapped[str] = mapped_column(String(40), default="")
    start_time: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    end_time: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)


class SectionSubjectRequirement(Base):
    __tablename__ = "section_subject_requirements"
    __table_args__ = (
        UniqueConstraint("section_id", "subject_id"),
        CheckConstraint("weekly_periods >= 1", name="weekly_positive"),
        CheckConstraint("session_type in ('REGULAR', 'LAB', 'PRACTICAL', 'ACTIVITY')", name="session_type_valid"),
        CheckConstraint("double_blocks >= 0 and 2 * double_blocks <= weekly_periods", name="double_fits_weekly"),
        Index("ix_section_subject_requirements_subject_id", "subject_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("school_classes.id", ondelete="CASCADE"))
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    weekly_periods: Mapped[int] = mapped_column(Integer)
    double_blocks: Mapped[int] = mapped_column(Integer, default=0)  # e.g. lab: 1 double = 2 of the weekly periods
    #: classification only (the solver sees weekly_periods + double_blocks): REGULAR | LAB | PRACTICAL | ACTIVITY
    session_type: Mapped[str] = mapped_column(String(10), default="REGULAR")


class SchedulingPreference(Base):
    """Principal-defined soft preference.  NULL scope columns mean 'any'."""

    __tablename__ = "scheduling_preferences"
    __table_args__ = (
        CheckConstraint("kind in ('AVOID', 'PREFER')", name="kind_valid"),
        CheckConstraint("weight >= 1", name="weight_positive"),
        CheckConstraint("day is null or day between 0 and 6", name="day_range"),
        CheckConstraint("period is null or period >= 1", name="period_positive"),
        Index("ix_scheduling_preferences_section_id", "section_id"),
        Index("ix_scheduling_preferences_subject_id", "subject_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[Optional[int]] = mapped_column(ForeignKey("school_classes.id"), nullable=True)
    subject_id: Mapped[Optional[int]] = mapped_column(ForeignKey("subjects.id"), nullable=True)
    day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    period: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(8))  # AVOID | PREFER
    weight: Mapped[int] = mapped_column(Integer, default=1)


class Timetable(Base):
    __tablename__ = "timetables"
    __table_args__ = (
        # DB-level guards that hold across processes/workers:
        #   * only one generation may be in flight,
        #   * only one timetable may be published (APPROVED) at a time.
        Index("uq_one_generating", "status", unique=True,
              postgresql_where=text("status = 'GENERATING'"), sqlite_where=text("status = 'GENERATING'")),
        Index("uq_one_approved", "status", unique=True,
              postgresql_where=text("status = 'APPROVED'"), sqlite_where=text("status = 'APPROVED'")),
        CheckConstraint("status in ('GENERATING','DRAFT','INFEASIBLE','FAILED','APPROVED','SUPERSEDED')",
                        name="status_valid"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_timetables_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, unique=True)
    status: Mapped[str] = mapped_column(String(16), default=TimetableStatus.GENERATING.value)
    solver_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    objective_value: Mapped[Optional[float]] = mapped_column(nullable=True)
    best_bound: Mapped[Optional[float]] = mapped_column(nullable=True)
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    diagnostics: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    solve_stats: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    last_validation: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONType, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class TimetableEntry(Base):
    """One lesson = one period.  Deliberately NO unique constraints on slots: the independent
    validator, not the database, is the authority on clashes (so manual edits can be reported
    rather than rejected with an opaque IntegrityError, and approval is gated on validation)."""

    __tablename__ = "timetable_entries"
    __table_args__ = (
        Index("ix_entry_tt_section_slot", "timetable_id", "section_id", "day", "period"),
        Index("ix_entry_tt_teacher_slot", "timetable_id", "teacher_id", "day", "period"),
        Index("ix_timetable_entries_subject_id", "subject_id"),
        Index("ix_timetable_entries_teacher_id", "teacher_id"),
        Index("ix_timetable_entries_section_id", "section_id"),
        CheckConstraint("day between 0 and 6", name="day_range"),
        CheckConstraint("period >= 1", name="period_positive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    timetable_id: Mapped[int] = mapped_column(ForeignKey("timetables.id", ondelete="CASCADE"))
    section_id: Mapped[int] = mapped_column(ForeignKey("school_classes.id"))
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"))
    teacher_id: Mapped[int] = mapped_column(ForeignKey("teachers.id"))
    day: Mapped[int] = mapped_column(Integer)
    period: Mapped[int] = mapped_column(Integer)
    block_key: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    manually_edited: Mapped[bool] = mapped_column(Boolean, default=False)
