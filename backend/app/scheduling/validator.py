"""Stage 5 - independent timetable validator.

Deliberately shares NO code with the CP-SAT builders: it imports only the plain
domain dataclasses and re-derives every rule directly from the finished list of
entries.  A timetable is only approvable when ``ValidationReport.is_valid``.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Sequence, Tuple

from .domain import EntryRecord, ProblemData

# violation codes ------------------------------------------------------------
DUPLICATE_ENTRY = "DUPLICATE_ENTRY"
UNKNOWN_REFERENCE = "UNKNOWN_REFERENCE"
INVALID_SLOT = "INVALID_SLOT"
BREAK_VIOLATION = "BREAK_VIOLATION"
TEACHER_CLASH = "TEACHER_CLASH"
SECTION_CLASH = "SECTION_CLASH"
SUBJECT_INELIGIBLE = "TEACHER_SUBJECT_INELIGIBLE"
SECTION_INELIGIBLE = "TEACHER_SECTION_INELIGIBLE"
TEACHER_UNAVAILABLE = "TEACHER_UNAVAILABLE"
DAILY_OVERLOAD = "TEACHER_DAILY_OVERLOAD"
WEEKLY_OVERLOAD = "TEACHER_WEEKLY_OVERLOAD"
CONSECUTIVE_LIMIT = "TEACHER_CONSECUTIVE_LIMIT"
WEEKLY_COUNT = "WEEKLY_REQUIREMENT_MISMATCH"
NOT_REQUIRED = "SUBJECT_NOT_REQUIRED_FOR_SECTION"
DOUBLE_INTEGRITY = "DOUBLE_PERIOD_INTEGRITY"
MULTIPLE_TEACHERS = "MULTIPLE_TEACHERS_FOR_SECTION_SUBJECT"


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    section_id: int | None = None
    teacher_id: int | None = None
    subject_id: int | None = None
    day: int | None = None
    period: int | None = None

    def as_dict(self) -> Dict[str, object]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class ValidationReport:
    violations: List[Violation] = field(default_factory=list)
    entries_checked: int = 0

    @property
    def is_valid(self) -> bool:
        return not self.violations

    def by_code(self) -> Dict[str, int]:
        return dict(Counter(v.code for v in self.violations))


def validate_timetable(problem: ProblemData, entries: Sequence[EntryRecord]) -> ValidationReport:
    rep = ValidationReport(entries_checked=len(entries))
    add = rep.violations.append
    teachers = problem.teacher_map()
    sections = problem.section_map()
    subjects = problem.subject_map()
    periods = {p.number: p for p in problem.periods}
    days = set(problem.days)
    req = {(r.section_id, r.subject_id): r for r in problem.requirements}

    # --- duplicates (exact same lesson recorded twice) -------------------------
    seen: Counter = Counter((e.section_id, e.subject_id, e.teacher_id, e.day, e.period) for e in entries)
    dup_keys = {k for k, n in seen.items() if n > 1}
    for (c, s, t, d, p) in sorted(dup_keys):
        add(Violation(DUPLICATE_ENTRY, f"Entry for section {c}, subject {s}, teacher {t} appears "
                      f"{seen[(c, s, t, d, p)]} times on day {d} period {p}.", c, t, s, d, p))
    unique: List[EntryRecord] = []
    emitted = set()
    for e in entries:
        k = (e.section_id, e.subject_id, e.teacher_id, e.day, e.period)
        if k in emitted:
            continue
        emitted.add(k)
        unique.append(e)

    # --- referential / slot sanity; only sane entries go on to the rule checks -----
    sane: List[EntryRecord] = []
    for e in unique:
        ok = True
        for what, ident, table in (("section", e.section_id, sections), ("teacher", e.teacher_id, teachers),
                                   ("subject", e.subject_id, subjects)):
            if ident not in table:
                add(Violation(UNKNOWN_REFERENCE, f"Unknown {what} id {ident}.", e.section_id, e.teacher_id,
                              e.subject_id, e.day, e.period))
                ok = False
        if e.day not in days:
            add(Violation(INVALID_SLOT, f"Day {e.day} is not a school working day.", e.section_id,
                          e.teacher_id, e.subject_id, e.day, e.period))
            ok = False
        per = periods.get(e.period)
        if per is None:
            add(Violation(INVALID_SLOT, f"Period {e.period} does not exist.", e.section_id, e.teacher_id,
                          e.subject_id, e.day, e.period))
            ok = False
        elif not per.is_teaching:
            add(Violation(BREAK_VIOLATION, f"Lesson scheduled during {per.kind.value.lower()} "
                          f"(period {e.period}, day {e.day}).", e.section_id, e.teacher_id, e.subject_id,
                          e.day, e.period))
            ok = False
        if ok:
            sane.append(e)

    # --- clashes ----------------------------------------------------------------
    by_teacher_slot: Dict[Tuple[int, int, int], List[EntryRecord]] = defaultdict(list)
    by_section_slot: Dict[Tuple[int, int, int], List[EntryRecord]] = defaultdict(list)
    for e in sane:
        by_teacher_slot[(e.teacher_id, e.day, e.period)].append(e)
        by_section_slot[(e.section_id, e.day, e.period)].append(e)
    for (t, d, p), lst in sorted(by_teacher_slot.items()):
        if len(lst) > 1:
            secs = sorted({x.section_id for x in lst})
            add(Violation(TEACHER_CLASH, f"Teacher {teachers[t].name} is booked {len(lst)} times on day {d} "
                          f"period {p} (sections {secs}).", None, t, None, d, p))
    for (c, d, p), lst in sorted(by_section_slot.items()):
        if len(lst) > 1:
            add(Violation(SECTION_CLASH, f"Section {sections[c].name} has {len(lst)} lessons on day {d} "
                          f"period {p}.", c, None, None, d, p))

    # --- eligibility / availability ---------------------------------------------
    for e in sane:
        t = teachers[e.teacher_id]
        if t.subject_id != e.subject_id:
            add(Violation(SUBJECT_INELIGIBLE, f"Teacher {t.name} is not assigned to subject "
                          f"{subjects[e.subject_id].name}.", e.section_id, t.id, e.subject_id, e.day, e.period))
        if e.section_id not in t.eligible_sections:
            add(Violation(SECTION_INELIGIBLE, f"Teacher {t.name} is not approved for section "
                          f"{sections[e.section_id].name}.", e.section_id, t.id, e.subject_id, e.day, e.period))
        if (e.day, e.period) in t.unavailable:
            add(Violation(TEACHER_UNAVAILABLE, f"Teacher {t.name} is unavailable on day {e.day} period "
                          f"{e.period}.", e.section_id, t.id, e.subject_id, e.day, e.period))

    # --- teacher workload --------------------------------------------------------
    per_teacher_day: Dict[Tuple[int, int], set] = defaultdict(set)
    per_teacher: Dict[int, int] = defaultdict(int)
    for e in sane:
        per_teacher_day[(e.teacher_id, e.day)].add(e.period)
        per_teacher[e.teacher_id] += 1
    for (t, d), plist in sorted(per_teacher_day.items()):
        T = teachers[t]
        if len(plist) > T.max_daily:
            add(Violation(DAILY_OVERLOAD, f"Teacher {T.name} has {len(plist)} periods on day {d}; "
                          f"maximum is {T.max_daily}.", None, t, None, d))
        if T.max_consecutive is not None:
            run = best = 0
            prev = None
            for p in sorted(plist):
                run = run + 1 if prev is not None and p == prev + 1 else 1
                best = max(best, run)
                prev = p
            if best > T.max_consecutive:
                add(Violation(CONSECUTIVE_LIMIT, f"Teacher {T.name} teaches {best} consecutive periods on "
                              f"day {d}; maximum is {T.max_consecutive}.", None, t, None, d))
    for t, n in sorted(per_teacher.items()):
        if n > teachers[t].max_weekly:
            add(Violation(WEEKLY_OVERLOAD, f"Teacher {teachers[t].name} has {n} periods/week; maximum is "
                          f"{teachers[t].max_weekly}.", None, t))

    # --- weekly requirements -------------------------------------------------------
    counts: Counter = Counter((e.section_id, e.subject_id) for e in sane)
    for (c, s), r in sorted(req.items()):
        got = counts.get((c, s), 0)
        if got != r.weekly_periods:
            add(Violation(WEEKLY_COUNT, f"Section {sections[c].name} {subjects[s].name}: required "
                          f"{r.weekly_periods} periods/week, scheduled {got}.", c, None, s))
    for (c, s), n in sorted(counts.items()):
        if (c, s) not in req:
            add(Violation(NOT_REQUIRED, f"{n} period(s) of {subjects[s].name} scheduled for section "
                          f"{sections[c].name} which does not require it.", c, None, s))
    if problem.single_teacher_per_section_subject:
        teach_sets: Dict[Tuple[int, int], set] = defaultdict(set)
        for e in sane:
            teach_sets[(e.section_id, e.subject_id)].add(e.teacher_id)
        for (c, s), tset in sorted(teach_sets.items()):
            if len(tset) > 1:
                add(Violation(MULTIPLE_TEACHERS, f"Section {sections[c].name} {subjects[s].name} is taught by "
                              f"{len(tset)} different teachers.", c, None, s))

    # --- double periods ---------------------------------------------------------------
    blocks: Dict[str, List[EntryRecord]] = defaultdict(list)
    for e in sane:
        if e.block_key is not None:
            blocks[e.block_key].append(e)
    blocks_per_req: Counter = Counter()
    for key, lst in sorted(blocks.items()):
        ok = len(lst) == 2
        if ok:
            a, b = sorted(lst, key=lambda x: x.period)
            ok = (a.section_id == b.section_id and a.subject_id == b.subject_id and a.teacher_id == b.teacher_id
                  and a.day == b.day and b.period == a.period + 1
                  and periods[a.period].is_teaching and periods[b.period].is_teaching)
        if not ok:
            e0 = lst[0]
            add(Violation(DOUBLE_INTEGRITY, f"Double block '{key}' is not two consecutive teaching periods "
                          f"with the same section, subject, teacher and day.", e0.section_id, e0.teacher_id,
                          e0.subject_id, e0.day, e0.period))
        else:
            blocks_per_req[(lst[0].section_id, lst[0].subject_id)] += 1
    for (c, s), r in sorted(req.items()):
        n = blocks_per_req.get((c, s), 0)
        if n != r.double_blocks:
            add(Violation(DOUBLE_INTEGRITY, f"Section {sections[c].name} {subjects[s].name}: "
                          f"{r.double_blocks} double period(s) required, {n} scheduled.", c, None, s))
    return rep


def format_report(rep: ValidationReport, limit: int = 50) -> str:
    if rep.is_valid:
        return f"VALID ({rep.entries_checked} entries checked)"
    lines = [f"INVALID: {len(rep.violations)} violation(s)"]
    lines += [f"  [{v.code}] {v.message}" for v in rep.violations[:limit]]
    return "\n".join(lines)
