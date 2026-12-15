# Backend API inventory and gaps for the frontend

Verified by reading the routers and Pydantic schemas (not from earlier plans). Date: 2026-12-12.

## Endpoints that exist

| Method & path | Notes |
|---|---|
| `GET /healthz` | unauthenticated |
| `POST /api/v1/auth/login` | 401 bad credentials, 429 + `Retry-After` on lockout |
| `GET /api/v1/auth/me` | |
| `POST /api/v1/auth/change-password` | revokes older tokens, returns a fresh one |
| `POST /api/v1/timetables/generate` | `time_limit_seconds, num_workers, random_seed, weights, run_in_background` |
| `GET /api/v1/timetables/{id}` | summary + entries |
| `POST /api/v1/timetables/{id}/validate` | independent validator report |
| `GET /api/v1/timetables/{id}/teacher-view` · `class-view` | grids; 409 for GENERATING/FAILED/INFEASIBLE |
| `POST /api/v1/timetables/{id}/approve` | 422 with violations if invalid |
| `PATCH /api/v1/timetables/{id}/entries/{entry_id}` | single-lesson edit, DRAFT only |

## Added in the frontend phase (additive; scheduling engine untouched)

Needed by the first modules (Dashboard, Teachers). Principal-only, tested on SQLite and real PostgreSQL
(`backend/tests/test_catalog_api.py`).

| Endpoint | Why |
|---|---|
| `GET /api/v1/timetables` | list versions, newest first (Dashboard, Results) |
| `GET /api/v1/dashboard/summary` | counts + approved/latest timetable ids |
| `GET /api/v1/subjects` | (superseded below by the full Subjects API) |
| `GET/POST /api/v1/teachers`, `GET/PATCH/DELETE /api/v1/teachers/{id}` | Teacher management. DELETE returns 409 if the teacher appears in any stored timetable (deactivate instead). |

## Still missing (blocks the matching frontend module; see the last section for the current list)

| Frontend module | Missing API |
|---|---|
| Teacher assignments | read/replace `teacher_section_eligibility` per teacher |
| Teacher availability | read/replace `teacher_unavailability` per teacher |
| Weekly requirements | CRUD for `section_subject_requirements` (incl. `double_blocks`) |
| School configuration | read/update `school_settings` (working days, single-teacher rule) |
| Period & break configuration | read/replace `period_slots` |
| Scheduling preferences (soft constraints) | CRUD for `scheduling_preferences` |
| Reports & export | server-side export (CSV/PDF). CSV could be produced client-side from the existing views. |
| Full manual editing | only single-lesson PATCH exists; no swap / move-block endpoint |
| Production deployment | no CORS middleware. Development uses the Vite proxy; production needs one origin (reverse proxy) or CORS added to the API. |

Generation, results, class/teacher views, conflict reports (`/validate`) and approval need **no** new backend work.

Test seeding note: because there is no subject/class/requirement API yet, the dev database used for the
first integration check had four subjects inserted with SQL (the Subjects API now exists). That is dev data only; nothing in `app/` seeds data.

## Added in the Subjects / Classes / Sections phase

All principal-only; tested on SQLite and real PostgreSQL (`backend/tests/test_structure_api.py`).

| Endpoint | Rules |
|---|---|
| `GET/POST /api/v1/subjects`, `GET/PATCH/DELETE /api/v1/subjects/{id}` | unique code (upper-cased) and name; DELETE refused (409) while teachers, weekly requirements, timetable lessons or preferences use it, deactivate instead. Inactive subjects are not scheduled and cannot be given to a new teacher. Filters `q`, `active`, `is_practical`. Each row reports `usage`. |
| `GET/POST /api/v1/academic-years`, `PATCH/DELETE /api/v1/academic-years/{id}` | needed because classes and sections belong to a year. Exactly one year is *current*: only the current year's active sections in active classes reach the solver. |
| `GET/POST /api/v1/classes`, `GET/PATCH/DELETE /api/v1/classes/{id}` | a **class** is a grade (6-10) within one academic year; unique per (year, grade); grade fixed once it has sections; DELETE refused while sections exist. |
| `GET/POST /api/v1/sections`, `GET/PATCH/DELETE /api/v1/sections/{id}` | a **section** (6A) belongs to one class and year; label unique per class; class cannot be changed; DELETE refused while it has timetable lessons, requirements, teacher assignments or preferences. Filters `class_id`, `grade`, `academic_year_id`, `active`, `q`. |

