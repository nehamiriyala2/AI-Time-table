"""Stage 7b - pre-solver validation and infeasibility explanation.

Two layers, with different strength of claim:

1. ``precheck``  - cheap arithmetic/eligibility tests.  Each reported *error* is
   a NECESSARY condition that is violated, so a model with an error is certainly
   infeasible.  The absence of errors proves nothing (it is not a feasibility
   proof) and the messages say so.

2. ``explain_infeasibility`` - assumption-based analysis.  Every relaxable
   requirement family is guarded by a literal; CP-SAT is asked to solve under
   all guards as assumptions and, when it proves INFEASIBLE, returns a subset
   (an unsatisfiable core) that is already contradictory.  A deletion filter
   then tries to shrink it; ``core_is_minimal`` says whether that finished
   within its time budget.  The core is a *sufficient* explanation - these
   requirements cannot all hold - but several different cores can exist, so it
   is one valid reason, not necessarily the only one.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ortools.sat.python import cp_model

from .domain import ProblemData, TeacherDef
from .solver import build_model

log = logging.getLogger("scheduling.diagnostics")


@dataclass
class Issue:
    code: str
    message: str
    severity: str = "error"  # "error" = certainly infeasible, "warning" = suspicious but not blocking
    details: Dict[str, object] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        return {"code": self.code, "severity": self.severity, "message": self.message, "details": self.details}


@dataclass
class InfeasibilityExplanation:
    ran: bool = False
    proven_infeasible: bool = False
    core: List[str] = field(default_factory=list)  # human-readable
    core_keys: List[str] = field(default_factory=list)
    core_is_minimal: bool = False
    note: str = ""

    def as_dict(self) -> Dict[str, object]:
        return self.__dict__.copy()


def teacher_weekly_capacity(problem: ProblemData, t: TeacherDef) -> int:
    """Upper bound on lessons t could teach: respects availability, daily and weekly caps."""
    teaching = problem.teaching_periods
    total = 0
    for d in problem.days:
        free = sum(1 for p in teaching if problem.teacher_available(t, d, p))
        total += min(t.max_daily, free)
    return min(total, t.max_weekly)


def precheck(problem: ProblemData) -> List[Issue]:
    issues: List[Issue] = []
    sections = problem.section_map()
    subjects = problem.subject_map()
    teaching = problem.teaching_periods

    if not problem.days:
        issues.append(Issue("NO_WORKING_DAYS", "No working days are configured."))
    if not teaching:
        issues.append(Issue("NO_TEACHING_PERIODS", "No teaching periods are configured."))
    if not problem.requirements:
        issues.append(Issue("NO_REQUIREMENTS", "No subject requirements are configured for any section."))
    if issues:
        return issues

    class_capacity = len(problem.days) * len(teaching)
    pairs = problem.adjacent_teaching_pairs()

    # section capacity --------------------------------------------------------
    per_section: Dict[int, int] = {}
    for r in problem.requirements:
        per_section[r.section_id] = per_section.get(r.section_id, 0) + r.weekly_periods
    for c, total in sorted(per_section.items()):
        if total > class_capacity:
            issues.append(Issue(
                "SECTION_CAPACITY_EXCEEDED",
                f"Section {sections[c].name} requires {total} weekly periods but only {class_capacity} "
                f"instructional periods exist ({len(problem.days)} days x {len(teaching)} teaching periods).",
                details={"section_id": c, "required": total, "capacity": class_capacity}))

    # per requirement ----------------------------------------------------------
    demand_by_subject: Dict[int, int] = {}
    teachers_by_subject: Dict[int, set] = {}
    for r in problem.requirements:
        c, s = r.section_id, r.subject_id
        demand_by_subject[s] = demand_by_subject.get(s, 0) + r.weekly_periods
        label = f"{sections[c].name} {subjects[s].name}"
        elig = problem.eligible_teachers(c, s)
        if r.weekly_periods > 0 and not elig:
            same_subject = [t for t in problem.teachers if t.subject_id == s]
            reason = ("no teacher is assigned to this subject" if not same_subject else
                      f"{len(same_subject)} teacher(s) teach {subjects[s].name} but none is approved for "
                      f"section {sections[c].name}")
            issues.append(Issue("NO_ELIGIBLE_TEACHER",
                                f"No eligible teacher is available for {label}: {reason}.",
                                details={"section_id": c, "subject_id": s}))
            continue
        teachers_by_subject.setdefault(s, set()).update(t.id for t in elig)
        if r.double_blocks and r.weekly_periods < 2 * r.double_blocks:
            issues.append(Issue("DOUBLE_EXCEEDS_WEEKLY",
                                f"{label}: {r.double_blocks} double period(s) need {2 * r.double_blocks} "
                                f"periods but only {r.weekly_periods} are required per week."))
        if r.double_blocks and not pairs:
            issues.append(Issue("DOUBLE_IMPOSSIBLE",
                                f"{label} needs double periods but no two teaching periods are adjacent."))
        if r.weekly_periods > class_capacity:
            issues.append(Issue("REQUIREMENT_EXCEEDS_CAPACITY",
                                f"{label} requires {r.weekly_periods} periods/week but a section has only "
                                f"{class_capacity} instructional periods."))
        caps = [teacher_weekly_capacity(problem, t) for t in elig]
        if problem.single_teacher_per_section_subject:
            best = max(caps) if caps else 0
            if best < r.weekly_periods:
                issues.append(Issue(
                    "SINGLE_TEACHER_CAPACITY",
                    f"{label} requires {r.weekly_periods} periods/week from a single teacher, but the "
                    f"most capable eligible teacher can give at most {best} (availability/daily/weekly limits).",
                    details={"section_id": c, "subject_id": s}))
        elif sum(caps) < r.weekly_periods:
            issues.append(Issue("ELIGIBLE_TEACHER_CAPACITY",
                                f"{label} requires {r.weekly_periods} periods/week but eligible teachers "
                                f"can give at most {sum(caps)} in total."))
        # eligible teachers' joint availability on the section's slots
        union = {(d, p) for t in elig for d in problem.days for p in teaching
                 if problem.teacher_available(t, d, p)}
        if len(union) < r.weekly_periods:
            issues.append(Issue("ELIGIBLE_TEACHER_AVAILABILITY",
                                f"{label} requires {r.weekly_periods} periods/week but eligible teachers are "
                                f"jointly available in only {len(union)} slots."))

    # subject-level aggregate capacity ------------------------------------------
    for s, demand in sorted(demand_by_subject.items()):
        tids = teachers_by_subject.get(s, set())
        tmap = problem.teacher_map()
        capacity = sum(teacher_weekly_capacity(problem, tmap[t]) for t in tids)
        if demand > capacity and tids:
            issues.append(Issue(
                "SUBJECT_TEACHER_CAPACITY",
                f"{subjects[s].name} requires {demand} weekly periods, but available teacher capacity is "
                f"only {capacity}.", details={"subject_id": s, "required": demand, "capacity": capacity}))

    # warnings --------------------------------------------------------------------
    required_subjects = {r.subject_id for r in problem.requirements}
    for t in problem.teachers:
        if t.subject_id not in required_subjects:
            issues.append(Issue("TEACHER_UNUSED", f"Teacher {t.name} teaches a subject no section requires.",
                                severity="warning"))
        if t.max_daily < 1 or t.max_weekly < 1:
            issues.append(Issue("TEACHER_ZERO_CAPACITY", f"Teacher {t.name} has a maximum workload of 0.",
                                severity="warning"))
    return issues


def has_blocking_issues(issues: List[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)


# ----------------------------------------------------------------------------
def _describe(problem: ProblemData, key: str) -> str:
    kind, *rest = key.split(":")
    ids = [int(x) for x in rest]
    sections, subjects, teachers = problem.section_map(), problem.subject_map(), problem.teacher_map()
    if kind == "req":
        c, s = ids
        r = next(r for r in problem.requirements if r.section_id == c and r.subject_id == s)
        return f"Weekly requirement: {sections[c].name} {subjects[s].name} needs exactly {r.weekly_periods} periods"
    if kind == "single":
        c, s = ids
        return f"One teacher per section-subject: {sections[c].name} {subjects[s].name}"
    if kind == "dbl":
        c, s = ids
        r = next(r for r in problem.requirements if r.section_id == c and r.subject_id == s)
        return f"Double periods: {sections[c].name} {subjects[s].name} needs {r.double_blocks} double block(s)"
    t = teachers[ids[0]]
    if kind == "tw":
        return f"Teacher {t.name}: weekly maximum {t.max_weekly}"
    if kind == "td":
        return f"Teacher {t.name}: daily maximum {t.max_daily}"
    if kind == "tc":
        return f"Teacher {t.name}: at most {t.max_consecutive} consecutive periods"
    if kind == "ta":
        return f"Teacher {t.name}: availability (unavailable slots)"
    return key


def explain_infeasibility(
    problem: ProblemData,
    *,
    time_limit_seconds: float = 20.0,
    minimise_core: bool = True,
) -> InfeasibilityExplanation:
    """Assumption-based explanation of an infeasible model (see module docstring)."""
    out = InfeasibilityExplanation(ran=True)
    started = time.perf_counter()
    try:
        built = build_model(problem, with_objective=False, diagnostic=True)
        keys = sorted(built.guards.literals)
        lit_of = built.guards.literals
        model = built.model
        model.AddAssumptions([lit_of[k] for k in keys])

        def run(limit: float):
            solver = cp_model.CpSolver()
            solver.parameters.max_time_in_seconds = max(0.5, limit)
            solver.parameters.num_workers = 1  # core extraction is most reliable single-threaded
            solver.parameters.random_seed = 1
            status = solver.Solve(model)
            return solver, status

        solver, status = run(time_limit_seconds * 0.5)
        if status != cp_model.INFEASIBLE:
            out.note = ("Assumption-based analysis could not prove infeasibility "
                        f"(solver status {solver.StatusName(status)}); no explanation is claimed.")
            return out
        out.proven_infeasible = True
        idx_to_key = {lit_of[k].Index(): k for k in keys}
        core = [idx_to_key[i] for i in solver.SufficientAssumptionsForInfeasibility() if i in idx_to_key]
        if not core:
            out.note = ("The model is infeasible even with every guarded requirement relaxed - the conflict "
                        "lies in the physical slot structure (teacher/section clashes, breaks).")
            return out

        minimal = False
        if minimise_core and len(core) > 1:
            budget_end = started + time_limit_seconds
            minimal = True
            current = list(core)
            for k in list(core):
                remaining = budget_end - time.perf_counter()
                if remaining <= 0.5:
                    minimal = False
                    break
                trial = [x for x in current if x != k]
                model.ClearAssumptions()
                model.AddAssumptions([lit_of[x] for x in trial])
                s2, st2 = run(min(remaining, 5.0))
                if st2 == cp_model.INFEASIBLE:
                    current = trial
                elif st2 != cp_model.OPTIMAL and st2 != cp_model.FEASIBLE:
                    minimal = False  # unknown: cannot conclude k is needed
            core = current
        else:
            minimal = len(core) == 1
        out.core_keys = core
        out.core = [_describe(problem, k) for k in core]
        out.core_is_minimal = minimal
        out.note = ("These requirements cannot all be satisfied together. "
                    + ("The set is minimal: relaxing any one of them makes this particular conflict disappear."
                       if minimal else
                       "The set is a valid infeasible subset but may not be minimal (time budget)."))
    except Exception as exc:  # diagnostics must never take generation down
        log.exception("infeasibility analysis failed")
        out.note = f"Infeasibility analysis failed: {exc}"
    return out
