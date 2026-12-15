"""Async SQLAlchemy engine / session plumbing (PostgreSQL + asyncpg in production)."""
from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import Settings

# Deterministic constraint names make Alembic migrations (and downgrades) reproducible.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def make_engine(settings: Settings) -> AsyncEngine:
    """Engine for the configured database.  Refuses anything but PostgreSQL+asyncpg in production."""
    settings.require_valid()
    return create_async_engine(
        settings.database_url, pool_pre_ping=True, pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow, pool_timeout=settings.db_pool_timeout,
        connect_args={"server_settings": {"application_name": "timetable-api"}})


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


def import_all_models() -> None:
    """Register every table on Base.metadata (used by Alembic and create_all)."""
    from .accounts import models as _a  # noqa: F401
    from .scheduling import models as _s  # noqa: F401


async def create_all(engine: AsyncEngine) -> None:
    """Test helper for the SQLite unit tests ONLY.  Real databases are built by Alembic migrations."""
    import_all_models()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
