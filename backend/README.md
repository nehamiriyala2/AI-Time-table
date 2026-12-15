# School Timetable Engine (backend)

FastAPI + SQLAlchemy (async) + PostgreSQL + Google OR-Tools CP-SAT. Generates, validates, versions and
publishes a whole-school timetable. Design of the solver: [docs/MODEL.md](docs/MODEL.md). Status, test
results and known gaps: [REPORT.md](REPORT.md).

## 1. Requirements

| | |
|---|---|
| Python | **3.11, 3.12 or 3.13** (tested on 3.11.12 - see REPORT.md) |
| PostgreSQL | **14+** (tested on 16.2) |
| OS | anything that runs the above (tested on Windows 11) |

## 2. Install

```bash
python3.11 -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt                              # production
pip install -r requirements-dev.txt                          # + tests
```
No Python 3.11 on the machine? `pip install uv && uv venv --python 3.11 .venv` downloads one into your user
profile without touching the system Python.

## 3. Configure (environment variables only; nothing is hard-coded)

See [.env.example](.env.example).

| Variable | Required in production | Meaning |
|---|---|---|
| `ENVIRONMENT` | default `production` | `production` \| `development` \| `test` (relaxes checks; never use `test` in prod) |
| `DATABASE_URL` | yes | `postgresql+asyncpg://user:password@host:5432/dbname`. **Any other scheme (SQLite, plain `postgresql://`) makes the app refuse to start - there is no fallback.** |
| `JWT_SECRET` | yes, >= 32 chars | HS256 signing key. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ACCESS_TOKEN_TTL_SECONDS` | no (3600) | token lifetime |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_SECONDS` | no (5 / 900) | per-account lockout |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | no (10 / 10) | connection pool, per process |
| `SOLVER_*`, `GENERATION_STALE_SECONDS` | no | solver defaults; stale-generation reclaim |

## 4. Database

### 4.1 Create the database and an application role (once, as a PostgreSQL superuser)
```sql
CREATE ROLE timetable_app LOGIN PASSWORD '<generated-password>';
CREATE DATABASE timetable OWNER timetable_app;
```
Use the same role for the app and for migrations (it owns the schema), or give migrations a separate owner
role and grant the app role `SELECT, INSERT, UPDATE, DELETE` on all tables plus `USAGE` on sequences.

### 4.2 Migrate
The app **never creates tables**; Alembic is the only schema authority.
```bash
export DATABASE_URL=postgresql+asyncpg://timetable_app:...@db-host:5432/timetable
alembic upgrade head          # create / upgrade
alembic current               # shows 0001 (head)
alembic check                 # exits non-zero if the ORM models drifted from the migrations
alembic downgrade base        # DESTROYS ALL DATA - dev/test only
alembic upgrade head --sql    # print the SQL for a DBA to review instead of executing it
```
Changing a model: edit it, `alembic revision --autogenerate -m "what changed"`, **read the generated file**,
run `alembic upgrade head` on a copy of production data first.

### 4.3 Integrity rules the database itself enforces
* FKs everywhere; history cannot be orphaned (deleting a teacher/subject/section used by a timetable is
  refused).
* At most **one** `GENERATING` and at most **one** `APPROVED` timetable at any time (partial unique
  indexes) - this is what makes concurrent generation/approval safe across any number of API processes.
* CHECK constraints on statuses, day/period ranges, weekly periods, difficulty, singleton settings row.
* Approval swaps the published version in a single transaction; a failure leaves the old one published.

## 5. Authentication

* Accounts live in the `users` table; passwords are **Argon2id** hashes. There is **no public registration
  endpoint** - the first principal is provisioned by an operator on the server:
  ```bash
  export PRINCIPAL_PASSWORD='<a 12+ character passphrase>'
  python -m app.cli create-principal --email head@school.example --password-env PRINCIPAL_PASSWORD
  # or omit --password-env to be prompted (input hidden). Passwords are never passed as CLI arguments.
  python -m app.cli set-password --email head@school.example      # also revokes all existing tokens
  ```
* `POST /api/v1/auth/login` `{"email","password"}` -> `{"access_token","token_type":"bearer","expires_in"}`.
  Wrong email and wrong password give the identical 401. After `LOGIN_MAX_FAILURES` wrong attempts the
  account is locked (HTTP 429 + `Retry-After`) for `LOGIN_LOCKOUT_SECONDS`.
