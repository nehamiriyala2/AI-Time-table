# Timetable engine - production-hardening report

See [README.md](README.md) for setup/operations and [docs/MODEL.md](docs/MODEL.md) for the solver model.
Everything below was executed; anything not executed is listed under "Not verified".

## 1. Environment actually used

| | |
|---|---|
| Python | **3.11.12** (CPython, installed with `uv` into `.venv311`; the machine's system Python is 3.10.7) |
| PostgreSQL | **16.2** (`PostgreSQL 16.2 on x86_64-pc-mingw64`) - the real server binaries bundled in the `pgserver` pip package, started as a throw-away instance per test session. Not a Docker/EDB install. |
| Driver / ORM | asyncpg 0.32.0, SQLAlchemy 2.1.10, Alembic 1.20.1 |
| Other | FastAPI 0.168.0, Pydantic 2.14.4, OR-Tools 9.15.6755, PyJWT 2.15.1, argon2-cffi 25.1.0, pytest 9.2.0 / pytest-asyncio 1.5.0 |
| OS | Windows 11 |

Python 3.10 was **not** re-tested this phase and is no longer a supported target (`requires-python >=3.11,<3.14`).
Python 3.12 / 3.13 were **not** tested either.

## 2. Test results (final run, executed)

```
$ .venv311\Scripts\python -m pytest -v          (Python 3.11.12, PostgreSQL 16.2, Windows 11)
================= 134 passed, 4 warnings in 170.28s (0:02:50) =================
0 failed, 0 skipped, 0 errors.   (4 warnings = PyJWT "HMAC key shorter than 32 bytes" from tests that
deliberately sign tokens with a short/wrong key.)
```

* DB-backed tests are parametrised and run on **both** SQLite and real PostgreSQL (schema for PostgreSQL built by
  `alembic upgrade head`, so every PostgreSQL test also exercises the migration).
* The 56 pre-existing test functions are all still present and pass. 19 of them are DB-backed (`test_service_api.py`)
  and now run twice (SQLite + PostgreSQL) = 38 executions; the other 37 (solver, validator, diagnostics) are pure.
  134 executions = 37 + 38 + 45 auth + 3 migration + 11 PostgreSQL-only.
* Zero skips: a real PostgreSQL was available, so nothing was skipped.

| Area (new this phase) | Tests | What is proven |
|---|---|---|
| PostgreSQL connection | `test_postgres.py::test_connects_to_real_postgresql_through_asyncpg`, `test_json_columns_are_jsonb_and_queryable` | driver is asyncpg, server >= 14, JSON columns are real `jsonb` and queryable with `@>` |
| DB-enforced integrity | `test_database_rejects_invalid_rows`, `test_cannot_delete_a_teacher_...` | 16 kinds of bad row rejected by the database itself (CHECKs, FKs, uniques, both partial unique indexes, ON DELETE RESTRICT) |
| Migrations | `test_migrations.py` (3) | empty DB -> `upgrade head` -> `check` (no model/schema drift) -> `downgrade base` -> `upgrade head` -> idempotent re-run; offline `--sql`; refuses non-PostgreSQL / missing URL |
| Concurrent generation | `test_ten_simultaneous_reservations_exactly_one_wins`, `test_concurrent_generate_requests_over_http` | 10 simultaneous services -> exactly 1 reserves; 6 simultaneous HTTP requests -> one 200, five 409, one row |
| Atomic approval | `test_concurrent_approvals_never_leave_two_published`, `test_failed_approval_rolls_back_the_demotion_of_the_published_version` | 6 rounds of racing approvals never leave 2 published; a trigger that fails the promotion *after* the old version was demoted leaves the old one APPROVED and the new one DRAFT |
| Transaction rollback | `test_failed_commit_of_a_generation_leaves_no_partial_timetable`, `test_generation_crash_...` | an FK failure on the last entry rolls back the earlier entries and the status change |
| Version preservation | `test_regeneration_preserves_previous_versions_in_postgres` (+ the 56-test `test_16_*` on both backends) | old approved version and its entries survive regeneration and later supersession |
| Authentication / authorisation | `test_auth.py` (45 executions) | login, lockout, expired / tampered / wrong-secret / `alg=none` / wrong-HS-alg / wrong-issuer / missing-claim tokens, non-principal role (403), deleted & deactivated user, token revocation on password change, Argon2id storage, public registration absent, CLI provisioning, production config refuses to start without secret / PostgreSQL URL |

## 3. Files

**Created:** `README.md`, `pyproject.toml`, `requirements-dev.txt`, `.env.example`, `.gitignore`, `alembic.ini`,
`migrations/{env.py,script.py.mako,README}`, `migrations/versions/0001_initial_schema.py`,
`app/accounts/{__init__,models,service,router}.py`, `app/cli.py`,
`tests/{test_postgres,test_migrations,test_auth}.py`.

**Modified:** `app/config.py` (env-driven, production validation), `app/database.py` (naming convention, pooled
PostgreSQL engine, no SQLite fallback), `app/auth.py` (DB-backed principal check, issuer, token version),
`app/main.py` (lifespan, `/healthz`, auth router), `app/scheduling/models.py` (constraints/indexes only),
`requirements.txt` (pinned), `tests/conftest.py` (backend parametrisation, PostgreSQL provisioning),
`tests/test_service_api.py` (1 assertion: `approved_by == "1"` because the approver is now a real user id),
`tests/test_validator.py` (1 flaky test fixed, see below), `pytest.ini`, `REPORT.md`.

**Untouched:** all scheduling engine code - `domain, variable_builder, constraint_builder, objective_builder, solver,
validator, diagnostics, data_loader, timetable_service, views, schemas, router`.

## 4. Database changes (migration `0001`)

12 tables (+ `alembic_version`), including the new `users`. Added vs phase 1: CHECK constraints (status/kind/role enums, day 0-6, period >= 1,
weekly >= 1, `2*double_blocks <= weekly_periods`, difficulty 1-3, singleton settings row, lower-case email, ...);
FK-column indexes (`teachers.primary_subject_id`, `timetable_entries.{section,subject,teacher}_id`, ...); partial unique
index for whole-day teacher unavailability (a plain UNIQUE ignores NULL periods); deterministic constraint names
(naming convention); JSONB for all JSON columns; explicit `autoincrement=False` on the two hand-keyed PKs.
Unchanged and now verified on PostgreSQL: partial unique indexes `uq_one_generating` / `uq_one_approved`.

## 5. Migration results

On a fresh empty PostgreSQL 16.2 database: `alembic upgrade head` OK -> 12 application tables (+ `alembic_version`), 12 foreign keys, both partial
unique indexes present; `alembic check`: "No new upgrade operations detected"; `alembic downgrade base`: only
`alembic_version` left; `upgrade head` again OK; second `upgrade head` is a no-op. (Automated in `test_migrations.py`.)

## 6. Findings during this phase (honest log)

1. **A test of mine was flaky (phase 1).** `test_detects_missing_and_extra_periods` injected an "extra lesson" that
   sometimes coincided with an existing one; the validator correctly de-duplicated it so no count mismatch appeared. It
   failed once in a full run (the engine was right, the test was wrong). Fixed to choose a genuinely free slot.
2. **Workload tests were vacuous** (found by mutation in phase 1) - still guarded by the binding-cap test.
3. **Windows-only test-infrastructure problem.** One `DROP DATABASE ... WITH (FORCE)` in test teardown took **1492 s**
   and another 46 s (the first complete run took 30 min 22 s with one test failing; the same suite after the fix: 2 min 50 s). Isolated re-runs of the same tests
   took ~12 s. Most likely cause (not proven): PostgreSQL on Windows retries file deletion while an antivirus/indexer
   holds the file. Fix: test databases are no longer dropped one by one; the throw-away server's data dir is deleted
   at session end (external servers get one cleanup pass). This affects test teardown only, not application code.
4. `require_principal` initially kept a DB session open for the whole request (it would pin a pooled connection for
   the length of a multi-minute solve). Now it uses a short-lived session.
5. SQLite returns naive datetimes; the lock-out comparison crashed on it. Normalised. (PostgreSQL returns aware ones.)

## 7. Remaining issues / not verified

* **Only PostgreSQL 16.2 was tested.** 14, 15, 17 are expected to work, not verified. The server was the `pgserver`
  bundle, not a managed/production install: no TLS, no `pg_hba` auth (trust on localhost), no replication/pooler
  (pgbouncer in transaction mode and asyncpg prepared statements need `statement_cache_size=0` - untested).
* **Python 3.12/3.13 untested**; 3.10 not re-run.
* No teacher / class / subject / requirement **data-entry API** (still ORM/SQL only). Not part of this phase.
* No refresh tokens, logout-all endpoint (use `set-password`), email verification, password-reset flow, or MFA.
  Login lock-out is per account and stored in the DB; there is no per-IP rate limit (use the reverse proxy).
* HS256 shared-secret JWT; rotating `JWT_SECRET` logs everyone out.
* Timetable `created_by` / `approved_by` are plain strings (the user id), deliberately not FKs so history survives
  user deletion.
* `GENERATING` rows are reclaimed after `GENERATION_STALE_SECONDS` (default 1 h); a solve longer than that on
  a very large school would let a second generation start while the first is still running.
* The throw-away test server uses ~8 MB per test database (cloned from a template) until session end.
* Test-suite wall time on this machine is dominated by CP-SAT solves and PostgreSQL create/clone, and varies with
  background load (see 6.3).
