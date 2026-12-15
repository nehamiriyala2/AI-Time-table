"""Stage 7a - soft constraints and the weighted objective (minimise total penalty).

Hard constraints are never part of the objective: they are constraints, so no
amount of soft-constraint improvement can buy a hard violation.

HOW THE WEIGHTS WERE CHOSEN (honest description - they are defaults, not truth)
---------------------------------------------------------------------------
The weights are a *ranking of how bad a defect is in a school*, expressed on a
common integer scale so that one occurrence of a more serious defect outweighs
a few occurrences of a lighter one:

  principal_preference   x weight given by the principal (default 1) * 15
        The principal explicitly asked for it, so it ranks highest.
  same_subject_adjacent  20 per occurrence  - pedagogically the most commonly
        complained-about defect (two periods of the same subject back to back,
        unless the subject is configured to allow it or it is a planned double).
  subject_spread         10 per extra lesson beyond the even daily share
  difficult_subjects      8 per extra hard-subject lesson beyond the even daily share
  teacher_long_run        8 per lesson beyond `long_run_threshold` back-to-back
  teacher_peak_load       5 per lesson on a teacher's busiest day (pushes daily
        load towards even; weekly total is fixed by the requirements)
  teacher_free_period     4 per day on which a teacher has no free period

These numbers have NOT been tuned against real school data.  They are meant to
be overridden per request (GenerateRequest.weights).  The reported objective
value is only meaningful relative to the same weights.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ortools.sat.python import cp_model

from .domain import PreferenceKind, ProblemData
from .variable_builder import VariableSet

DEFAULT_WEIGHTS: Dict[str, int] = {
    "principal_preference": 15,
    "same_subject_adjacent": 20,
    "subject_spread": 10,
    "difficult_subjects": 8,
    "teacher_long_run": 8,
    "teacher_peak_load": 5,
    "teacher_free_period": 4,
}
LONG_RUN_THRESHOLD = 3  # more than this many back-to-back lessons is penalised
DIFFICULT_LEVEL = 3


@dataclass
class ObjectiveInfo:
    terms: Dict[str, List[cp_model.LinearExpr]] = field(default_factory=lambda: defaultdict(list))
    weights: Dict[str, int] = field(default_factory=dict)
    # term name -> list of penalty variables so the solved value of each goal can be reported
    penalty_vars: Dict[str, List[cp_model.IntVar]] = field(default_factory=lambda: defaultdict(list))


def build_objective(
    model: cp_model.CpModel,
    problem: ProblemData,
    vs: VariableSet,
    weights: Optional[Dict[str, int]] = None,
) -> ObjectiveInfo:
    w = dict(DEFAULT_WEIGHTS)
    if weights:
        unknown = set(weights) - set(w)
        if unknown:
            raise ValueError(f"Unknown objective weight(s): {sorted(unknown)}")
        w.update(weights)
    info = ObjectiveInfo(weights=w)
    teaching = problem.teaching_periods
    days = problem.days
    subj = problem.subject_map()
    sections = problem.section_map()

    # occupancy of (section, subject) at (day, period)
    def occ(c: int, s: int, d: int, p: int):
        return vs.by_req_slot.get((c, s, d, p), [])

    y_index: Dict[tuple, list] = defaultdict(list)
    for (_t, c, s, d, p), y in vs.y.items():
        y_index[(c, s, d, p)].append(y)

    # 1. same subject in consecutive periods (planned doubles are exempt) -----
    if w["same_subject_adjacent"]:
        for (c, s) in vs.by_req:
            if subj[s].allow_consecutive:
                continue
            for d in days:
                for (p, q) in problem.adjacent_teaching_pairs():
                    a, b = occ(c, s, d, p), occ(c, s, d, q)
                    if not a or not b:
                        continue
                    pen = model.NewBoolVar(f"adj_{c}_{s}_{d}_{p}")
                    ys = y_index.get((c, s, d, p), [])
                    model.Add(pen >= sum(a) + sum(b) - 1 - sum(ys))
                    info.penalty_vars["same_subject_adjacent"].append(pen)

    # 2. spread each subject across the week --------------------------------
    if w["subject_spread"]:
        for req in problem.requirements:
            c, s = req.section_id, req.subject_id
            if (c, s) not in vs.by_req:
                continue
            cap = -(-req.weekly_periods // max(1, len(days)))  # ceil
            if req.double_blocks:
                cap = max(cap, 2)
            for d in days:
                lits = [v for p in teaching for v in occ(c, s, d, p)]
                if len(lits) <= cap:
                    continue
                ex = model.NewIntVar(0, len(lits), f"spread_{c}_{s}_{d}")
                model.Add(ex >= sum(lits) - cap)
                info.penalty_vars["subject_spread"].append(ex)

    # 6. avoid stacking difficult subjects on one day ------------------------
    if w["difficult_subjects"]:
        hard_by_section: Dict[int, List[int]] = defaultdict(list)
        for (c, s) in vs.by_req:
            if subj[s].difficulty >= DIFFICULT_LEVEL:
                hard_by_section[c].append(s)
        weekly = {(r.section_id, r.subject_id): r.weekly_periods for r in problem.requirements}
        for c, hard_subjects in hard_by_section.items():
            total = sum(weekly[(c, s)] for s in hard_subjects)
            cap = -(-total // max(1, len(days)))
            for d in days:
                lits = [v for s in hard_subjects for p in teaching for v in occ(c, s, d, p)]
                if len(lits) <= cap:
                    continue
                ex = model.NewIntVar(0, len(lits), f"hard_{c}_{d}")
                model.Add(ex >= sum(lits) - cap)
                info.penalty_vars["difficult_subjects"].append(ex)

    # 3 + 4 + 5. teacher balance, long runs, free periods ----------------------
    for teacher in problem.teachers:
        t = teacher.id
        if t not in vs.by_teacher:
            continue
        if w["teacher_peak_load"]:
            peak = model.NewIntVar(0, len(teaching), f"peak_{t}")  # domain must not double as a hard cap
            for d in days:
                lits = vs.by_teacher_day.get((t, d), [])
                if lits:
                    model.Add(peak >= sum(lits))
            info.penalty_vars["teacher_peak_load"].append(peak)
        if w["teacher_long_run"]:
            k = LONG_RUN_THRESHOLD
            for d in days:
                for start in teaching:
                    window = list(range(start, start + k + 1))
                    if not all(x in teaching for x in window):
                        continue
                    busy = [v for x in window for v in vs.by_teacher_slot.get((t, d, x), [])]
                    if len(busy) <= k:
                        continue
                    ex = model.NewIntVar(0, 1, f"run_{t}_{d}_{start}")
                    model.Add(ex >= sum(busy) - k)
                    info.penalty_vars["teacher_long_run"].append(ex)
        if w["teacher_free_period"] and len(teaching) > 0:
            for d in days:
                lits = vs.by_teacher_day.get((t, d), [])
                if len(lits) < len(teaching):
                    continue
                full = model.NewBoolVar(f"nofree_{t}_{d}")
                model.Add(sum(lits) >= len(teaching)).OnlyEnforceIf(full)
                model.Add(sum(lits) <= len(teaching) - 1).OnlyEnforceIf(full.Not())
                info.penalty_vars["teacher_free_period"].append(full)

    # 7. principal-defined preferences ---------------------------------------
    if w["principal_preference"]:
        for pref in problem.preferences:
            matched: List[cp_model.IntVar] = []
            for (t, c, s, d, p), v in vs.x.items():
                if pref.section_id is not None and pref.section_id != c:
                    continue
                if pref.subject_id is not None and pref.subject_id != s:
                    continue
                if pref.day is not None and pref.day != d:
                    continue
                if pref.period is not None and pref.period != p:
                    continue
                matched.append(v)
            if not matched:
                continue
            scale = w["principal_preference"] * max(1, pref.weight)
            expr = sum(matched)
            if pref.kind == PreferenceKind.AVOID:
                info.terms["principal_preference"].append(scale * expr)
            else:
                info.terms["principal_preference"].append(-scale * expr)

    # assemble ---------------------------------------------------------------
    objective = []
    for name, pens in info.penalty_vars.items():
        objective.append(w[name] * sum(pens))
    for name, exprs in info.terms.items():
        objective.extend(exprs)
    if objective:
        model.Minimize(sum(objective))
    return info
