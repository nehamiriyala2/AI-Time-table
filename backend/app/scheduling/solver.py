"""Stage 4 - CP-SAT model assembly and solving.

``solve_timetable`` is a plain synchronous function (CPU bound).  The service
layer runs it in a worker thread so the FastAPI event loop is never blocked.
It never touches the database.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

from ortools.sat.python import cp_model

from .constraint_builder import ConstraintStats, Guards, build_constraints
from .domain import EntryRecord, ProblemData
from .objective_builder import ObjectiveInfo, build_objective
from .variable_builder import VariableSet, build_variables

log = logging.getLogger("scheduling.solver")


class SolverStatus(str, Enum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    MODEL_INVALID = "MODEL_INVALID"
    ERROR = "ERROR"  # unexpected exception inside the solver wrapper (not a CP-SAT status)

    @property
    def has_solution(self) -> bool:
        return self in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE)


_STATUS_MAP = {
    cp_model.OPTIMAL: SolverStatus.OPTIMAL,
    cp_model.FEASIBLE: SolverStatus.FEASIBLE,
    cp_model.INFEASIBLE: SolverStatus.INFEASIBLE,
    cp_model.UNKNOWN: SolverStatus.UNKNOWN,
    cp_model.MODEL_INVALID: SolverStatus.MODEL_INVALID,
}


@dataclass(frozen=True)
class SolveParams:
    time_limit_seconds: float = 30.0
    num_workers: int = 8
    random_seed: int = 42
    weights: Optional[Dict[str, int]] = None
    log_search_progress: bool = False


@dataclass
class SolveOutcome:
    status: SolverStatus
    entries: List[EntryRecord] = field(default_factory=list)
    objective_value: Optional[float] = None
    best_bound: Optional[float] = None
    wall_time_seconds: float = 0.0
    message: str = ""
    stats: Dict[str, object] = field(default_factory=dict)
    goal_penalties: Dict[str, int] = field(default_factory=dict)

    @property
    def proven_optimal(self) -> bool:
        """Only true when CP-SAT itself returned OPTIMAL."""
        return self.status == SolverStatus.OPTIMAL


@dataclass
class BuiltModel:
    model: cp_model.CpModel
    vars: VariableSet
    constraint_stats: ConstraintStats
    guards: Guards
    objective: Optional[ObjectiveInfo]


def build_model(
    problem: ProblemData,
    *,
    weights: Optional[Dict[str, int]] = None,
    with_objective: bool = True,
    diagnostic: bool = False,
) -> BuiltModel:
    model = cp_model.CpModel()
    vs = build_variables(model, problem, include_unavailable=diagnostic)
    guards = Guards(model, enabled=diagnostic)
    cstats = build_constraints(model, problem, vs, guards)
    objective = build_objective(model, problem, vs, weights) if with_objective else None
    return BuiltModel(model, vs, cstats, guards, objective)


def extract_entries(problem: ProblemData, vs: VariableSet, solver: cp_model.CpSolver) -> List[EntryRecord]:
    entries: List[EntryRecord] = []
    active_y = {k for k, y in vs.y.items() if solver.BooleanValue(y)}
    for (t, c, s, d, p), v in vs.x.items():
        if not solver.BooleanValue(v):
            continue
        block_key = None
        if (t, c, s, d, p) in active_y:
            block_key = f"{c}-{s}-{d}-{p}"
        elif (t, c, s, d, p - 1) in active_y:
            block_key = f"{c}-{s}-{d}-{p - 1}"
        entries.append(EntryRecord(section_id=c, subject_id=s, teacher_id=t, day=d, period=p,
                                   block_key=block_key))
    entries.sort(key=lambda e: (e.section_id, e.day, e.period))
    return entries


def solve_timetable(problem: ProblemData, params: SolveParams = SolveParams()) -> SolveOutcome:
    started = time.perf_counter()
    try:
        built = build_model(problem, weights=params.weights)
    except Exception as exc:  # bad weights, malformed input ...
        log.exception("model construction failed")
        return SolveOutcome(SolverStatus.ERROR, message=f"Model construction failed: {exc}",
                            wall_time_seconds=time.perf_counter() - started)

    validation_error = built.model.Validate()
    if validation_error:
        log.error("CP-SAT model invalid: %s", validation_error)
        return SolveOutcome(SolverStatus.MODEL_INVALID, message=validation_error,
                            wall_time_seconds=time.perf_counter() - started)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(params.time_limit_seconds)
    solver.parameters.num_workers = int(params.num_workers)
    solver.parameters.random_seed = int(params.random_seed)
    solver.parameters.log_search_progress = params.log_search_progress

    try:
        raw = solver.Solve(built.model)
    except Exception as exc:
        log.exception("CP-SAT raised")
        return SolveOutcome(SolverStatus.ERROR, message=f"Solver raised an exception: {exc}",
                            wall_time_seconds=time.perf_counter() - started)

    status = _STATUS_MAP.get(raw, SolverStatus.UNKNOWN)
    outcome = SolveOutcome(
        status=status,
        wall_time_seconds=solver.WallTime(),
        stats={
            "variables_x": built.vars.num_x,
            "variables_double_start": len(built.vars.y),
            "constraint_counts": dict(built.constraint_stats.counts),
            "conflicts": solver.NumConflicts(),
            "branches": solver.NumBranches(),
            "num_workers": params.num_workers,
            "random_seed": params.random_seed,
            "time_limit_seconds": params.time_limit_seconds,
            "weights": built.objective.weights if built.objective else {},
        },
    )
    if status.has_solution:
        outcome.entries = extract_entries(problem, built.vars, solver)
        outcome.objective_value = solver.ObjectiveValue()
        outcome.best_bound = solver.BestObjectiveBound()
        if built.objective:
            outcome.goal_penalties = {
                name: int(sum(solver.Value(v) for v in pens))
                for name, pens in built.objective.penalty_vars.items()
            }
        outcome.message = ("Optimal timetable found." if status == SolverStatus.OPTIMAL else
                           "A valid timetable was found but optimality was NOT proven "
                           "(time limit reached); quality may be improvable.")
    elif status == SolverStatus.INFEASIBLE:
        outcome.message = "No timetable satisfies all hard constraints."
    elif status == SolverStatus.UNKNOWN:
        outcome.message = ("The solver found no solution within the time limit; this does NOT prove "
                           "the problem is infeasible. Increase the time limit or relax requirements.")
    log.info("solve finished status=%s time=%.2fs obj=%s", status.value, outcome.wall_time_seconds,
             outcome.objective_value)
    return outcome
