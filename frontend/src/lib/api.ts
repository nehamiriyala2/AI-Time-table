import axios from "axios";
import { tokenStore } from "./session";
import type { GenerationScope, ClassView, EditResult, GenerateResult, HistoryItem, Overview, Preflight, TeacherView, TimetableDetail, ValidationResult, AcademicYear, Assignment, Availability, AvailabilityLimits, BulkAssignResult, PeriodSlot, ScheduleStructure, SectionOverview, SectionRequirements, RequirementItem, TeacherWorkload, AcademicYearInput, ClassItem, DashboardSummary, Me, Section, Subject, SubjectInput, Teacher, TeacherInput,
  TimetableSummary, TokenResponse } from "./types";

export const http = axios.create({ baseURL: import.meta.env.VITE_API_BASE_URL ?? "", timeout: 30_000 });

http.interceptors.request.use((cfg) => {
  const t = tokenStore.get();
  if (t) cfg.headers.set("Authorization", `Bearer ${t}`);
  return cfg;
});

// A 401 on any authenticated call means the session is gone: clear it and tell the app.
export const SESSION_EXPIRED_EVENT = "tt:session-expired";
http.interceptors.response.use(
  (r) => r,
  (err) => {
    const isLogin = err.config?.url?.includes("/auth/login");
    if (err.response?.status === 401 && !isLogin && tokenStore.get()) {
      tokenStore.clear();
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    return Promise.reject(err);
  },
);

const data = <T,>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export const api = {
  login: (email: string, password: string) => data<TokenResponse>(http.post("/api/v1/auth/login", { email, password })),
  changePassword: (current_password: string, new_password: string) =>
    data<TokenResponse>(http.post("/api/v1/auth/change-password", { current_password, new_password })),
  me: () => data<Me>(http.get("/api/v1/auth/me")),
  dashboard: () => data<DashboardSummary>(http.get("/api/v1/dashboard/summary")),
  timetables: () => data<TimetableSummary[]>(http.get("/api/v1/timetables")),
  subjects: (params?: { q?: string; active?: boolean; is_practical?: boolean }) => data<Subject[]>(http.get("/api/v1/subjects", { params })),
  createSubject: (b: SubjectInput) => data<Subject>(http.post("/api/v1/subjects", b)),
  updateSubject: (id: number, b: Partial<SubjectInput>) => data<Subject>(http.patch(`/api/v1/subjects/${id}`, b)),
  deleteSubject: (id: number) => http.delete(`/api/v1/subjects/${id}`).then(() => undefined),

  years: () => data<AcademicYear[]>(http.get("/api/v1/academic-years")),
  createYear: (b: AcademicYearInput) => data<AcademicYear>(http.post("/api/v1/academic-years", b)),
  updateYear: (id: number, b: Partial<AcademicYearInput> & { is_current?: boolean }) => data<AcademicYear>(http.patch(`/api/v1/academic-years/${id}`, b)),

  classes: (params?: { academic_year_id?: number; grade?: number; active?: boolean }) => data<ClassItem[]>(http.get("/api/v1/classes", { params })),
  createClass: (b: { academic_year_id: number; grade: number; active?: boolean }) => data<ClassItem>(http.post("/api/v1/classes", b)),
  updateClass: (id: number, b: { grade?: number; active?: boolean }) => data<ClassItem>(http.patch(`/api/v1/classes/${id}`, b)),
  deleteClass: (id: number) => http.delete(`/api/v1/classes/${id}`).then(() => undefined),

  sections: (params?: { academic_year_id?: number; class_id?: number; grade?: number; active?: boolean; q?: string }) =>
    data<Section[]>(http.get("/api/v1/sections", { params })),
  createSection: (b: { class_id: number; label: string; active?: boolean }) => data<Section>(http.post("/api/v1/sections", b)),
  updateSection: (id: number, b: { label?: string; active?: boolean }) => data<Section>(http.patch(`/api/v1/sections/${id}`, b)),
  deleteSection: (id: number) => http.delete(`/api/v1/sections/${id}`).then(() => undefined),
  teachers: (params?: { active?: boolean; q?: string }) => data<Teacher[]>(http.get("/api/v1/teachers", { params })),
  teacher: (id: number) => data<Teacher>(http.get(`/api/v1/teachers/${id}`)),
  createTeacher: (b: TeacherInput) => data<Teacher>(http.post("/api/v1/teachers", b)),
  updateTeacher: (id: number, b: Partial<TeacherInput>) => data<Teacher>(http.patch(`/api/v1/teachers/${id}`, b)),
  deleteTeacher: (id: number) => http.delete(`/api/v1/teachers/${id}`).then(() => undefined),

  structure: () => data<ScheduleStructure>(http.get("/api/v1/schedule-structure")),
  saveSettings: (b: { working_days: number[]; single_teacher_per_section_subject: boolean }) => data<ScheduleStructure>(http.put("/api/v1/school-settings", b)),
  savePeriods: (slots: Pick<PeriodSlot, "number" | "kind" | "label" | "start_time" | "end_time">[]) => data<ScheduleStructure>(http.put("/api/v1/period-slots", { slots })),

  assignments: (params?: { teacher_id?: number; section_id?: number; grade?: number; active?: boolean; q?: string }) =>
    data<Assignment[]>(http.get("/api/v1/teacher-assignments", { params })),
  workload: () => data<TeacherWorkload[]>(http.get("/api/v1/teacher-assignments/workload")),
  assignBulk: (teacher_id: number, section_ids: number[]) => data<BulkAssignResult>(http.post("/api/v1/teacher-assignments/bulk", { teacher_id, section_ids })),
  updateAssignment: (id: number, b: { section_id?: number; active?: boolean }) => data<Assignment>(http.patch(`/api/v1/teacher-assignments/${id}`, b)),
  deleteAssignment: (id: number) => http.delete(`/api/v1/teacher-assignments/${id}`).then(() => undefined),

  availability: (teacherId: number) => data<Availability>(http.get(`/api/v1/teachers/${teacherId}/availability`)),
  saveAvailability: (teacherId: number, b: { unavailable: { day: number; period: number }[]; limits?: AvailabilityLimits }) =>
    data<Availability>(http.put(`/api/v1/teachers/${teacherId}/availability`, b)),

  requirementsOverview: (params?: { academic_year_id?: number; grade?: number }) => data<SectionOverview[]>(http.get("/api/v1/requirements/overview", { params })),
  sectionRequirements: (sectionId: number) => data<SectionRequirements>(http.get(`/api/v1/sections/${sectionId}/requirements`)),
  saveSectionRequirements: (sectionId: number, requirements: RequirementItem[]) =>
    data<SectionRequirements>(http.put(`/api/v1/sections/${sectionId}/requirements`, { requirements })),
  copyRequirements: (sectionId: number, sourceId: number) => data<SectionRequirements>(http.post(`/api/v1/sections/${sectionId}/requirements/copy-from/${sourceId}`)),

  preflight: (scope?: GenerationScope) =>
    data<Preflight>(http.get("/api/v1/generation/preflight", { params: scope, paramsSerializer: { indexes: null } })),
  overview: () => data<Overview>(http.get("/api/v1/dashboard/overview")),
  history: () => data<HistoryItem[]>(http.get("/api/v1/timetable-history")),
  generate: (b: { time_limit_seconds: number; num_workers: number; random_seed?: number; section_ids?: number[]; subject_ids?: number[]; teacher_ids?: number[] }) =>
    data<GenerateResult>(http.post("/api/v1/timetables/generate", b, { timeout: 15 * 60_000 })),
  timetable: (id: number) => data<TimetableDetail>(http.get(`/api/v1/timetables/${id}`)),
  validate: (id: number) => data<ValidationResult>(http.post(`/api/v1/timetables/${id}/validate`)),
  classView: (id: number) => data<ClassView>(http.get(`/api/v1/timetables/${id}/class-view`)),
  teacherView: (id: number) => data<TeacherView>(http.get(`/api/v1/timetables/${id}/teacher-view`)),
  approve: (id: number) => data<GenerateResult>(http.post(`/api/v1/timetables/${id}/approve`)),
  moveEntry: (id: number, entryId: number, b: { day: number; period: number }) => data<EditResult>(http.post(`/api/v1/timetables/${id}/entries/${entryId}/move`, b)),
  swapEntries: (id: number, entry_id: number, other_entry_id: number) => data<EditResult>(http.post(`/api/v1/timetables/${id}/entries/swap`, { entry_id, other_entry_id })),
  /** Authenticated PDF download: the token travels in the header, so a plain link cannot be used. */
  downloadPdf: async (path: string, params?: Record<string, number | undefined>) => {
    const r = await http.get(path, { params, responseType: "blob" });
    const name = /filename="([^"]+)"/.exec(String(r.headers["content-disposition"] ?? ""))?.[1] ?? "timetable.pdf";
    const url = URL.createObjectURL(r.data as Blob);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return name;
  },
};
