"""Test 14 - the independent validator must catch deliberately corrupted timetables."""
import dataclasses

import pytest

from app.scheduling import validator as v
from app.scheduling.domain import EntryRecord
from app.scheduling.validator import validate_timetable


def codes(problem, entries):
    return {x.code for x in validate_timetable(problem, entries).violations}


def entry_where(entries, pred):
    return next(e for e in entries if pred(e))


def test_clean_solution_has_zero_violations(small_problem, small_solution):
    rep = validate_timetable(small_problem, small_solution.entries)
    assert rep.is_valid and rep.entries_checked == len(small_solution.entries)


def replace(entries, old, new):
    out = [e for e in entries if e is not old]
    if new is not None:
        out.append(new)
    return out


def test_detects_teacher_clash(small_problem, small_solution):
    ents = small_solution.entries
    a = entry_where(ents, lambda e: e.section_id == 1)
    # same teacher, different section, same slot (teacher eligible only for own sections -> also eligibility error)
    clash = dataclasses.replace(entry_where(ents, lambda e: e.section_id == 2), teacher_id=a.teacher_id,
                                day=a.day, period=a.period, subject_id=a.subject_id)
    assert v.TEACHER_CLASH in codes(small_problem, ents + [clash])


def test_detects_section_clash(small_problem, small_solution):
    ents = small_solution.entries
    a = ents[0]
    other = entry_where(ents, lambda e: e.section_id == a.section_id and e.subject_id != a.subject_id)
    moved = dataclasses.replace(other, day=a.day, period=a.period)
    assert v.SECTION_CLASH in codes(small_problem, replace(ents, other, moved))


def test_detects_wrong_subject_and_wrong_section_teacher(small_problem, small_solution):
    ents = small_solution.entries
    e = ents[0]
    tmap = small_problem.teacher_map()
    wrong_subject_teacher = next(t for t in small_problem.teachers if t.subject_id != e.subject_id)
    c = codes(small_problem, replace(ents, e, dataclasses.replace(e, teacher_id=wrong_subject_teacher.id)))
    assert v.SUBJECT_INELIGIBLE in c
    # teacher of the same subject, not approved for this section
    t0 = tmap[e.teacher_id]
    other = [t for t in small_problem.teachers if t.subject_id == e.subject_id and e.section_id not in t.eligible_sections]
    if other:
        c = codes(small_problem, replace(ents, e, dataclasses.replace(e, teacher_id=other[0].id)))
        assert v.SECTION_INELIGIBLE in c


def test_detects_unavailable_teacher():
    from tests import fixtures as fx
    from app.scheduling.solver import SolveParams, solve_timetable
    spec = fx.small_school()
    prob = fx.build_problem(spec)
    out = solve_timetable(prob, SolveParams(time_limit_seconds=20, num_workers=4))
    e = out.entries[0]
    t = prob.teacher_map()[e.teacher_id]
    t2 = dataclasses.replace(t, unavailable=frozenset({(e.day, e.period)}))
    prob2 = dataclasses.replace(prob, teachers=tuple(t2 if x.id == t.id else x for x in prob.teachers), _cache={})
    assert v.TEACHER_UNAVAILABLE in codes(prob2, out.entries)


@pytest.mark.parametrize("period", [4, 8])
def test_detects_break_and_lunch_lessons(small_problem, small_solution, period):
    ents = small_solution.entries
    e = ents[0]
    bad = dataclasses.replace(e, period=period)
    assert v.BREAK_VIOLATION in codes(small_problem, replace(ents, e, bad))


def test_detects_invalid_slot_and_unknown_reference(small_problem, small_solution):
    ents = small_solution.entries
    e = ents[0]
    assert v.INVALID_SLOT in codes(small_problem, replace(ents, e, dataclasses.replace(e, day=6)))
    assert v.INVALID_SLOT in codes(small_problem, replace(ents, e, dataclasses.replace(e, period=99)))
    assert v.UNKNOWN_REFERENCE in codes(small_problem, replace(ents, e, dataclasses.replace(e, teacher_id=999)))


