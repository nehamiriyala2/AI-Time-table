"""Stage 3a - decision-variable creation.

Variables are created ONLY for feasible (teacher, section, subject) triples and
only for slots that are teaching periods on working days where the teacher is
available.  This is what enforces constraints C, D, F and H *structurally*: an
impossible assignment simply has no variable.  (The independent validator
re-checks all of this from the finished timetable and does not rely on it.)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import DefaultDict, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from .domain import ProblemData, RequirementDef

XKey = Tuple[int, int, int, int, int]  # t, c, s, d, p
TCS = Tuple[int, int, int]


@dataclass
class VariableSet:
    x: Dict[XKey, cp_model.IntVar] = field(default_factory=dict)
    y: Dict[XKey, cp_model.IntVar] = field(default_factory=dict)  # double-block starts
    a: Dict[TCS, cp_model.IntVar] = field(default_factory=dict)  # teacher-of-(c,s)
    # indexes ----------------------------------------------------------------
    by_teacher_slot: DefaultDict[Tuple[int, int, int], List[cp_model.IntVar]] = field(
        default_factory=lambda: defaultdict(list))
    by_section_slot: DefaultDict[Tuple[int, int, int], List[cp_model.IntVar]] = field(
        default_factory=lambda: defaultdict(list))
    by_req: DefaultDict[Tuple[int, int], List[cp_model.IntVar]] = field(
        default_factory=lambda: defaultdict(list))
    by_req_slot: DefaultDict[Tuple[int, int, int, int], List[cp_model.IntVar]] = field(
        default_factory=lambda: defaultdict(list))
    by_teacher: DefaultDict[int, List[cp_model.IntVar]] = field(default_factory=lambda: defaultdict(list))
    by_teacher_day: DefaultDict[Tuple[int, int], List[cp_model.IntVar]] = field(
        default_factory=lambda: defaultdict(list))
    #: unavailable-slot variables, only created in diagnostic mode (see below)
    forbidden: Dict[XKey, cp_model.IntVar] = field(default_factory=dict)

    @property
    def num_x(self) -> int:
        return len(self.x)


def requirement_has_candidates(problem: ProblemData, req: RequirementDef) -> bool:
    return bool(problem.eligible_teachers(req.section_id, req.subject_id))


def build_variables(
    model: cp_model.CpModel,
    problem: ProblemData,
    *,
    include_unavailable: bool = False,
) -> VariableSet:
    """Create X, Y and A variables.

    ``include_unavailable`` is used only by the infeasibility diagnostics: it
    also creates variables for slots where the teacher is unavailable (kept in
    ``VariableSet.forbidden`` and later pinned to 0 under an assumption literal)
    so that "teacher availability" can appear in an unsat core.
    """
    vs = VariableSet()
    teaching = problem.teaching_periods
    pairs = set(problem.adjacent_teaching_pairs())

    for req in problem.requirements:
        if req.weekly_periods <= 0:
            continue
        for teacher in problem.eligible_teachers(req.section_id, req.subject_id):
            t, c, s = teacher.id, req.section_id, req.subject_id
            vs.a[(t, c, s)] = model.NewBoolVar(f"A_{t}_{c}_{s}")
            for d in problem.days:
                for p in teaching:
                    available = problem.teacher_available(teacher, d, p)
                    if not available and not include_unavailable:
                        continue
                    key = (t, c, s, d, p)
                    v = model.NewBoolVar(f"X_{t}_{c}_{s}_{d}_{p}")
                    if available:
                        vs.x[key] = v
                        vs.by_teacher_slot[(t, d, p)].append(v)
                        vs.by_section_slot[(c, d, p)].append(v)
                        vs.by_req[(c, s)].append(v)
                        vs.by_req_slot[(c, s, d, p)].append(v)
                        vs.by_teacher[t].append(v)
                        vs.by_teacher_day[(t, d)].append(v)
                    else:
                        vs.forbidden[key] = v
                        # also needs to take part in clash sums so the pin is meaningful
                        vs.by_teacher_slot[(t, d, p)].append(v)
                        vs.by_section_slot[(c, d, p)].append(v)
                        vs.by_req[(c, s)].append(v)
                        vs.by_req_slot[(c, s, d, p)].append(v)
                        vs.by_teacher[t].append(v)
                        vs.by_teacher_day[(t, d)].append(v)
                        vs.x[key] = v

            if req.double_blocks > 0:
                for d in problem.days:
                    for (p, q) in sorted(pairs):
                        k1, k2 = (t, c, s, d, p), (t, c, s, d, q)
                        if k1 in vs.x and k2 in vs.x:
                            vs.y[k1] = model.NewBoolVar(f"Y_{t}_{c}_{s}_{d}_{p}")
    return vs