* Send `Authorization: Bearer <token>`. Every `/api/v1/timetables/**` endpoint requires a valid, unexpired
  token (HS256, issuer-checked, `exp`/`sub`/`iss` mandatory) **and** re-checks in the database that the user
  still exists, is active and has role `principal`, and that the token version is current.
* `POST /api/v1/auth/change-password` (current + new password) revokes every older token and returns a new one.
* `GET /api/v1/auth/me`, `GET /healthz` (public; DB reachability only).

## 6. Run

```bash
uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000
```
Interactive API docs at `/docs`.

### Production deployment checklist
1. Provision PostgreSQL 14+; create the role/database (4.1); enable backups (`pg_dump`/PITR). Timetable
   history is data you want to keep.
2. Put `DATABASE_URL` and `JWT_SECRET` in the process manager's secret store (not in the repo or image).
3. `alembic upgrade head` as a release step, **before** starting the new app version.
4. `python -m app.cli create-principal ...` once.
5. Run behind a TLS-terminating reverse proxy (nginx/Caddy/ALB). Tokens and passwords travel in
   cleartext otherwise. Restrict `/docs` if the API is public.
6. Workers: several uvicorn/gunicorn workers are safe - generation and approval are serialised by the
   database. CP-SAT is CPU-heavy: size `--workers` and `SOLVER_NUM_WORKERS` so
   `workers x SOLVER_NUM_WORKERS` does not exceed the cores you can spare while one generation runs (only one
   runs at a time school-wide).
7. Monitor `/healthz`, and alert on timetables stuck in `GENERATING` (reclaimed automatically after
   `GENERATION_STALE_SECONDS`).
8. Rotating `JWT_SECRET` logs everyone out (intended). Per-user revocation: `set-password`.

## 7. Tests

```bash
pytest                        # everything
pytest -m "not postgres"      # only the tests that need no PostgreSQL server
```
DB-backed tests run twice: SQLite (fast) and **real PostgreSQL** (schema built by `alembic upgrade head`).
PostgreSQL comes from `TEST_DATABASE_URL` (`postgresql+asyncpg://user:pass@host:5432/postgres`, a role allowed to
`CREATE DATABASE`) or, if unset, a disposable server started from the `pgserver` package. If neither exists the
PostgreSQL variants are reported as **skipped**, never as passed.

## Phase 6: demo seed, generation workflow, export

Dev only (refused when `ENVIRONMENT=production`):

    export DEMO_PRINCIPAL_PASSWORD='<choose one>'
    python -m app.cli seed-demo --password-env DEMO_PRINCIPAL_PASSWORD

Creates the principal `principal@abc-high.demo`, ABC High School (grades 6-10, sections A/B),
16 teachers, 8 subjects, assignments, availability and weekly requirements. It is idempotent
and never overwrites existing records. 350 lessons against 420 slots; the 8 named teachers plus
8 extra teachers (Maths and English need 60 periods/week each against a 28-period cap).

Endpoints (principal only): `GET /api/v1/generation/preflight`, `GET /api/v1/timetable-history`,
`GET /api/v1/dashboard/overview`, `POST /api/v1/timetables/{id}/entries/{entry_id}/move`,
`POST /api/v1/timetables/{id}/entries/swap`, `GET /api/v1/timetables/{id}/export/class.pdf`,
`GET /api/v1/timetables/{id}/export/teacher.pdf`.

Start: `alembic upgrade head`, then `uvicorn app.main:create_app --factory --port 8000`;
frontend: `npm run dev` (Vite proxies `/api`). PDF export needs `reportlab` (in requirements.txt).

## Hosted demo (Vercel frontend + container backend)

* Frontend: deploy `frontend/` to Vercel; set `VITE_API_BASE_URL` to the backend's public URL (no trailing slash).
* Backend: build `backend/Dockerfile` on any container host (Render, Railway, Fly.io) with a managed PostgreSQL.
  Environment: `DATABASE_URL`, `JWT_SECRET` (>= 32 random chars), `CORS_ORIGINS` (the Vercel URL).
  The entrypoint runs `alembic upgrade head` and, with `DEMO_SEED=1` + `DEMO_PRINCIPAL_PASSWORD`, seeds the demo.
  `seed-demo` refuses `ENVIRONMENT=production`, so a throw-away *demo* deployment must use `ENVIRONMENT=development`
  (this relaxes production checks; never do that for real school data).
