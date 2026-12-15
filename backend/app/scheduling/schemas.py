"""Pydantic v2 request/response schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .objective_builder import DEFAULT_WEIGHTS


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time_limit_seconds: float = Field(30, gt=0, le=3600, description="CP-SAT wall-clock limit")
    num_workers: int = Field(8, ge=1, le=64)
    random_seed: int = Field(42, ge=0)
    weights: Optional[Dict[str, int]] = Field(
        None, description=f"Override objective weights. Known keys: {sorted(DEFAULT_WEIGHTS)}")
    run_in_background: bool = Field(
        False, description="If true return 202 immediately and poll GET /timetables/{id}")
    section_ids: Optional[List[int]] = Field(
        None, description="Generate only these sections (e.g. all sections of Grade 6). Lessons of every other "
                          "class in the approved timetable are kept exactly as they are. Omit for the whole school.")
    subject_ids: Optional[List[int]] = Field(
        None, description="With section_ids: generate only these subjects (default: all the sections require).")
    teacher_ids: Optional[List[int]] = Field(
        None, description="With section_ids: only these teachers may take the generated lessons (several teachers "
                          "can share a subject). Default: every teacher assigned to the sections.")

    @field_validator("weights")
    @classmethod
    def _known_weights(cls, v):
        if v is None:
            return v
        unknown = set(v) - set(DEFAULT_WEIGHTS)
        if unknown:
            raise ValueError(f"unknown weight keys: {sorted(unknown)}")
        if any(x < 0 for x in v.values()):
            raise ValueError("weights must be >= 0")
        return v


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    section_id: int
    subject_id: int
    teacher_id: int
    day: int
    period: int
    block_key: Optional[str] = None
    manually_edited: bool = False


class TimetableSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    version: int
    status: str
    solver_status: Optional[str] = None
    #: True ONLY when CP-SAT returned OPTIMAL.  A FEASIBLE result is valid but not proven optimal.
    is_proven_optimal: bool = False
    objective_value: Optional[float] = None
    best_bound: Optional[float] = None
    message: Optional[str] = None
    diagnostics: Optional[Dict[str, Any]] = None
    solve_stats: Optional[Dict[str, Any]] = None
    last_validation: Optional[Dict[str, Any]] = None
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None


class TimetableOut(TimetableSummary):
    entries: List[EntryOut] = []


class ViolationOut(BaseModel):
    code: str
    message: str
    section_id: Optional[int] = None
    teacher_id: Optional[int] = None
    subject_id: Optional[int] = None
    day: Optional[int] = None
    period: Optional[int] = None


class ValidationOut(BaseModel):
    timetable_id: int
    is_valid: bool
    entries_checked: int
    violation_counts: Dict[str, int]
    violations: List[ViolationOut]


class EntryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    teacher_id: Optional[int] = None
    day: Optional[int] = Field(None, ge=0, le=6)
    period: Optional[int] = Field(None, ge=1)


# --- views -------------------------------------------------------------------
class Cell(BaseModel):
    entry_id: int
    subject: str
    teacher: Optional[str] = None  # class view
    section: Optional[str] = None  # teacher view
    is_double: bool = False


class PeriodRow(BaseModel):
    period: int
    kind: str
    label: str
    start: Optional[str] = None
    end: Optional[str] = None
    #: day number (as string) -> Cell, absent when the slot is empty
    cells: Dict[str, Cell] = {}


class ScheduleGrid(BaseModel):
    owner_id: int
    owner_name: str
    total_periods: int
    rows: List[PeriodRow]


class ClassViewOut(BaseModel):
    timetable_id: int
    days: List[int]
    sections: List[ScheduleGrid]


class TeacherViewOut(BaseModel):
    timetable_id: int
    days: List[int]
    teachers: List[ScheduleGrid]
