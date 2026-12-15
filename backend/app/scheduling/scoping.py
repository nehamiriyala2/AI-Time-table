"""Scoped generation: schedule only some sections (and optionally only some subjects) while every
other lesson of the current approved timetable stays exactly where it is.

`apply_scope` is a pure function on ProblemData.  The returned problem

  * contains only the sections that are being generated or that have kept (pinned) lessons,
  * contains requirements only for (section, subject) pairs that are generated or pinned,
  * carries `pinned`: lessons the solver must reproduce unchanged (hard X == 1).

Because pinned lessons take part in the normal clash / workload constraints, a teacher can never be put in
two classes at the same time, nor above the daily / weekly / consecutive limits, across ALL classes.
The independent validator is run against the same scoped problem (`scope_pairs` are stored with the timetable).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from .domain import EntryRecord, ProblemData

Pair = Tuple[int, int]


class ScopeError(Exception):
    """The requested scope is empty or refers to unknown sections / subjects."""


@dataclass(frozen=True)
class GenerationScope:
    section_ids: FrozenSet[int]
    subject_ids: Optional[FrozenSet[int]] = None  # None = every subject the sections require
    teacher_ids: Optional[FrozenSet[int]] = None  # None = any teacher already assigned to the sections


@dataclass(frozen=True)
class ScopedProblem:
    problem: ProblemData
    generate_pairs: FrozenSet[Pair]
    pinned: Tuple[EntryRecord, ...]

    @property
    def scope_pairs(self) -> List[Pair]:
        return sorted({(r.section_id, r.subject_id) for r in self.problem.requirements})


def apply_scope(problem: ProblemData, scope: GenerationScope, baseline: Sequence[EntryRecord]) -> ScopedProblem:
    known = {s.id for s in problem.sections}
    unknown = sorted(scope.section_ids - known)
    if unknown:
        raise ScopeError(f"Unknown or inactive section id(s): {unknown}.")
    if not scope.section_ids:
        raise ScopeError("Select at least one class or section.")
    if scope.subject_ids is not None:
        bad = sorted(scope.subject_ids - {s.id for s in problem.subjects})
        if bad:
            raise ScopeError(f"Unknown subject id(s): {bad}.")
        if not scope.subject_ids:
            raise ScopeError("Select at least one subject.")

    req_pairs = {(r.section_id, r.subject_id) for r in problem.requirements if r.weekly_periods > 0}
    generate = frozenset(
        (c, s) for (c, s) in req_pairs
        if c in scope.section_ids and (scope.subject_ids is None or s in scope.subject_ids))
    if not generate:
        raise ScopeError("The selected class has no weekly requirements for the selected subjects, "
                         "so there is nothing to generate.")

    teachers = problem.teachers
    if scope.teacher_ids is not None:
        by_id = {t.id: t for t in problem.teachers}
        bad_t = sorted(scope.teacher_ids - set(by_id))
        if bad_t:
            raise ScopeError(f"Unknown or inactive teacher id(s): {bad_t}.")
        names = {s.id: s.name for s in problem.sections}
        subj_names = {s.id: s.name for s in problem.subjects}
        for (c, s) in sorted(generate):
            if not any(t.subject_id == s and c in t.eligible_sections and t.id in scope.teacher_ids
                       for t in problem.teachers):
                raise ScopeError(
                    f"No selected teacher can teach {subj_names.get(s, s)} to section {names.get(c, c)}. Select a "
                    f"teacher who teaches this subject and is assigned to the section (Teacher assignments).")
        # teachers that were not chosen may not take the generated lessons of the selected sections
        teachers = tuple(
            t if t.id in scope.teacher_ids else replace(
                t, eligible_sections=t.eligible_sections - {c for (c, s) in generate if s == t.subject_id})
            for t in problem.teachers)

    pinned: List[EntryRecord] = []
    for e in baseline:
        pair = (e.section_id, e.subject_id)
        if pair in generate or pair not in req_pairs:
            continue  # being regenerated, or no longer required by the current configuration
        pinned.append(e)
    pinned_pairs = {(e.section_id, e.subject_id) for e in pinned}
    keep_pairs = set(generate) | pinned_pairs
    keep_sections = {c for c, _ in keep_pairs}

    scoped = replace(
        problem, teachers=teachers,
        sections=tuple(s for s in problem.sections if s.id in keep_sections),
        requirements=tuple(r for r in problem.requirements if (r.section_id, r.subject_id) in keep_pairs),
        pinned=tuple(pinned), _cache={})
    return ScopedProblem(problem=scoped, generate_pairs=generate, pinned=tuple(pinned))


def restrict_to_pairs(problem: ProblemData, pairs: Iterable[Pair]) -> ProblemData:
    """The problem a stored scoped timetable is validated / displayed against."""
    keep: Set[Pair] = {tuple(p) for p in pairs}  # type: ignore[misc]
    sections = {c for c, _ in keep}
    return replace(
        problem, sections=tuple(s for s in problem.sections if s.id in sections),
        requirements=tuple(r for r in problem.requirements if (r.section_id, r.subject_id) in keep), _cache={})
