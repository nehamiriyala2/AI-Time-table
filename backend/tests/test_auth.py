"""Authentication: login, JWT validation, authorisation, lockout, provisioning, configuration safety."""
import dataclasses
import os
import subprocess
import sys
import time

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.accounts import service
from app.accounts.models import User
from app.auth import create_access_token
from app.config import ConfigError, Settings
from app.database import make_engine
from app.main import create_app
from tests.conftest import (BACKEND_DIR, PRINCIPAL_EMAIL, PRINCIPAL_PASSWORD, SETTINGS, add_principal, run_sync,
                            token)

LOGIN = "/api/v1/auth/login"
PROTECTED = "/api/v1/timetables/1"  # 404 when authorised (no such timetable), 401/403 otherwise


@pytest_asyncio.fixture
async def anon(session_factory):
    app = create_app(SETTINGS, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.sf = session_factory
        yield c


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


async def login(c, email=PRINCIPAL_EMAIL, password=PRINCIPAL_PASSWORD):
    return await c.post(LOGIN, json={"email": email, "password": password})


# ------------------------------------------------------------------ login
async def test_login_issues_a_working_expiring_token(anon):
    r = await login(anon)
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == SETTINGS.access_token_ttl_seconds
    claims = jwt.decode(body["access_token"], SETTINGS.jwt_secret, algorithms=["HS256"], issuer=SETTINGS.jwt_issuer)
    assert claims["role"] == "principal" and claims["sub"] == "1"
    assert 0 < claims["exp"] - time.time() <= SETTINGS.access_token_ttl_seconds
    assert (await anon.get(PROTECTED, headers=bearer(body["access_token"]))).status_code == 404  # authorised
    me = (await anon.get("/api/v1/auth/me", headers=bearer(body["access_token"]))).json()
    assert me["email"] == PRINCIPAL_EMAIL


async def test_login_is_case_insensitive_on_email(anon):
    assert (await login(anon, email=PRINCIPAL_EMAIL.upper())).status_code == 200


async def test_wrong_password_and_unknown_user_are_indistinguishable(anon):
    a = await login(anon, password="not the password at all")
    b = await login(anon, email="nobody@school.test")
    c = await login(anon, email="not-an-email")
    assert a.status_code == b.status_code == c.status_code == 401
    assert a.json() == b.json() == c.json()


async def test_login_payload_is_validated(anon):
    assert (await anon.post(LOGIN, json={"email": "a@b.co"})).status_code == 422
    assert (await anon.post(LOGIN, json={"email": "a@b.co", "password": "x", "extra": 1})).status_code == 422


async def test_account_locks_after_repeated_failures_even_for_the_right_password(session_factory):
    settings = dataclasses.replace(SETTINGS, login_max_failures=3, login_lockout_seconds=60)
    app = create_app(settings, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for _ in range(3):
            assert (await login(c, password="wrong wrong wrong")).status_code == 401
        r = await login(c)  # correct password, but locked
        assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    async with session_factory() as s:
        u = (await s.execute(select(User))).scalar_one()
        assert u.locked_until is not None


async def test_successful_login_resets_failure_counter(session_factory):
    settings = dataclasses.replace(SETTINGS, login_max_failures=3)
    app = create_app(settings, session_factory)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for _ in range(2):
            await login(c, password="wrong wrong wrong")
        assert (await login(c)).status_code == 200
        for _ in range(2):
            await login(c, password="wrong wrong wrong")
        assert (await login(c)).status_code == 200  # counter was reset, so still not locked


async def test_passwords_are_stored_as_argon2id_hashes(anon):
    async with anon.sf() as s:
        u = (await s.execute(select(User))).scalar_one()
    assert u.password_hash.startswith("$argon2id$") and PRINCIPAL_PASSWORD not in u.password_hash


# ------------------------------------------------------------------ token validation / unauthorised access
async def test_missing_malformed_and_garbage_tokens_are_401(anon):
    for headers in ({}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer"},
                    bearer("garbage"), bearer("a.b.c")):
        r = await anon.get(PROTECTED, headers=headers)
        assert r.status_code == 401, headers
        assert r.headers["WWW-Authenticate"] == "Bearer"


async def test_expired_token_is_rejected(anon):
    assert (await anon.get(PROTECTED, headers=bearer(token(ttl=-5)))).status_code == 401


async def test_tampered_signature_and_wrong_secret_are_rejected(anon):
    good = token()
    head, payload, sig = good.split(".")
    assert (await anon.get(PROTECTED, headers=bearer(f"{head}.{payload}.{sig[:-3]}abc"))).status_code == 401
    other = dataclasses.replace(SETTINGS, jwt_secret="a-different-secret-that-is-long-enough-123")
    assert (await anon.get(PROTECTED, headers=bearer(token(settings=other)))).status_code == 401


async def test_unsigned_alg_none_token_is_rejected(anon):
    now = int(time.time())
    forged = jwt.encode({"sub": "1", "role": "principal", "tv": 0, "iss": SETTINGS.jwt_issuer, "exp": now + 600},
                        key=None, algorithm="none")
    assert (await anon.get(PROTECTED, headers=bearer(forged))).status_code == 401


async def test_token_signed_with_other_hmac_algorithm_is_rejected(anon):
    now = int(time.time())
    t = jwt.encode({"sub": "1", "role": "principal", "tv": 0, "iss": SETTINGS.jwt_issuer, "exp": now + 600},
                   SETTINGS.jwt_secret, algorithm="HS512")
    assert (await anon.get(PROTECTED, headers=bearer(t))).status_code == 401


async def test_wrong_issuer_and_missing_claims_are_rejected(anon):
    now = int(time.time())
    base = {"sub": "1", "role": "principal", "tv": 0, "iss": SETTINGS.jwt_issuer, "exp": now + 600}
    enc = lambda c: jwt.encode(c, SETTINGS.jwt_secret, algorithm="HS256")
    assert (await anon.get(PROTECTED, headers=bearer(enc({**base, "iss": "someone-else"})))).status_code == 401
    for missing in ("exp", "sub", "iss"):
        c = {k: v for k, v in base.items() if k != missing}
        assert (await anon.get(PROTECTED, headers=bearer(enc(c)))).status_code == 401, missing
    assert (await anon.get(PROTECTED, headers=bearer(enc({**base, "sub": "not-a-number"})))).status_code == 401


async def test_non_principal_role_is_forbidden(anon):
    assert (await anon.get(PROTECTED, headers=bearer(token(role="teacher")))).status_code == 403
    assert (await anon.get(PROTECTED, headers=bearer(token(role="admin")))).status_code == 403


async def test_valid_token_for_a_deleted_or_unknown_user_is_rejected(anon):
    assert (await anon.get(PROTECTED, headers=bearer(token(user_id="999")))).status_code == 401


async def test_deactivated_principal_loses_access_immediately(anon):
    tok = token()
    assert (await anon.get(PROTECTED, headers=bearer(tok))).status_code == 404
    async with anon.sf() as s:
        (await s.execute(select(User))).scalar_one().is_active = False
        await s.commit()
    assert (await anon.get(PROTECTED, headers=bearer(tok))).status_code == 401
    assert (await login(anon)).status_code == 401  # and cannot log in either


async def test_change_password_revokes_old_tokens_and_issues_new_one(anon):
    old = (await login(anon)).json()["access_token"]
    r = await anon.post("/api/v1/auth/change-password", headers=bearer(old),
                        json={"current_password": PRINCIPAL_PASSWORD, "new_password": "a brand new passphrase 42"})
    assert r.status_code == 200
    new = r.json()["access_token"]
    assert (await anon.get(PROTECTED, headers=bearer(old))).status_code == 401  # revoked
    assert (await anon.get(PROTECTED, headers=bearer(new))).status_code == 404  # works
    assert (await login(anon)).status_code == 401  # old password gone
    assert (await login(anon, password="a brand new passphrase 42")).status_code == 200


async def test_change_password_checks_current_password_and_policy(anon):
    tok = (await login(anon)).json()["access_token"]
    r = await anon.post("/api/v1/auth/change-password", headers=bearer(tok),
                        json={"current_password": "wrong wrong wrong", "new_password": "a brand new passphrase 42"})
    assert r.status_code == 403
    r = await anon.post("/api/v1/auth/change-password", headers=bearer(tok),
                        json={"current_password": PRINCIPAL_PASSWORD, "new_password": "short"})
    assert r.status_code == 422
    assert (await anon.get(PROTECTED, headers=bearer(tok))).status_code == 404  # still valid after rejections


async def test_health_endpoint_is_public_and_reports_database(anon):
    r = await anon.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


# ------------------------------------------------------------------ provisioning
async def test_principal_provisioning_rules(session_factory):
    async with session_factory() as s:
        with pytest.raises(service.AccountExists):
            await service.create_principal(s, PRINCIPAL_EMAIL.upper(), "another good passphrase 1")
    async with session_factory() as s:
        with pytest.raises(service.WeakPassword):
            await service.create_principal(s, "new@school.test", "short")
        with pytest.raises(service.WeakPassword):
            await service.create_principal(s, "new@school.test", "aaaaaaaaaaaaaaaa")
        with pytest.raises(ValueError):
            await service.create_principal(s, "not-an-email", "another good passphrase 1")
        u = await service.create_principal(s, "  New@School.Test ", "another good passphrase 1")
    assert u.email == "new@school.test" and u.role == "principal"


# ------------------------------------------------------------------ configuration safety (no DB needed)
def test_production_refuses_missing_or_short_jwt_secret():
    env = dict(environment="production", database_url="postgresql+asyncpg://u@h/db")
    for secret in ("", "short"):
        with pytest.raises(ConfigError, match="JWT_SECRET"):
            Settings(jwt_secret=secret, **env).require_valid()
    Settings(jwt_secret="x" * 32, **env).require_valid()


def test_production_never_falls_back_to_sqlite_or_a_missing_url():
    good = "x" * 32
    for url in ("", "sqlite+aiosqlite:///tt.db", "postgresql://u@h/db", "mysql+aiomysql://u@h/db"):
        with pytest.raises(ConfigError, match="DATABASE_URL"):
            Settings(environment="production", jwt_secret=good, database_url=url).require_valid()
        with pytest.raises(ConfigError):
            make_engine(Settings(environment="production", jwt_secret=good, database_url=url))


def test_create_app_without_database_url_fails_closed_in_production(monkeypatch):
    for k in ("DATABASE_URL", "JWT_SECRET", "ENVIRONMENT"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ConfigError):
        create_app()  # defaults: ENVIRONMENT=production, nothing configured


def test_settings_have_no_hardcoded_credentials(monkeypatch):
    for k in ("DATABASE_URL", "JWT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    s = Settings()
    assert s.jwt_secret == "" and s.database_url == ""
    with pytest.raises(RuntimeError):
        create_access_token(s, "1")  # cannot mint tokens without a configured secret


# ------------------------------------------------------------------ operator CLI against real PostgreSQL
@pytest.mark.postgres
async def test_cli_provisions_a_principal_who_can_log_in(pg_db):
    url, _ = pg_db
    env = {**os.environ, "ENVIRONMENT": "production", "DATABASE_URL": url, "JWT_SECRET": "p" * 40,
           "CLI_TEST_PASSWORD": "provisioned via the cli 99"}
    cmd = [sys.executable, "-m", "app.cli", "create-principal", "--email", "Head@School.Test",
           "--password-env", "CLI_TEST_PASSWORD"]
    r = subprocess.run(cmd, cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "provisioned via the cli 99" not in r.stdout + r.stderr
    again = subprocess.run(cmd, cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60)
    assert again.returncode == 1 and "already exists" in again.stderr  # duplicate refused
    weak = subprocess.run(cmd[:-1] + ["WEAK"], cwd=BACKEND_DIR, env={**env, "WEAK": "short"},
                          capture_output=True, text=True, timeout=60)
    assert weak.returncode == 1

    from sqlalchemy.ext.asyncio import create_async_engine
    from app.database import make_session_factory
    engine = create_async_engine(url)
    try:
        app = create_app(Settings(environment="test", jwt_secret="p" * 40), make_session_factory(engine))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            ok = await c.post(LOGIN, json={"email": "head@school.test", "password": "provisioned via the cli 99"})
            assert ok.status_code == 200
            bad = await c.post(LOGIN, json={"email": "head@school.test", "password": "something else entirely"})
            assert bad.status_code == 401
    finally:
        await engine.dispose()
