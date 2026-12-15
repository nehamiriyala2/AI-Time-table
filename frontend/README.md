# Timetable Studio: frontend

React 19 + TypeScript + Vite + Tailwind CSS 4 + React Router + TanStack Query + Axios + React Hook Form + Zod.
All free/open-source. All data comes from the backend API; nothing is hard-coded.

## Run (development)

```powershell
# 1. backend (see ../backend/README.md): PostgreSQL, `alembic upgrade head`, provision a principal with
#    `python -m app.cli create-principal --email you@school.org`, then
uvicorn app.main:create_app --factory --port 8000

# 2. frontend
cd frontend
npm install
npm run dev          # http://localhost:5173, proxies /api -> http://127.0.0.1:8000
```

The API sets no CORS headers, so dev goes through the Vite proxy (override the target with
`VITE_API_PROXY_TARGET`). In production serve `dist/` and `/api` from the same origin behind one reverse proxy,
or add CORS to the API and set `VITE_API_BASE_URL`.

## Scripts

`npm run dev` · `npm run build` (typecheck + bundle) · `npm run typecheck` · `npm test`

## Structure

```
src/lib/        api.ts (axios + 401 handling) · auth.tsx · session.ts · errors.ts · schemas.ts (zod) · types.ts
src/components/ui/      Button, Field, Card, Badge, Table, States (loading/error/empty), ConfirmDialog, Modal, Toast
src/components/layout/  AppLayout (sidebar, topbar, protected-route gate)
src/pages/      Login, Dashboard, Teachers, TeacherForm, Subjects(+Dialog), Classes (years, grade overview), Sections, Settings, ComingSoon
src/nav.ts      the 20 modules; `ready:false` ones name the backend API they still need
src/test/       vitest + Testing Library; real axios stack over an in-memory adapter
```

## Behaviour worth knowing

* Token is kept in `sessionStorage` (cleared when the tab closes) and sent as a Bearer header. A 401 on any
  call, or reaching the token's own expiry, signs the user out with a notice.
* A timetable is labelled **Validated** only when the backend's stored `last_validation.is_valid === true`;
  **Proven optimal** only when `solver_status === "OPTIMAL"`.
* Client-side validation (Zod) mirrors the server's rules for fast feedback; the server remains the authority and its
  errors are shown on the form.
* Modules not built yet are visible in the sidebar (marked "Soon") and show which backend API they are waiting on,
  see `../FRONTEND_API_GAPS.md`.

* Planning pages (assignments, availability, weekly requirements, periods) read and write the real backend. Nothing is defaulted:
  until the principal configures working days and periods, capacity-dependent pages say so instead of guessing.
