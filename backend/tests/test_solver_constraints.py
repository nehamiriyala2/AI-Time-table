"""Hard-constraint tests on solver output.  Every assertion recomputes the rule from the raw
entries (not through validator.py), and the validator is asserted to agree."""
from collections import Counter, defaultdict

from app.scheduling.domain import PeriodKind
from app.scheduling.validator import validate_timetable, format_report

NON_TEACHING = lambda prob: {p.number for p in prob.periods if p.kind != PeriodKind.TEACHING}


def test_solver_reports_optimal_or_feasible_and_validator_agrees(full_problem, full_solution):
    rep = validate_timetable(full_problem, full_solution.entries)
    assert rep.is_valid, format_report(rep)
    assert full_solution.status.value in ("OPTIMAL", "FEASIBLE")
    assert full_solution.proven_optimal == (full_solution.status.value == "OPTIMAL")


def test_01_same_teacher_never_teaches_two_classes_at_once(full_solution):
    slots = Counter((e.teacher_id, e.day, e.period) for e in full_solution.entries)
    assert max(slots.values()) == 1


def test_02_one_class_never_has_two_subjects_at_once(full_solution):
    slots = Counter((e.section_id, e.day, e.period) for e in full_solution.entries)
    assert max(slots.values()) == 1


def test_03_and_04_only_eligible_available_teachers(full_problem, full_solution):
    teachers = full_problem.teacher_map()
    for e in full_solution.entries:
        t = teachers[e.teacher_id]
        assert t.subject_id == e.subject_id, "subject eligibility (C)"
        assert e.section_id in t.eligible_sections, "section eligibility (D)"
        assert (e.day, e.period) not in t.unavailable, "availability (F)"
    # the fixture really contains unavailability, so the check above is not vacuous
    assert any(t.unavailable for t in teachers.values())


def test_05_weekly_requirements_exact(full_problem, full_solution):
    got = Counter((e.section_id, e.subject_id) for e in full_solution.entries)
    for r in full_problem.requirements:
        assert got[(r.section_id, r.subject_id)] == r.weekly_periods
    assert len(got) == len(full_problem.requirements)


def test_06_teacher_daily_workload(full_problem, full_solution):
    per = Counter((e.teacher_id, e.day) for e in full_solution.entries)
    teachers = full_problem.teacher_map()
    assert all(n <= teachers[t].max_daily for (t, _), n in per.items())


def test_07_teacher_weekly_workload_and_consecutive_limit(full_problem, full_solution):
    teachers = full_problem.teacher_map()
    weekly = Counter(e.teacher_id for e in full_solution.entries)
    assert all(n <= teachers[t].max_weekly for t, n in weekly.items())
    by = defaultdict(list)
    for e in full_solution.entries:
        by[(e.teacher_id, e.day)].append(e.period)
    for (t, _), ps in by.items():
        run = best = 0
        prev = None
        for p in sorted(ps):
            run = run + 1 if prev is not None and p == prev + 1 else 1
            best, prev = max(best, run), p
        assert best <= teachers[t].max_consecutive


def test_08_breaks_and_lunch_stay_empty(full_problem, full_solution):
    bad = NON_TEACHING(full_problem)
    assert bad == {4, 8}
    assert not [e for e in full_solution.entries if e.period in bad]


def test_09_double_periods_are_consecutive(full_problem, full_solution):
    lab = next(s.id for s in full_problem.subjects if s.name == "Computer Lab")
    blocks = defaultdict(list)
    for e in full_solution.entries:
        if e.block_key:
            blocks[e.block_key].append(e)
    assert len(blocks) == len(full_problem.sections)  # one double per section
    teaching = {p.number for p in full_problem.periods if p.kind == PeriodKind.TEACHING}
    for key, lst in blocks.items():
        a, b = sorted(lst, key=lambda x: x.period)
        assert len(lst) == 2 and b.period == a.period + 1
        assert a.period in teaching and b.period in teaching  # never straddles a break
        assert (a.section_id, a.subject_id, a.teacher_id, a.day) == (b.section_id, b.subject_id, b.teacher_id, b.day)
        assert a.subject_id == lab


