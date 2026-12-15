"""Shared fixtures.

DB-backed tests run against BOTH backends:
  * sqlite   - lightweight, schema from metadata.create_all
  * postgres - a real PostgreSQL server, schema built by `alembic upgrade head`
The PostgreSQL server is, in order of preference:
  1. the server named by TEST_DATABASE_URL (postgresql+asyncpg://user:pass@host:port/postgres, a role that
     may CREATE DATABASE), or
  2. a throw-away server started from the `pgserver` pip package (bundled real PostgreSQL binaries).
If neither is available the postgres variants are SKIPPED (visible in the summary), never silently passed.
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.accounts.models import User
from app.accounts.service import hash_password
from app.auth import create_access_token
from app.config import Settings
from app.database import create_all, make_session_factory
from app.main import create_app
from app.scheduling.domain import EntryRecord
from app.scheduling.solver import SolveParams, solve_timetable
from tests import fixtures as fx

BACKEND_DIR = Path(__file__).resolve().parent.parent
SETTINGS = Settings(environment="test", database_url="sqlite+aiosqlite://",
                    jwt_secret="test-secret-not-for-production-0123456789")
FAST = SolveParams(time_limit_seconds=20, num_workers=8, random_seed=7)
PRINCIPAL_EMAIL = "principal@school.test"
PRINCIPAL_PASSWORD = "correct horse battery staple"
_PW_HASH = hash_password(PRINCIPAL_PASSWORD)  # hashed once per run (Argon2 is deliberately slow)


# --------------------------------------------------------------------------- PostgreSQL plumbing
def _plain(url: str) -> str:
    """postgresql+asyncpg://... -> postgresql://... for raw asyncpg."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def url_for_db(admin_url: str, dbname: str) -> str:
    return make_url(admin_url).set(database=dbname).render_as_string(hide_password=False)


#: databases created by tests.  They are NOT dropped one by one: on Windows PostgreSQL retries unlinking files
#: that an antivirus/indexer holds open, which made a single DROP DATABASE take up to 25 minutes.  A throw-away
#: server is deleted wholesale at session end; an external server gets one cleanup pass at the end.
CREATED_DBS: list = []


@pytest.fixture(scope="session")
def pg_admin_url():
    """Admin URL (database 'postgres') of a real PostgreSQL server, or None."""
    env = os.environ.get("TEST_DATABASE_URL")
    if env:
        yield env
        for name in CREATED_DBS:  # external server: leave it clean
            try:
                run_sync(_admin_exec(env, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            except Exception:  # best effort
                pass
        return
    try:
        import pgserver
    except ImportError:
        yield None
        return
    data_dir = tempfile.mkdtemp(prefix="tt_pgdata_")
    server = pgserver.get_server(data_dir, cleanup_mode="stop")
    uri = server.get_uri()
    try:
        yield "postgresql+asyncpg://" + uri.split("://", 1)[1]
    finally:
        server.cleanup()
        shutil.rmtree(data_dir, ignore_errors=True)


def run_alembic(db_url: str, *args: str, env_extra=None) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": db_url, **(env_extra or {})}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env,
                          capture_output=True, text=True, timeout=180)


def run_sync(coro):
    """Run a coroutine to completion from sync code, even if this thread already has a running loop
    (session fixtures can be resolved lazily from inside an async test)."""
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, coro).result()


async def _admin_exec(admin_url: str, sql: str) -> None:
    conn = await asyncpg.connect(_plain(admin_url))
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def pg_template(pg_admin_url):
    """A database built from the Alembic migrations; each test clones it (fast)."""
    if pg_admin_url is None:
        pytest.skip("no PostgreSQL available (set TEST_DATABASE_URL or `pip install pgserver`)")
    name = "tt_template"
    CREATED_DBS.append(name)
    run_sync(_admin_exec(pg_admin_url, f'DROP DATABASE IF EXISTS "{name}"'))
    run_sync(_admin_exec(pg_admin_url, f'CREATE DATABASE "{name}"'))
    res = run_alembic(url_for_db(pg_admin_url, name), "upgrade", "head")
    assert res.returncode == 0, f"alembic upgrade failed:\n{res.stdout}\n{res.stderr}"
    return name


@asynccontextmanager
async def cloned_db(admin_url: str, template: str):
    """Yield (url, name) of a fresh database cloned from the migrated template (dropped at session end)."""
    name = f"tt_{uuid.uuid4().hex[:12]}"
    CREATED_DBS.append(name)
    await _admin_exec(admin_url, f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
    yield url_for_db(admin_url, name), name


@pytest_asyncio.fixture
async def pg_db(pg_admin_url, pg_template):
    """(url, name) of a fresh, migrated, empty PostgreSQL database for one test."""
    async with cloned_db(pg_admin_url, pg_template) as pair:
        yield pair


@pytest.fixture(params=["sqlite", "postgres"])
def backend(request):
    return request.param


async def add_principal(sf, email=PRINCIPAL_EMAIL, active=True):
    async with sf() as s:
        u = User(email=email, password_hash=_PW_HASH, role="principal", is_active=active)
        s.add(u)
        await s.commit()
        return u.id


@pytest_asyncio.fixture
async def session_factory(request, tmp_path, backend):
    """Session factory for the parametrised backend, with one principal user (id 1) present."""
    if backend == "sqlite":
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
        await create_all(engine)
        sf = make_session_factory(engine)
        assert await add_principal(sf) == 1
        yield sf
        await engine.dispose()
    else:
        admin = request.getfixturevalue("pg_admin_url")
        template = request.getfixturevalue("pg_template")  # skips when PostgreSQL is unavailable
        async with cloned_db(admin, template) as (url, _):
            engine = create_async_engine(url)
            sf = make_session_factory(engine)
            assert await add_principal(sf) == 1
            yield sf
            await engine.dispose()


@pytest_asyncio.fixture
async def pg_session_factory(pg_db):
    """PostgreSQL-only session factory (no principal pre-created)."""
    url, _ = pg_db
    engine = create_async_engine(url)
    yield make_session_factory(engine)
    await engine.dispose()


# --------------------------------------------------------------------------- scheduling fixtures
@pytest.fixture(scope="session")
def small_problem():
    return fx.build_problem(fx.small_school())


@pytest.fixture(scope="session")
def small_solution(small_problem):
    out = solve_timetable(small_problem, FAST)
    assert out.status.has_solution, out.message
    return out


@pytest.fixture(scope="session")
def full_problem():
    return fx.build_problem(fx.full_school())


@pytest.fixture(scope="session")
def full_solution(full_problem):
    """Whole school (10 sections) solved once and shared by the constraint tests."""
    out = solve_timetable(full_problem, SolveParams(time_limit_seconds=90, num_workers=8, random_seed=7))
    assert out.status.has_solution, out.message
    return out


@pytest_asyncio.fixture
async def seeded(session_factory):
    spec = fx.small_school()
    async with session_factory() as s:
        await fx.seed_db(s, spec)
    return spec


def token(role="principal", settings=SETTINGS, user_id="1", **kw):
    """Access token for the principal user created by the session_factory fixture (id 1)."""
    return create_access_token(settings, user_id, role=role, **kw)


@pytest_asyncio.fixture
async def api(session_factory, seeded):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.headers["Authorization"] = f"Bearer {token()}"
        c.app = app
        yield c


def corrupt(entries, **kw):
    """helper: replace fields of entry 0"""
    e = entries[0]
    d = {**e.__dict__, **kw}
    return [EntryRecord(**d)] + list(entries[1:])
