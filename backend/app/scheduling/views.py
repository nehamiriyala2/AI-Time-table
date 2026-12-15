"""Class-wise and teacher-wise projections of a timetable (pure functions, no I/O)."""
from __future__ import annotations

from typing import Dict, List, Sequence

from .domain import EntryRecord, ProblemData
from .schemas import Cell, ClassViewOut, PeriodRow, ScheduleGrid, TeacherViewOut


def _grid(problem: ProblemData, owner_id: int, owner_name: str, cells: Dict[tuple, Cell]) -> ScheduleGrid:
    rows: List[PeriodRow] = []
    for per in problem.periods:
        rows.append(PeriodRow(
            period=per.number, kind=per.kind.value, label=per.label or per.kind.value.title(),
            start=per.start, end=per.end,
            cells={str(d): cells[(d, per.number)] for d in problem.days if (d, per.number) in cells}))
    return ScheduleGrid(owner_id=owner_id, owner_name=owner_name, total_periods=len(cells), rows=rows)


def class_view(problem: ProblemData, timetable_id: int, entries: Sequence[EntryRecord]) -> ClassViewOut:
    subj, teach = problem.subject_map(), problem.teacher_map()
    per_section: Dict[int, Dict[tuple, Cell]] = {s.id: {} for s in problem.sections}
    for e in entries:
        per_section.setdefault(e.section_id, {})[(e.day, e.period)] = Cell(
            entry_id=e.id or 0, subject=subj[e.subject_id].name if e.subject_id in subj else str(e.subject_id),
            teacher=teach[e.teacher_id].name if e.teacher_id in teach else str(e.teacher_id),
            is_double=e.block_key is not None)
    names = problem.section_map()
    return ClassViewOut(timetable_id=timetable_id, days=list(problem.days), sections=[
        _grid(problem, sid, names[sid].name if sid in names else str(sid), cells)
        for sid, cells in sorted(per_section.items())])


def teacher_view(problem: ProblemData, timetable_id: int, entries: Sequence[EntryRecord]) -> TeacherViewOut:
    subj, secs = problem.subject_map(), problem.section_map()
    per_teacher: Dict[int, Dict[tuple, Cell]] = {t.id: {} for t in problem.teachers}
    for e in entries:
        # on a clash the later entry wins in the grid; the validator is what reports clashes
        per_teacher.setdefault(e.teacher_id, {})[(e.day, e.period)] = Cell(
            entry_id=e.id or 0, subject=subj[e.subject_id].name if e.subject_id in subj else str(e.subject_id),
            section=secs[e.section_id].name if e.section_id in secs else str(e.section_id),
            is_double=e.block_key is not None)
    names = problem.teacher_map()
    return TeacherViewOut(timetable_id=timetable_id, days=list(problem.days), teachers=[
        _grid(problem, tid, names[tid].name if tid in names else str(tid), cells)
        for tid, cells in sorted(per_teacher.items())])