def test_10_all_sections_scheduled_simultaneously(full_problem, full_solution):
    assert len(full_problem.sections) == 10
    sections_with_lessons = {e.section_id for e in full_solution.entries}
    assert sections_with_lessons == {s.id for s in full_problem.sections}
    # sections genuinely share teachers/time: some teacher teaches >1 section in the week
    secs_per_teacher = defaultdict(set)
    for e in full_solution.entries:
        secs_per_teacher[e.teacher_id].add(e.section_id)
    assert max(len(v) for v in secs_per_teacher.values()) > 1


def test_single_teacher_per_section_subject(full_solution):
    ts = defaultdict(set)
    for e in full_solution.entries:
        ts[(e.section_id, e.subject_id)].add(e.teacher_id)
    assert all(len(v) == 1 for v in ts.values())


def test_soft_goals_observed_on_easy_instance(full_solution):
    """Not a hard guarantee: on this slack instance the optimiser reaches zero for these goals."""
    g = full_solution.goal_penalties
    assert g.get("same_subject_adjacent", 0) == 0
    assert g.get("subject_spread", 0) == 0


def test_deterministic_with_single_worker_and_fixed_seed(small_problem):
    from app.scheduling.solver import SolveParams, solve_timetable
    p = SolveParams(time_limit_seconds=30, num_workers=1, random_seed=123)
    a, b = solve_timetable(small_problem, p), solve_timetable(small_problem, p)
    assert a.status.has_solution and a.entries == b.entries


def test_principal_preferences_change_the_outcome(small_problem):
    """Non-vacuous by construction: the avoided slot is one the unconstrained baseline actually uses,
    and the preferred slot is one it does not."""
    import dataclasses
    from app.scheduling.domain import PreferenceDef, PreferenceKind
    from app.scheduling.solver import SolveParams, solve_timetable
    math = next(s.id for s in small_problem.subjects if s.name == "Mathematics")
    params = SolveParams(time_limit_seconds=30, num_workers=1, random_seed=7)

    def maths_at(out, period):
        return sum(1 for e in out.entries if e.section_id == 1 and e.subject_id == math and e.period == period)

    base = solve_timetable(small_problem, params)
    used = Counter(e.period for e in base.entries if e.section_id == 1 and e.subject_id == math)
    busy_period = next(iter(used))
    idle_period = next(p for p in (1, 2, 3, 5, 6, 7, 9, 10) if used[p] == 0)

    avoid = dataclasses.replace(small_problem, _cache={}, preferences=(
        PreferenceDef(1, math, None, busy_period, PreferenceKind.AVOID, 5),))
    out = solve_timetable(avoid, params)
    assert out.status.has_solution and maths_at(out, busy_period) == 0
    assert validate_timetable(avoid, out.entries).is_valid

    prefer = dataclasses.replace(small_problem, _cache={}, preferences=(
        PreferenceDef(1, math, None, idle_period, PreferenceKind.PREFER, 5),))
    out = solve_timetable(prefer, params)
    assert out.status.has_solution and maths_at(out, idle_period) >= 4
    assert validate_timetable(prefer, out.entries).is_valid


def test_workload_caps_bind_against_a_strong_opposing_preference():
    """Non-vacuous workload test.  The principal PREFERS all Telugu lessons on Monday (reward >> any
    balancing penalty), so only the hard caps (daily 3, consecutive 2) can stop the teacher from being
    packed into Monday.  Removing the workload constraints makes this fail."""
    from app.scheduling.solver import SolveParams, solve_timetable
    from tests import fixtures as fx
    spec = fx.small_school()
    spec.weekly = {"Telugu": (5, 0)}
    spec.teachers = [fx.TeacherSpec(1, "Telugu-T", "Telugu", [1, 2], max_daily=3, max_weekly=10, max_consecutive=2)]
    spec.prefs = [{"subject": "Telugu", "day": 0, "kind": "PREFER", "weight": 5}]
    prob = fx.build_problem(spec)
    out = solve_timetable(prob, SolveParams(time_limit_seconds=30, num_workers=8, random_seed=3))
    assert out.status.has_solution
    monday = sorted(e.period for e in out.entries if e.day == 0)
    assert len(monday) == 3, "the daily cap of 3 should be exactly saturated by the preference"
    runs = [monday[i + 2] - monday[i] for i in range(len(monday) - 2)]
    assert all(r != 2 for r in runs), f"three back-to-back lessons {monday} break max_consecutive=2"
    assert len(out.entries) == 10  # weekly == max_weekly exactly
    assert validate_timetable(prob, out.entries).is_valid
