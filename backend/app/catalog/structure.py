"""Subjects, academic years, classes (grade in a year) and sections.

Naming: the existing table `school_classes` is the SECTION (6A) - the unit the solver schedules - so a "class" in
this API (Grade 6 in one academic year) is the new table `grade_classes`.  Principal-only.

Rules enforced here AND by the database (unique constraints, composite FK, CHECKs), so a race cannot bypass them:
  * subject code / name unique; class unique per (academic year, grade); section label unique per class
  * a section's grade and academic year always equal its class's (composite FK)
  * anything referenced by timetable history or configuration is never hard-deleted - deactivate it instead
"""
from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import String, cast, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_session, require_principal
from ..scheduling import models as m

router = APIRouter(prefix="/api/v1", tags=["structure"], dependencies=[Depends(require_principal)])

MIN_GRADE, MAX_GRADE = 6, 10  # this school: Grades 6-10
_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
_LABEL_RE = re.compile(r"^[A-Z0-9]{1,8}$")


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


async def _commit_or_conflict(session: AsyncSession, message: str) -> None:
    """Commit; a unique/FK violation that slipped past the pre-checks (a race) becomes a clean 409."""
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise _conflict(message)


async def _count(session: AsyncSession, model, *where) -> int:
    return (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


async def _grouped(session: AsyncSession, key, ids: List[int], *where) -> Dict[int, int]:
    """{id: row count} for a set of parent ids in ONE query (no N+1)."""
    if not ids:
        return {}
    rows = await session.execute(select(key, func.count()).where(key.in_(ids), *where).group_by(key))
    return {k: n for k, n in rows.all()}


def _clean_name(v: str, label: str) -> str:
    v = " ".join(v.split())
    if not v:
        raise ValueError(f"{label} must not be blank")
    return v


# =====================================================================================================
# Subjects
# =====================================================================================================
class SubjectBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubjectIn(SubjectBase):
    name: str = Field(min_length=1, max_length=80)
    code: str = Field(min_length=1, max_length=20)
    description: Optional[str] = Field(None, max_length=500)
    difficulty: int = Field(1, ge=1, le=3)
    allow_consecutive: bool = False
    is_practical: bool = False
    active: bool = True

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _clean_name(v, "name")

    @field_validator("code")
    @classmethod
    def _c(cls, v):
        v = v.strip().upper()
        if not _CODE_RE.match(v):
            raise ValueError("code must be 1-20 characters: letters, digits, '-' or '_', starting with a letter or digit")
        return v

    @field_validator("description")
    @classmethod
    def _d(cls, v):
        return (v.strip() or None) if v is not None else None


class SubjectPatch(SubjectBase):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    code: Optional[str] = Field(None, min_length=1, max_length=20)
    description: Optional[str] = Field(None, max_length=500)
    difficulty: Optional[int] = Field(None, ge=1, le=3)
    allow_consecutive: Optional[bool] = None
    is_practical: Optional[bool] = None
    active: Optional[bool] = None

    _n = field_validator("name")(lambda cls, v: _clean_name(v, "name") if v is not None else v)
    _d = field_validator("description")(lambda cls, v: ((v.strip() or None) if v is not None else None))

    @field_validator("code")
    @classmethod
    def _c(cls, v):
        if v is None:
            return v
        v = v.strip().upper()
        if not _CODE_RE.match(v):
            raise ValueError("code must be 1-20 characters: letters, digits, '-' or '_', starting with a letter or digit")
        return v


class SubjectUsage(BaseModel):
    teachers: int = 0
    requirements: int = 0
    timetable_entries: int = 0
    preferences: int = 0

    @property
    def total(self) -> int:
        return self.teachers + self.requirements + self.timetable_entries + self.preferences


class SubjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str
    description: Optional[str] = None
    difficulty: int
    allow_consecutive: bool
    is_practical: bool
    active: bool
    usage: SubjectUsage = SubjectUsage()
    in_use: bool = False


async def _subject_out(session: AsyncSession, subjects: List[m.Subject]) -> List[SubjectOut]:
    ids = [s.id for s in subjects]
    t = await _grouped(session, m.Teacher.primary_subject_id, ids)
    r = await _grouped(session, m.SectionSubjectRequirement.subject_id, ids)
    e = await _grouped(session, m.TimetableEntry.subject_id, ids)
    p = await _grouped(session, m.SchedulingPreference.subject_id, ids)
    out = []
    for s in subjects:
        o = SubjectOut.model_validate(s)
        o.usage = SubjectUsage(teachers=t.get(s.id, 0), requirements=r.get(s.id, 0),
                               timetable_entries=e.get(s.id, 0), preferences=p.get(s.id, 0))
        o.in_use = o.usage.total > 0
        out.append(o)
    return out


async def _subject_clash(session: AsyncSession, name: Optional[str], code: Optional[str],
                         exclude_id: Optional[int] = None) -> None:
    for col, val, label in ((m.Subject.code, code, "code"), (func.lower(m.Subject.name), name and name.lower(), "name")):
        if val is None:
            continue
        stmt = select(m.Subject.id).where(col == val)
        if exclude_id is not None:
            stmt = stmt.where(m.Subject.id != exclude_id)
        if (await session.execute(stmt)).first():
            raise _conflict(f"A subject with this {label} already exists")


async def _get_subject(session: AsyncSession, subject_id: int) -> m.Subject:
    s = await session.get(m.Subject, subject_id)
    if s is None:
        raise HTTPException(404, f"Subject {subject_id} not found")
    return s


@router.get("/subjects", response_model=List[SubjectOut])
async def list_subjects(q: Optional[str] = Query(None, max_length=80), active: Optional[bool] = Query(None),
                        is_practical: Optional[bool] = Query(None), session: AsyncSession = Depends(get_session)):
    stmt = select(m.Subject).order_by(m.Subject.name)
    if active is not None:
        stmt = stmt.where(m.Subject.active.is_(active))
    if is_practical is not None:
        stmt = stmt.where(m.Subject.is_practical.is_(is_practical))
    if q:
        like = q.strip().lower()
        stmt = stmt.where(func.lower(m.Subject.name).contains(like, autoescape=True)
                          | func.lower(m.Subject.code).contains(like, autoescape=True))
    return await _subject_out(session, list((await session.execute(stmt)).scalars().all()))


@router.get("/subjects/{subject_id}", response_model=SubjectOut)
async def get_subject(subject_id: int, session: AsyncSession = Depends(get_session)):
    return (await _subject_out(session, [await _get_subject(session, subject_id)]))[0]


@router.post("/subjects", response_model=SubjectOut, status_code=status.HTTP_201_CREATED)
async def create_subject(body: SubjectIn, session: AsyncSession = Depends(get_session)):
    await _subject_clash(session, body.name, body.code)
    s = m.Subject(**body.model_dump())
    session.add(s)
    await _commit_or_conflict(session, "A subject with this name or code already exists")
    return (await _subject_out(session, [s]))[0]


@router.patch("/subjects/{subject_id}", response_model=SubjectOut)
async def update_subject(subject_id: int, body: SubjectPatch, session: AsyncSession = Depends(get_session)):
    s = await _get_subject(session, subject_id)
    changes = body.model_dump(exclude_unset=True)
    for k in ("name", "code", "difficulty", "allow_consecutive", "is_practical", "active"):
        if k in changes and changes[k] is None:
            raise HTTPException(422, f"{k} cannot be null")
    await _subject_clash(session, changes.get("name"), changes.get("code"), exclude_id=subject_id)
    for k, v in changes.items():
        setattr(s, k, v)
    await _commit_or_conflict(session, "A subject with this name or code already exists")
    return (await _subject_out(session, [s]))[0]


@router.delete("/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subject(subject_id: int, session: AsyncSession = Depends(get_session)):
    s = await _get_subject(session, subject_id)
    usage = (await _subject_out(session, [s]))[0].usage
    if usage.total:
        parts = [f"{n} {label}" for n, label in ((usage.teachers, "teacher(s)"), (usage.requirements, "weekly requirement(s)"),
                                                 (usage.timetable_entries, "timetable lesson(s)"), (usage.preferences, "preference(s)")) if n]
        raise _conflict(f"Subject is in use ({', '.join(parts)}); deactivate it instead of deleting")
    await session.delete(s)
    await _commit_or_conflict(session, "Subject is in use; deactivate it instead of deleting")


# =====================================================================================================
# Academic years
# =====================================================================================================
class AcademicYearIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=20)
    start_date: date
    end_date: date
    is_current: Optional[bool] = None  # None: current only if it is the first year

    @field_validator("name")
    @classmethod
    def _n(cls, v):
        return _clean_name(v, "name")

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        return self


class AcademicYearPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = Field(None, min_length=1, max_length=20)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_current: Optional[bool] = None

    _n = field_validator("name")(lambda cls, v: _clean_name(v, "name") if v is not None else v)


class AcademicYearOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    start_date: date
    end_date: date
    is_current: bool
    class_count: int = 0


async def _year_out(session: AsyncSession, years: List[m.AcademicYear]) -> List[AcademicYearOut]:
    counts = await _grouped(session, m.GradeClass.academic_year_id, [y.id for y in years])
    out = []
    for y in years:
        o = AcademicYearOut.model_validate(y)
        o.class_count = counts.get(y.id, 0)
        out.append(o)
    return out


async def _get_year(session: AsyncSession, year_id: int) -> m.AcademicYear:
    y = await session.get(m.AcademicYear, year_id)
    if y is None:
        raise HTTPException(404, f"Academic year {year_id} not found")
    return y


@router.get("/academic-years", response_model=List[AcademicYearOut])
async def list_academic_years(session: AsyncSession = Depends(get_session)):
    rows = await session.execute(select(m.AcademicYear).order_by(m.AcademicYear.start_date.desc(), m.AcademicYear.id.desc()))
    return await _year_out(session, list(rows.scalars().all()))


@router.post("/academic-years", response_model=AcademicYearOut, status_code=status.HTTP_201_CREATED)
async def create_academic_year(body: AcademicYearIn, session: AsyncSession = Depends(get_session)):
    if (await session.execute(select(m.AcademicYear.id).where(func.lower(m.AcademicYear.name) == body.name.lower()))).first():
        raise _conflict("An academic year with this name already exists")
    any_year = (await session.execute(select(m.AcademicYear.id).limit(1))).first() is not None
    make_current = body.is_current if body.is_current is not None else not any_year
    y = m.AcademicYear(name=body.name, start_date=body.start_date, end_date=body.end_date, is_current=False)
    session.add(y)
    await session.flush()
    if make_current:
        await _set_current(session, y)
    await _commit_or_conflict(session, "An academic year with this name already exists")
    return (await _year_out(session, [y]))[0]


async def _set_current(session: AsyncSession, year: m.AcademicYear) -> None:
    """Demote then promote inside the caller's transaction (the partial unique index forbids two at once)."""
    await session.execute(update(m.AcademicYear).where(m.AcademicYear.id != year.id).values(is_current=False))
    year.is_current = True


@router.patch("/academic-years/{year_id}", response_model=AcademicYearOut)
async def update_academic_year(year_id: int, body: AcademicYearPatch, session: AsyncSession = Depends(get_session)):
    y = await _get_year(session, year_id)
    ch = body.model_dump(exclude_unset=True)
    for k in ("name", "start_date", "end_date", "is_current"):
        if k in ch and ch[k] is None:
            raise HTTPException(422, f"{k} cannot be null")
    if ch.get("is_current") is False:
        raise HTTPException(422, "Make another year current instead; exactly one year is always current")
    start, end = ch.get("start_date", y.start_date), ch.get("end_date", y.end_date)
    if end <= start:
        raise HTTPException(422, "end_date must be after start_date")
    if "name" in ch and (await session.execute(select(m.AcademicYear.id).where(
            func.lower(m.AcademicYear.name) == ch["name"].lower(), m.AcademicYear.id != year_id))).first():
        raise _conflict("An academic year with this name already exists")
    for k in ("name", "start_date", "end_date"):
        if k in ch:
            setattr(y, k, ch[k])
    if ch.get("is_current"):
        await _set_current(session, y)
    await _commit_or_conflict(session, "Academic year could not be saved (conflict)")
    return (await _year_out(session, [y]))[0]


@router.delete("/academic-years/{year_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_academic_year(year_id: int, session: AsyncSession = Depends(get_session)):
    y = await _get_year(session, year_id)
    if await _count(session, m.GradeClass, m.GradeClass.academic_year_id == year_id):
        raise _conflict("This academic year has classes; it cannot be deleted")
    await session.delete(y)
    await _commit_or_conflict(session, "This academic year is in use; it cannot be deleted")


# =====================================================================================================
# Classes (a grade within an academic year)
# =====================================================================================================
def _check_grade(v: int) -> int:
    if not MIN_GRADE <= v <= MAX_GRADE:
        raise ValueError(f"grade must be between {MIN_GRADE} and {MAX_GRADE}")
    return v


class ClassIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    academic_year_id: int = Field(ge=1)
    grade: int
    active: bool = True
    _g = field_validator("grade")(lambda cls, v: _check_grade(v))


class ClassPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grade: Optional[int] = None
    active: Optional[bool] = None
    _g = field_validator("grade")(lambda cls, v: _check_grade(v) if v is not None else v)


class ClassOut(BaseModel):
    id: int
    academic_year_id: int
    academic_year_name: str
    grade: int
    name: str
    active: bool
    section_count: int = 0
    active_section_count: int = 0


async def _class_out(session: AsyncSession, classes: List[m.GradeClass]) -> List[ClassOut]:
    ids = [c.id for c in classes]
    total = await _grouped(session, m.SchoolClass.class_id, ids)
    live = await _grouped(session, m.SchoolClass.class_id, ids, m.SchoolClass.active.is_(True))
    years = {y.id: y.name for y in (await session.execute(
        select(m.AcademicYear).where(m.AcademicYear.id.in_({c.academic_year_id for c in classes})))).scalars()} if classes else {}
    return [ClassOut(id=c.id, academic_year_id=c.academic_year_id, academic_year_name=years.get(c.academic_year_id, ""),
                     grade=c.grade, name=f"Grade {c.grade}", active=c.active,
                     section_count=total.get(c.id, 0), active_section_count=live.get(c.id, 0)) for c in classes]


async def _get_class(session: AsyncSession, class_id: int) -> m.GradeClass:
    c = await session.get(m.GradeClass, class_id)
    if c is None:
        raise HTTPException(404, f"Class {class_id} not found")
    return c


async def _class_taken(session: AsyncSession, year_id: int, grade: int, exclude_id: Optional[int] = None) -> bool:
    stmt = select(m.GradeClass.id).where(m.GradeClass.academic_year_id == year_id, m.GradeClass.grade == grade)
    if exclude_id is not None:
        stmt = stmt.where(m.GradeClass.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


@router.get("/classes", response_model=List[ClassOut])
async def list_classes(academic_year_id: Optional[int] = Query(None, ge=1), grade: Optional[int] = Query(None),
                       active: Optional[bool] = Query(None), session: AsyncSession = Depends(get_session)):
    stmt = select(m.GradeClass).order_by(m.GradeClass.academic_year_id.desc(), m.GradeClass.grade)
    if academic_year_id is not None:
        stmt = stmt.where(m.GradeClass.academic_year_id == academic_year_id)
    if grade is not None:
        stmt = stmt.where(m.GradeClass.grade == grade)
    if active is not None:
        stmt = stmt.where(m.GradeClass.active.is_(active))
    return await _class_out(session, list((await session.execute(stmt)).scalars().all()))


@router.get("/classes/{class_id}", response_model=ClassOut)
async def get_class(class_id: int, session: AsyncSession = Depends(get_session)):
    return (await _class_out(session, [await _get_class(session, class_id)]))[0]


@router.post("/classes", response_model=ClassOut, status_code=status.HTTP_201_CREATED)
async def create_class(body: ClassIn, session: AsyncSession = Depends(get_session)):
    if await session.get(m.AcademicYear, body.academic_year_id) is None:
        raise HTTPException(422, f"academic_year_id {body.academic_year_id} does not exist")
    if await _class_taken(session, body.academic_year_id, body.grade):
        raise _conflict(f"Grade {body.grade} already exists in this academic year")
    c = m.GradeClass(**body.model_dump())
    session.add(c)
    await _commit_or_conflict(session, f"Grade {body.grade} already exists in this academic year")
    return (await _class_out(session, [c]))[0]


@router.patch("/classes/{class_id}", response_model=ClassOut)
async def update_class(class_id: int, body: ClassPatch, session: AsyncSession = Depends(get_session)):
    c = await _get_class(session, class_id)
    ch = body.model_dump(exclude_unset=True)
    for k, v in ch.items():
        if v is None:
            raise HTTPException(422, f"{k} cannot be null")
    if "grade" in ch and ch["grade"] != c.grade:
        if await _count(session, m.SchoolClass, m.SchoolClass.class_id == class_id):
            raise _conflict("The grade cannot change while the class has sections")
        if await _class_taken(session, c.academic_year_id, ch["grade"], exclude_id=class_id):
            raise _conflict(f"Grade {ch['grade']} already exists in this academic year")
    for k, v in ch.items():
        setattr(c, k, v)
    await _commit_or_conflict(session, "Class could not be saved (conflict)")
    return (await _class_out(session, [c]))[0]


@router.delete("/classes/{class_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_class(class_id: int, session: AsyncSession = Depends(get_session)):
    c = await _get_class(session, class_id)
    n = await _count(session, m.SchoolClass, m.SchoolClass.class_id == class_id)
    if n:
        raise _conflict(f"This class has {n} section(s); remove or keep them, but deactivate the class instead of deleting")
    await session.delete(c)
    await _commit_or_conflict(session, "This class is in use; deactivate it instead of deleting")


# =====================================================================================================
# Sections (rows of school_classes)
# =====================================================================================================
def _check_label(v: str) -> str:
    v = v.strip().upper()
    if not _LABEL_RE.match(v):
        raise ValueError("label must be 1-8 letters or digits, e.g. A or B")
    return v


class SectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    class_id: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=8)
    active: bool = True
    _l = field_validator("label")(lambda cls, v: _check_label(v))


class SectionPatch(BaseModel):
    """class_id is deliberately absent: moving a section between classes would rewrite its history."""
    model_config = ConfigDict(extra="forbid")
    label: Optional[str] = Field(None, min_length=1, max_length=8)
    active: Optional[bool] = None
    _l = field_validator("label")(lambda cls, v: _check_label(v) if v is not None else v)


class SectionUsage(BaseModel):
    requirements: int = 0
    timetable_entries: int = 0
    teacher_assignments: int = 0
    preferences: int = 0

    @property
    def total(self) -> int:
        return self.requirements + self.timetable_entries + self.teacher_assignments + self.preferences


class SectionOut(BaseModel):
    id: int
    class_id: int
    academic_year_id: int
    academic_year_name: str
    grade: int
    label: str
    name: str
    active: bool
    usage: SectionUsage = SectionUsage()
    in_use: bool = False


async def _section_usage(session: AsyncSession, ids: List[int]) -> Dict[int, SectionUsage]:
    req = await _grouped(session, m.SectionSubjectRequirement.section_id, ids)
    ent = await _grouped(session, m.TimetableEntry.section_id, ids)
    elig = await _grouped(session, m.TeacherSectionEligibility.section_id, ids)
    pref = await _grouped(session, m.SchedulingPreference.section_id, ids)
    return {i: SectionUsage(requirements=req.get(i, 0), timetable_entries=ent.get(i, 0),
                            teacher_assignments=elig.get(i, 0), preferences=pref.get(i, 0)) for i in ids}


async def _section_out(session: AsyncSession, sections: List[m.SchoolClass]) -> List[SectionOut]:
    usage = await _section_usage(session, [s.id for s in sections])
    years = {y.id: y.name for y in (await session.execute(
        select(m.AcademicYear).where(m.AcademicYear.id.in_({s.academic_year_id for s in sections})))).scalars()} if sections else {}
    return [SectionOut(id=s.id, class_id=s.class_id, academic_year_id=s.academic_year_id,
                       academic_year_name=years.get(s.academic_year_id, ""), grade=s.grade, label=s.section, name=s.name,
                       active=s.active, usage=usage[s.id], in_use=usage[s.id].total > 0) for s in sections]


async def _get_section(session: AsyncSession, section_id: int) -> m.SchoolClass:
    s = await session.get(m.SchoolClass, section_id)
    if s is None:
        raise HTTPException(404, f"Section {section_id} not found")
    return s


async def _label_taken(session: AsyncSession, class_id: int, label: str, exclude_id: Optional[int] = None) -> bool:
    stmt = select(m.SchoolClass.id).where(m.SchoolClass.class_id == class_id, m.SchoolClass.section == label)
    if exclude_id is not None:
        stmt = stmt.where(m.SchoolClass.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


@router.get("/sections", response_model=List[SectionOut])
async def list_sections(class_id: Optional[int] = Query(None, ge=1), grade: Optional[int] = Query(None),
                        academic_year_id: Optional[int] = Query(None, ge=1), active: Optional[bool] = Query(None),
                        q: Optional[str] = Query(None, max_length=20), session: AsyncSession = Depends(get_session)):
    stmt = select(m.SchoolClass).order_by(m.SchoolClass.academic_year_id.desc(), m.SchoolClass.grade, m.SchoolClass.section)
    if class_id is not None:
        stmt = stmt.where(m.SchoolClass.class_id == class_id)
    if grade is not None:
        stmt = stmt.where(m.SchoolClass.grade == grade)
    if academic_year_id is not None:
        stmt = stmt.where(m.SchoolClass.academic_year_id == academic_year_id)
    if active is not None:
        stmt = stmt.where(m.SchoolClass.active.is_(active))
    if q:
        needle = q.strip().upper()
        stmt = stmt.where((cast(m.SchoolClass.grade, String) + m.SchoolClass.section).contains(needle, autoescape=True))
    return await _section_out(session, list((await session.execute(stmt)).scalars().all()))


@router.get("/sections/{section_id}", response_model=SectionOut)
async def get_section(section_id: int, session: AsyncSession = Depends(get_session)):
    return (await _section_out(session, [await _get_section(session, section_id)]))[0]


@router.post("/sections", response_model=SectionOut, status_code=status.HTTP_201_CREATED)
async def create_section(body: SectionIn, session: AsyncSession = Depends(get_session)):
    c = await session.get(m.GradeClass, body.class_id)
    if c is None:
        raise HTTPException(422, f"class_id {body.class_id} does not exist")
    if await _label_taken(session, c.id, body.label):
        raise _conflict(f"Section {c.grade}{body.label} already exists in this class and academic year")
    s = m.SchoolClass(class_id=c.id, academic_year_id=c.academic_year_id, grade=c.grade, section=body.label,
                      active=body.active)
    session.add(s)
    await _commit_or_conflict(session, f"Section {c.grade}{body.label} already exists in this class and academic year")
    return (await _section_out(session, [s]))[0]


@router.patch("/sections/{section_id}", response_model=SectionOut)
async def update_section(section_id: int, body: SectionPatch, session: AsyncSession = Depends(get_session)):
    s = await _get_section(session, section_id)
    ch = body.model_dump(exclude_unset=True)
    for k, v in ch.items():
        if v is None:
            raise HTTPException(422, f"{k} cannot be null")
    if "label" in ch and ch["label"] != s.section:
        if await _label_taken(session, s.class_id, ch["label"], exclude_id=section_id):
            raise _conflict(f"Section {s.grade}{ch['label']} already exists in this class and academic year")
        s.section = ch["label"]
    if "active" in ch:
        s.active = ch["active"]
    await _commit_or_conflict(session, "Section could not be saved (conflict)")
    return (await _section_out(session, [s]))[0]


@router.delete("/sections/{section_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_section(section_id: int, session: AsyncSession = Depends(get_session)):
    s = await _get_section(session, section_id)
    usage = (await _section_usage(session, [section_id]))[section_id]
    if usage.total:
        parts = [f"{n} {label}" for n, label in ((usage.timetable_entries, "timetable lesson(s)"), (usage.requirements, "weekly requirement(s)"),
                                                 (usage.teacher_assignments, "teacher assignment(s)"), (usage.preferences, "preference(s)")) if n]
        raise _conflict(f"Section {s.name} is in use ({', '.join(parts)}); deactivate it instead of deleting")
    await session.delete(s)
    await _commit_or_conflict(session, "Section is in use; deactivate it instead of deleting")
