"""Application factory.

    uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000

Requires DATABASE_URL (postgresql+asyncpg://...) and JWT_SECRET (>=32 chars) in production.
The schema is created ONLY by `alembic upgrade head`; the app never creates tables itself.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from .accounts.router import router as auth_router
from .catalog.planning import router as planning_router
from .catalog.generation import router as generation_router
from .catalog.router import router as catalog_router
from .catalog.structure import router as structure_router
from .config import Settings
from .database import make_engine, make_session_factory
from .scheduling.router import router as timetable_router
from .scheduling.solver import solve_timetable
from .scheduling.timetable_service import TimetableService


def create_app(settings: Optional[Settings] = None, session_factory: Optional[async_sessionmaker] = None,
               solver_fn=solve_timetable) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = settings or Settings()
    engine = None
    if session_factory is None:
        engine = make_engine(settings)  # validates settings; refuses non-PostgreSQL in production
        session_factory = make_session_factory(engine)
    else:
        settings.require_valid()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if engine is not None:
            await engine.dispose()

    app = FastAPI(title="School Timetable Engine", version="1.1.0", lifespan=lifespan)
    origins = [o.strip().rstrip("/") for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        from fastapi.middleware.cors import CORSMiddleware
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"],
                           allow_headers=["Authorization", "Content-Type"], expose_headers=["Content-Disposition"])
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.timetable_service = TimetableService(session_factory, settings, solver_fn=solver_fn)
    app.include_router(auth_router)
    app.include_router(timetable_router)
    app.include_router(catalog_router)
    app.include_router(structure_router)
    app.include_router(planning_router)
    app.include_router(generation_router)

    @app.get("/healthz", tags=["ops"])
    async def healthz():
        """Liveness + database reachability.  Unauthenticated, reveals nothing else."""
        try:
            async with session_factory() as s:
                await s.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(503, "database unavailable")
        return {"status": "ok"}

    return app