def test_detects_missing_and_extra_periods(small_problem, small_solution):
    ents = small_solution.entries
    e = entry_where(ents, lambda x: x.block_key is None)
    assert v.WEEKLY_COUNT in codes(small_problem, replace(ents, e, None))
    # an additional lesson in a slot this section does not use yet (a coincident one would be deduped,
    # which made this test depend on the particular solution found)
    used = {(x.day, x.period) for x in ents if x.section_id == e.section_id}
    day, period = next((d, p) for d in small_problem.days for p in small_problem.teaching_periods
                       if (d, p) not in used)
    extra = dataclasses.replace(e, day=day, period=period, block_key=None)
    assert v.WEEKLY_COUNT in codes(small_problem, ents + [extra])


def test_detects_subject_not_required(small_problem, small_solution):
    ents = small_solution.entries
    e = ents[0]
    req_subjects = {r.subject_id for r in small_problem.requirements}
    import dataclasses as dc
    prob = dc.replace(small_problem, _cache={}, requirements=tuple(
        r for r in small_problem.requirements if not (r.section_id == e.section_id and r.subject_id == e.subject_id)))
    assert v.NOT_REQUIRED in codes(prob, ents)


def test_detects_duplicate_entries(small_problem, small_solution):
    ents = small_solution.entries
    assert v.DUPLICATE_ENTRY in codes(small_problem, ents + [ents[5]])


def test_detects_daily_weekly_and_consecutive_overload(small_problem, small_solution):
    ents = small_solution.entries
    t = small_problem.teachers[0]
    tight = dataclasses.replace(t, max_daily=0, max_weekly=0, max_consecutive=1)
    prob = dataclasses.replace(small_problem, _cache={},
                               teachers=tuple(tight if x.id == t.id else x for x in small_problem.teachers))
    c = codes(prob, ents)
    assert {v.DAILY_OVERLOAD, v.WEEKLY_OVERLOAD} <= c
    # a double block is two back-to-back lessons, so max_consecutive=1 must trip for the lab teacher
    lab_teacher = next(e.teacher_id for e in ents if e.block_key)
    t = small_problem.teacher_map()[lab_teacher]
    prob = dataclasses.replace(small_problem, _cache={}, teachers=tuple(
        dataclasses.replace(x, max_consecutive=1) if x.id == lab_teacher else x for x in small_problem.teachers))
    assert v.CONSECUTIVE_LIMIT in codes(prob, ents)


def test_detects_broken_double_periods(small_problem, small_solution):
    ents = small_solution.entries
    blocked = [e for e in ents if e.block_key]
    first = blocked[0]
    mate = next(e for e in blocked if e.block_key == first.block_key and e is not first)
    # 1. members no longer adjacent
    far = dataclasses.replace(mate, period=10 if mate.period != 10 and first.period != 9 else 1)
    assert v.DOUBLE_INTEGRITY in codes(small_problem, replace(ents, mate, far))
    # 2. double that straddles the break (period 3 and 5 are not consecutive in the bell schedule)
    straddle_a = dataclasses.replace(first, period=3)
    straddle_b = dataclasses.replace(mate, period=4, day=first.day)
    assert v.DOUBLE_INTEGRITY in codes(small_problem, replace(replace(ents, first, straddle_a), mate, straddle_b))
    # 3. block key stripped -> required double count no longer met
    stripped = [dataclasses.replace(e, block_key=None) if e.block_key == first.block_key else e for e in ents]
    assert v.DOUBLE_INTEGRITY in codes(small_problem, stripped)
    # 4. half a block
    assert v.DOUBLE_INTEGRITY in codes(small_problem, replace(ents, mate, None))


def test_detects_second_teacher_for_same_section_subject(small_problem, small_solution):
    ents = small_solution.entries
    math = next(s.id for s in small_problem.subjects if s.name == "Mathematics")
    teachers = [t for t in small_problem.teachers if t.subject_id == math]
    e = entry_where(ents, lambda x: x.subject_id == math and x.section_id == 1)
    other = next(t for t in teachers if t.id != e.teacher_id)
    assert v.MULTIPLE_TEACHERS in codes(small_problem, replace(ents, e, dataclasses.replace(e, teacher_id=other.id)))


def test_validator_has_no_dependency_on_solver_modules():
    import app.scheduling.validator as mod
    src = open(mod.__file__, encoding="utf-8").read()
    for forbidden in ("constraint_builder", "variable_builder", "objective_builder", "ortools", "solver"):
        assert f"import {forbidden}" not in src and f"from .{forbidden}" not in src, forbidden
