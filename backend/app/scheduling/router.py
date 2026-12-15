"""Stage 6 - FastAPI routes.  Thin: all logic lives in TimetableService."""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import Principal, require_principal
from . import schemas as sc
from . import views
from .scoping import GenerationScope
from .solver import SolveParams
from .timetable_service import Conflict, NotFound, TimetableService, Unprocessable
from .models import TimetableStatus as TS

router = APIRouter(prefix="/api/v1/timetables", tags=["timetables"],
                   dependencies=[Depends(require_principal)])


def get_service(request: Request) -> TimetableService:
    return request.app.state.timetable_service


def _summary(tt) -> dict:
    d = sc.TimetableSummary.model_validate(tt).model_dump()
    d["is_proven_optimal"] = tt.solver_status == "OPTIMAL"
    return d


async def _guard(coro):
    try:
        return await coro
    except NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    except Conflict as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    except Unprocessable as e:
        detail = {"message": str(e)}
        if e.report is not None:
            detail["violations"] = [v.as_dict() for v in e.report.violations[:200]]
            detail["violation_counts"] = e.report.by_code()
        raise HTTPException(422, detail)


@router.post("/generate", response_model=sc.TimetableSummary)
async def generate(body: sc.GenerateRequest, principal: Principal = Depends(require_principal),
                   svc: TimetableService = Depends(get_service)):
    """Generate the whole school's timetable.  Always creates a NEW version; never edits older ones.

    The response status tells the truth: DRAFT (valid timetable stored), INFEASIBLE, FAILED, or
    GENERATING (when run_in_background=true -> HTTP 202)."""
    params = SolveParams(time_limit_seconds=body.time_limit_seconds, num_workers=body.num_workers,
                         random_seed=body.random_seed, weights=body.weights)
    scope = None
    if body.section_ids is not None:
        scope = GenerationScope(frozenset(body.section_ids),
                                frozenset(body.subject_ids) if body.subject_ids is not None else None,
                                frozenset(body.teacher_ids) if body.teacher_ids is not None else None)
    elif body.subject_ids is not None or body.teacher_ids is not None:
        raise HTTPException(422, "subject_ids and teacher_ids can only be used together with section_ids.")
    tt = await _guard(svc.reserve(principal.user_id))
    if body.run_in_background:
        svc.start_background(tt.id, params, scope)
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=_json(_summary(tt)))
    tt = await svc.run_generation(tt.id, params, scope)
    return _summary(tt)


def _json(d: dict):
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(d)


@router.get("", response_model=List[sc.TimetableSummary])
async def list_timetables(svc: TimetableService = Depends(get_service)):
    """All versions, newest first (summaries only; no entries)."""
    return [_summary(tt) for tt in await svc.list_all()]


@router.get("/{timetable_id}", response_model=sc.TimetableOut)
async def get_timetable(timetable_id: int, svc: TimetableService = Depends(get_service)):
    tt = await _guard(svc.get(timetable_id))
    rows = await svc.entries(timetable_id)
    out = _summary(tt)
    out["entries"] = [sc.EntryOut.model_validate(r) for r in rows]
    return out


@router.post("/{timetable_id}/validate", response_model=sc.ValidationOut)
async def validate(timetable_id: int, svc: TimetableService = Depends(get_service)):
    rep = await _guard(svc.validate(timetable_id))
    return sc.ValidationOut(timetable_id=timetable_id, is_valid=rep.is_valid, entries_checked=rep.entries_checked,
                            violation_counts=rep.by_code(),
                            violations=[sc.ViolationOut(**v.as_dict()) for v in rep.violations[:500]])


async def _view_inputs(svc: TimetableService, timetable_id: int):
    tt = await _guard(svc.get(timetable_id))
    if tt.status in (TS.GENERATING.value, TS.FAILED.value, TS.INFEASIBLE.value):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Timetable {timetable_id} is {tt.status}; no schedule to show.")
    problem = await svc.load_problem(tt)
    return problem, svc.to_records(await svc.entries(timetable_id))


@router.get("/{timetable_id}/teacher-view", response_model=sc.TeacherViewOut)
async def teacher_view(timetable_id: int, svc: TimetableService = Depends(get_service)):
    problem, records = await _view_inputs(svc, timetable_id)
    return views.teacher_view(problem, timetable_id, records)


@router.get("/{timetable_id}/class-view", response_model=sc.ClassViewOut)
async def class_view(timetable_id: int, svc: TimetableService = Depends(get_service)):
    problem, records = await _view_inputs(svc, timetable_id)
    return views.class_view(problem, timetable_id, records)


@router.post("/{timetable_id}/approve", response_model=sc.TimetableSummary)
async def approve(timetable_id: int, principal: Principal = Depends(require_principal),
                  svc: TimetableService = Depends(get_service)):
    tt = await _guard(svc.approve(timetable_id, principal.user_id))
    return _summary(tt)


@router.patch("/{timetable_id}/entries/{entry_id}", response_model=sc.EntryOut)
async def edit_entry(timetable_id: int, entry_id: int, body: sc.EntryPatch,
                     svc: TimetableService = Depends(get_service)):
    """Manual edit (DRAFT only).  May create violations - run /validate; /approve is blocked until none remain."""
    return await _guard(svc.edit_entry(timetable_id, entry_id, teacher_id=body.teacher_id, day=body.day,
                                       period=body.period))
