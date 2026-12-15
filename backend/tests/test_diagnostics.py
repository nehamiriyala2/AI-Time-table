import dataclasses

from app.scheduling.diagnostics import explain_infeasibility, has_blocking_issues, precheck
from app.scheduling.solver import SolveParams, SolverStatus, solve_timetable
from tests import fixtures as fx


def codes(problem):
    return {i.code for i in precheck(problem) if i.severity == "error"}


def test_11_infeasible_teacher_capacity_detected_before_solving():
    spec = fx.small_school()
    for t in spec.teachers:
        if t.subject == "Mathematics":
            t.max_weekly = 5  # two maths teachers x 5 = 10 < 12 demanded
    prob = fx.build_problem(spec)
    issues = [i for i in precheck(prob) if i.code == "SUBJECT_TEACHER_CAPACITY"]
    assert issues and "Mathematics requires 12 weekly periods, but available teacher capacity is only 10" in issues[0].message
    assert has_blocking_issues(precheck(prob))
    # the solver independently agrees (precheck is a necessary condition, not the only line of defence)
    out = solve_timetable(prob, SolveParams(time_limit_seconds=20, num_workers=4))
    assert out.status == SolverStatus.INFEASIBLE and not out.entries


def test_12_insufficient_class_period_capacity_detected():
    spec = fx.small_school()
    spec.per_section_weekly[(1, "Mathematics")] = (30, 0)  # 6A: 30+28 = 58 > 48 slots
    prob = fx.build_problem(spec)
    msgs = [i.message for i in precheck(prob) if i.code == "SECTION_CAPACITY_EXCEEDED"]
    assert msgs and "6A requires 58 weekly periods but only 48 instructional periods exist" in msgs[0]
    out = solve_timetable(prob, SolveParams(time_limit_seconds=20, num_workers=4))
    assert out.status == SolverStatus.INFEASIBLE and not out.entries


def test_13_no_eligible_teacher_is_reported_and_never_silently_dropped():
    spec = fx.small_school()
    for t in spec.teachers:
        if t.subject == "Science":
            t.sections = [2]  # nobody approved for 6A Science
    prob = fx.build_problem(spec)
    msgs = [i.message for i in precheck(prob) if i.code == "NO_ELIGIBLE_TEACHER"]
    assert any("No eligible teacher is available for 6A Science" in m for m in msgs)
    # bypassing the precheck: the solver must still refuse rather than drop the requirement
    out = solve_timetable(prob, SolveParams(time_limit_seconds=20, num_workers=4))
    assert out.status == SolverStatus.INFEASIBLE and not out.entries


def test_unqualified_subject_variant_of_no_eligible_teacher():
    spec = fx.small_school()
    spec.teachers = [t for t in spec.teachers if t.subject != "Hindi"]
    msgs = [i.message for i in precheck(fx.build_problem(spec)) if i.code == "NO_ELIGIBLE_TEACHER"]
    assert any("no teacher is assigned to this subject" in m for m in msgs)


def _tight_two_subject_spec():
    """6A needs Maths(2)+Science(2) but both teachers are free only on Monday P1-P3, so the section
    has 3 common slots for 4 lessons.  Every per-subject/per-teacher counting test passes."""
    spec = fx.small_school()
    spec.sections = {1: (6, "A")}
    spec.weekly = {"Mathematics": (2, 0), "Science": (2, 0)}
    spec.teachers = [fx.TeacherSpec(1, "Maths-T", "Mathematics", [1]), fx.TeacherSpec(2, "Sci-T", "Science", [1])]
    for t in spec.teachers:
        t.unavailable = [(d, None) for d in range(1, 6)] + [(0, p) for p in (5, 6, 7, 9, 10)]
    return spec


def test_precheck_misses_it_but_assumption_core_explains_it():
    prob = fx.build_problem(_tight_two_subject_spec())
    assert codes(prob) == set(), "precheck is only necessary conditions; it cannot see this one"
    out = solve_timetable(prob, SolveParams(time_limit_seconds=20, num_workers=4))
    assert out.status == SolverStatus.INFEASIBLE
    expl = explain_infeasibility(prob, time_limit_seconds=20)
    assert expl.proven_infeasible and expl.core
    text = " | ".join(expl.core)
    assert "6A Mathematics needs exactly 2" in text and "6A Science needs exactly 2" in text
    assert "availability" in text  # the availability pins are part of the conflict
    assert expl.core_is_minimal


def test_explanation_does_not_claim_a_conflict_when_model_is_feasible(small_problem):
    expl = explain_infeasibility(small_problem, time_limit_seconds=10)
    assert not expl.proven_infeasible and not expl.core
    assert "no explanation is claimed" in expl.note


def test_workload_core_names_the_teacher():
    spec = fx.small_school()
    for t in spec.teachers:
        if t.subject == "Physical Education":
            t.max_daily = 1
            t.max_weekly = 1  # 2 sections x 2 periods needed
    prob = fx.build_problem(spec)
    expl = explain_infeasibility(prob, time_limit_seconds=20)
    assert expl.proven_infeasible
    assert any("Teacher" in c and "maximum" in c for c in expl.core), expl.core