Schema (migration `0002`): `subjects` + `code, description, is_practical, active`; new `academic_years`, `grade_classes`;
`school_classes` (the existing table, which *is* the section) + `class_id, academic_year_id` with a composite FK that keeps a
section's grade and year equal to its class's. Existing rows are preserved: subjects get placeholder codes `S001`..., and any
existing sections are attached to a year named `Migrated` (marked current so scheduling continues unchanged).

Engine integration (the only change outside the new modules): `data_loader.load_problem` now schedules only active sections
of active classes in the current academic year, and ignores requirements of inactive subjects. Solver, validator and
diagnostics are untouched.

Still missing after this phase: teacher assignments, availability, weekly requirements, school settings, period/break
configuration, preferences, server-side export, swap/move editing, CORS for production.


## Added in the assignments / availability / requirements phase (Phase 5)

All endpoints are principal-only (401 anonymous, 403 other roles) and live in `backend/app/catalog/planning.py`. Migration `0003`.

| Endpoint | Behaviour |
|---|---|
| `GET /schedule-structure` | working days, periods, weekly and double-period capacity. Reports `configured: false`; **nothing is defaulted**. |
| `PUT /school-settings`, `PUT /period-slots` | validated writes (unique 0-6 days; periods 1..N, one teaching slot at least, ordered non-overlapping HH:MM times). Locked (409) for days and for period numbers/kinds once timetable entries exist. |
| `GET/POST/PATCH/DELETE /teacher-assignments`, `POST /teacher-assignments/bulk`, `GET /teacher-assignments/workload` | a teacher teaches their primary subject in each assigned section. Teacher, their subject and the section must be active (422); `subject_id`, if given, must be the teacher's subject; duplicates 409 (also when the existing one is inactive); bulk is all-or-nothing and reports `already_assigned`. Inactive assignments are ignored by the solver. |
| `GET/PUT /teachers/{id}/availability` | weekly day x period grid + daily/weekly/consecutive limits, replaced atomically. Validates working days, teaching periods, duplicates, daily <= weekly. Returns issues (`DEMAND_EXCEEDS_CAPACITY` error, `*_LIMIT_ABOVE_AVAILABILITY`, `DEMAND_NEAR_CAPACITY` warnings). |
| `GET/POST/PATCH/DELETE /requirements`, `GET /requirements/overview`, `GET/PUT /sections/{id}/requirements`, `POST /sections/{id}/requirements/copy-from/{source}` | per-section weekly periods, `double_blocks`, `session_type` (REGULAR/LAB/PRACTICAL/ACTIVITY). Rejected (422, nothing stored): inactive subject, weekly > capacity, sum > capacity, doubles that do not fit, LAB/PRACTICAL without a double, no adjacent teaching periods. Bulk replace is atomic. 409 if the week is not configured. |

Notes: a double period is one logical block over two adjacent teaching periods (the engine's `block_key`). `session_type` is a
classification: it does **not** make a requirement optional, and ACTIVITY periods are scheduled like any other requirement.

Frontend: `/assignments`, `/availability`, `/requirements`, `/periods`.

Still missing: preferences API/UI, server-side export (PDF), swap/move editing of timetables, demo seed script, generation and
results UI, CORS for production.

## Phase 6
Pages added: Generator, Results (class/teacher/whole school, edit mode, PDF, print), Conflicts, Approval, History, Dashboard overview.
Known gaps: no server-side solver progress (UI shows a real stopwatch only); no audit-log table (recent activity is derived from timetable rows); double periods cannot be moved/swapped; Analytics page is a placeholder; teacher employee-ID/contact fields do not exist in the schema.
