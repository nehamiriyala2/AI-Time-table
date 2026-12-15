import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { AxiosResponse, InternalAxiosRequestConfig } from "axios";
import { AxiosError } from "axios";
import { MemoryRouter } from "react-router-dom";
import { App } from "../App";
import { ToastProvider } from "../components/ui/Toast";
import { http } from "../lib/api";
import { AuthProvider } from "../lib/auth";

export interface Call { method: string; url: string; body: unknown; params: unknown }
type Reply = { status?: number; data?: unknown; headers?: Record<string, string> };
type Handler = (c: Call) => Reply | undefined | Promise<Reply | undefined>;

/** Replace the network with in-memory handlers. The real axios instance, interceptors and app code still run. */
export function fakeApi(routes: Record<string, Reply | Handler>) {
  const calls: Call[] = [];
  http.defaults.adapter = async (config: InternalAxiosRequestConfig): Promise<AxiosResponse> => {
    const call: Call = { method: (config.method ?? "get").toUpperCase(), url: config.url ?? "",
      body: config.data ? JSON.parse(config.data) : undefined, params: config.params };
    calls.push(call);
    const h = routes[`${call.method} ${call.url}`];
    const reply = typeof h === "function" ? await h(call) : h;
    if (!reply) throw new Error(`Unexpected request: ${call.method} ${call.url}`);
    const res = { data: reply.data ?? null, status: reply.status ?? 200, statusText: "", headers: reply.headers ?? {}, config, request: {} } as AxiosResponse;
    if (res.status >= 400) throw new AxiosError("fail", String(res.status), config, {}, res);
    return res;
  };
  return calls;
}

export function renderApp(path = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <ToastProvider><AuthProvider><App /></AuthProvider></ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** A structurally valid JWT whose exp is far in the future (the client only reads exp for UX). */
export function fakeJwt(ttlSeconds = 3600): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
  return `${b64({ alg: "HS256" })}.${b64({ sub: "1", exp: Math.floor(Date.now() / 1000) + ttlSeconds })}.sig`;
}

export const ME = { user_id: "1", email: "principal@school.test", role: "principal" };
export const SUMMARY = { teachers_total: 12, teachers_active: 10, subjects_total: 9, sections_active: 5, requirements_total: 45,
  timetables_total: 0, approved_timetable_id: null, latest_timetable_id: null };
const NO_USE = { teachers: 0, requirements: 0, timetable_entries: 0, preferences: 0 };
export const mkSubject = (o: Partial<import("../lib/types").Subject> = {}): import("../lib/types").Subject => ({
  id: 1, name: "Maths", code: "MATH", description: null, difficulty: 3, allow_consecutive: false, is_practical: false, active: true,
  usage: NO_USE, in_use: false, ...o });
export const SUBJECTS = [mkSubject(), mkSubject({ id: 2, name: "Art", code: "ART", difficulty: 1, allow_consecutive: true })];
export const YEAR = { id: 1, name: "2026-27", start_date: "2026-06-01", end_date: "2027-03-31", is_current: true, class_count: 1 };
export const mkClass = (o: Partial<import("../lib/types").ClassItem> = {}): import("../lib/types").ClassItem =>
  ({ id: 1, academic_year_id: 1, academic_year_name: "2026-27", grade: 6, name: "Grade 6", active: true, section_count: 0, active_section_count: 0, ...o });
export const mkSection = (o: Partial<import("../lib/types").Section> = {}): import("../lib/types").Section =>
  ({ id: 1, class_id: 1, academic_year_id: 1, academic_year_name: "2026-27", grade: 6, label: "A", name: "6A", active: true,
     usage: { requirements: 0, timetable_entries: 0, teacher_assignments: 0, preferences: 0 }, in_use: false, ...o });
export const T1 = { id: 7, name: "Asha Rao", primary_subject_id: 1, primary_subject_name: "Maths", max_daily_periods: 6,
  max_weekly_periods: 28, max_consecutive_periods: null, active: true };

export function signedIn() { sessionStorage.setItem("tt.access_token", fakeJwt()); }

/** A promise you resolve by hand: lets a test observe the loading state before the response arrives. */
export function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}

export const OVERVIEW: import("../lib/types").Overview = { school_name: "ABC High School", academic_year: "2026-27", sections_total: 10, classes_total: 5, periods_per_day: 7,
  working_days: 6, structure_configured: true, generation_in_progress: false, latest: null, approved: null, recent_activity: [] };
