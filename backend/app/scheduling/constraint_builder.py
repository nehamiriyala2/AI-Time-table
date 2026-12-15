"""Stage 3b - hard constraints.

Mapping of the specification's hard constraints to this module:

  A teacher clash          -> _teacher_clashes   (AtMostOne per teacher/day/period)
  B section clash          -> _section_clashes   (AtMostOne per section/day/period)
  C subject eligibility    -> structural (variable_builder: only subject(t)=s triples exist)
  D section eligibility    -> structural (variable_builder: only approved sections)
  E weekly requirements    -> _weekly_requirements (== weekly_periods, exactly)
  F teacher availability   -> structural; pinned to 0 under a guard in diagnostic mode
  G workload               -> _teacher_workload (daily, weekly, consecutive cap)
  H break/lunch            -> structural (no variable on non-teaching periods)
  I period capacity        -> follows from B + structural H; also pre-checked in diagnostics
  J double periods         -> _double_periods

Diagnostic mode: every *relaxable* family is enforced only under a per-group
"guard" literal.  Solving with all guards as assumptions lets CP-SAT return a
subset of guards that is already contradictory (an unsatisfiable core), which
diagnostics.py turns into a human-readable explanation.  Physical clash
constraints A/B are never guarded - they are not "requirements" anyone can drop.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ortools.sat.python import cp_model

from .domain import ProblemData
from .variable_builder import VariableSet


class Guards:
    """Lazily creates one Boolean guard literal per named constraint group."""

    def __init__(self, model: cp_model.CpModel, enabled: bool) -> None:
        self._model = model
        self.enabled = enabled
        self.literals: Dict[str, cp_model.IntVar] = {}

    def __call__(self, key: str) -> List[cp_model.IntVar]:
        if not self.enabled:
            return []
        if key not in self.literals:
            self.literals[key] = self._model.NewBoolVar(f"guard[{key}]")
        return [self.literals[key]]


@dataclass
class ConstraintStats:
    counts: Dict[str, int] = field(default_factory=lambda: defaultdict(int))


def _enforce(ct, lits: List[cp_model.IntVar]):
    if lits:
        ct.OnlyEnforceIf(lits)
    return ct


def build_constraints(
    model: cp_model.CpModel,
    problem: ProblemData,
    vs: VariableSet,
    guards: Optional[Guards] = None,
) -> ConstraintStats:
    guards = guards or Guards(model, enabled=False)
    stats = ConstraintStats()
    _teacher_clashes(model, vs, stats)
    _section_clashes(model, vs, stats)
    _weekly_requirements(model, problem, vs, guards, stats)
    _single_teacher(model, problem, vs, guards, stats)
    _teacher_workload(model, problem, vs, guards, stats)
    _double_periods(model, problem, vs, guards, stats)
    _pin_unavailable(model, vs, guards, stats)
    _pinned_lessons(model, problem, vs, stats)
    return stats


# --- A ---------------------------------------------------------------------
def _teacher_clashes(model, vs: VariableSet, stats: ConstraintStats) -> None:
    for _, lits in vs.by_teacher_slot.items():
        if len(lits) > 1:
            model.AddAtMostOne(lits)
            stats.counts["A_teacher_clash"] += 1


# --- B ---------------------------------------------------------------------
def _section_clashes(model, vs: VariableSet, stats: ConstraintStats) -> None:
    for _, lits in vs.by_section_slot.items():
        if len(lits) > 1:
            model.AddAtMostOne(lits)
            stats.counts["B_section_clash"] += 1


# --- E ---------------------------------------------------------------------
def _weekly_requirements(model, problem, vs, guards, stats) -> None:
    for req in problem.requirements:
        lits = vs.by_req.get((req.section_id, req.subject_id), [])
        if req.weekly_periods <= 0 and not lits:
            continue
        # With no candidate variables this becomes `0 == weekly`, i.e. a guarded
        # contradiction - requirements are never silently dropped.
        ct = model.Add(sum(lits) == req.weekly_periods)
        _enforce(ct, guards(f"req:{req.section_id}:{req.subject_id}"))
        stats.counts["E_weekly_requirement"] += 1


def _single_teacher(model, problem, vs, guards, stats) -> None:
    """Each (section, subject) is taught by exactly one teacher (configurable)."""
    by_tcs: Dict[tuple, list] = defaultdict(list)
    for (t, c, s, _d, _p), v in vs.x.items():
        by_tcs[(t, c, s)].append(v)
    weekly = {(r.section_id, r.subject_id): r.weekly_periods for r in problem.requirements}
    for (t, c, s), lits in by_tcs.items():
        # X may only be used when t is the chosen teacher of (c, s)
        model.Add(sum(lits) <= weekly[(c, s)] * vs.a[(t, c, s)])
    if not problem.single_teacher_per_section_subject:
        return
    per_cs: Dict[tuple, list] = defaultdict(list)
    for (t, c, s), a in vs.a.items():
        per_cs[(c, s)].append(a)
    for (c, s), alist in per_cs.items():
        ct = model.Add(sum(alist) == 1)
        _enforce(ct, guards(f"single:{c}:{s}"))
        stats.counts["single_teacher"] += 1


# --- G ---------------------------------------------------------------------
def _teacher_workload(model, problem, vs, guards, stats) -> None:
    teaching = set(problem.teaching_periods)
    for teacher in problem.teachers:
        t = teacher.id
        if t not in vs.by_teacher:
            continue
        ct = model.Add(sum(vs.by_teacher[t]) <= teacher.max_weekly)
        _enforce(ct, guards(f"tw:{t}"))
        stats.counts["G_weekly_load"] += 1
        for d in problem.days:
            lits = vs.by_teacher_day.get((t, d), [])
            if lits:
                ct = model.Add(sum(lits) <= teacher.max_daily)
                _enforce(ct, guards(f"td:{t}"))
                stats.counts["G_daily_load"] += 1
            k = teacher.max_consecutive
            if k is not None and k >= 1:
                # windows of k+1 back-to-back teaching periods may hold at most k lessons
                for start in sorted(teaching):
                    window = list(range(start, start + k + 1))
                    if not all(w in teaching for w in window):
                        continue
                    busy = [v for w in window for v in vs.by_teacher_slot.get((t, d, w), [])]
                    if len(busy) > k:
                        ct = model.Add(sum(busy) <= k)
                        _enforce(ct, guards(f"tc:{t}"))
                        stats.counts["G_consecutive"] += 1


# --- J ---------------------------------------------------------------------
def _double_periods(model, problem, vs, guards, stats) -> None:
    ys_by_req: Dict[tuple, list] = defaultdict(list)
    for (t, c, s, d, p), y in vs.y.items():
        # a double block at (p, p+1) needs both periods taught by t to c
        model.Add(vs.x[(t, c, s, d, p)] >= y)
        model.Add(vs.x[(t, c, s, d, p + 1)] >= y)
        ys_by_req[(c, s)].append(y)
        nxt = vs.y.get((t, c, s, d, p + 1))
        if nxt is not None:
            model.AddAtMostOne([y, nxt])  # blocks may not overlap
        stats.counts["J_double_link"] += 1
    for req in problem.requirements:
        if req.double_blocks <= 0:
            continue
        ys = ys_by_req.get((req.section_id, req.subject_id), [])
        ct = model.Add(sum(ys) == req.double_blocks)
        _enforce(ct, guards(f"dbl:{req.section_id}:{req.subject_id}"))
        stats.counts["J_double_count"] += 1


# --- F (diagnostic mode only) ---------------------------------------------
def _pin_unavailable(model, vs, guards, stats) -> None:
    for (t, _c, _s, _d, _p), v in vs.forbidden.items():
        ct = model.Add(v == 0)
        _enforce(ct, guards(f"ta:{t}"))
        stats.counts["F_availability_pin"] += 1


class PinnedLessonError(Exception):
    """A lesson that must be kept no longer fits the current configuration."""


# --- scoped generation -------------------------------------------------------
def _pinned_lessons(model, problem, vs, stats) -> None:
    """Lessons of classes that are not being regenerated are reproduced exactly (never relaxed)."""
    blocks: Dict[str, int] = {}
    for e in problem.pinned:
        key = (e.teacher_id, e.section_id, e.subject_id, e.day, e.period)
        if key not in vs.x:
            raise PinnedLessonError(
                f"An existing lesson (section {e.section_id}, subject {e.subject_id}, day {e.day}, period "
                f"{e.period}) can no longer be kept: its teacher is not eligible or not available then. "
                f"Regenerate the whole school instead.")
        model.Add(vs.x[key] == 1)
        stats.counts["pinned_lesson"] += 1
        if e.block_key is not None:
            blocks[e.block_key] = min(blocks.get(e.block_key, e.period), e.period)
    for e in problem.pinned:
        if e.block_key is not None and e.period == blocks[e.block_key]:
            y = vs.y.get((e.teacher_id, e.section_id, e.subject_id, e.day, e.period))
            if y is not None:
                model.Add(y == 1)
