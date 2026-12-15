// Mirrors the backend Pydantic schemas (backend/app/catalog/router.py, scheduling/schemas.py).
export interface SubjectUsage { teachers: number; requirements: number; timetable_entries: number; preferences: number }
export interface Subject {
  id: number; name: string; code: string; description: string | null; difficulty: number;
  allow_consecutive: boolean; is_practical: boolean; active: boolean; usage: SubjectUsage; in_use: boolean;
}
export type SubjectInput = Omit<Subject, "id" | "usage" | "in_use">;

export interface AcademicYear { id: number; name: string; start_date: string; end_date: string; is_current: boolean; class_count: number }
export type AcademicYearInput = Pick<AcademicYear, "name" | "start_date" | "end_date">;

export interface ClassItem {
  id: number; academic_year_id: number; academic_year_name: string; grade: number; name: string; active: boolean;
  section_count: number; active_section_count: number;
}
export interface SectionUsage { requirements: number; timetable_entries: number; teacher_assignments: number; preferences: number }
export interface Section {
  id: number; class_id: number; academic_year_id: number; academic_year_name: string; grade: number; label: string;
  name: string; active: boolean; usage: SectionUsage; in_use: boolean;
}

export interface Teacher {
  id: number;
  name: string;
  primary_subject_id: number;
  primary_subject_name: string | null;
  max_daily_periods: number;
  max_weekly_periods: number;
  max_consecutive_periods: number | null;
  active: boolean;
}
export type TeacherInput = Omit<Teacher, "id" | "primary_subject_name">;

export interface ValidationSnapshot {
  is_valid: boolean;
  entries_checked: number;
  violation_counts: Record<string, number>;
  validated_at?: string;
}

export type TimetableStatus = "GENERATING" | "DRAFT" | "INFEASIBLE" | "FAILED" | "APPROVED" | "SUPERSEDED";

export interface TimetableSummary {
  id: number;
  version: number;
  status: TimetableStatus;
  solver_status: string | null;
  is_proven_optimal: boolean;
  message: string | null;
  last_validation: ValidationSnapshot | null;
  created_at: string | null;
  approved_at: string | null;
}

export interface DashboardSummary {
  teachers_total: number;
  teachers_active: number;
  subjects_total: number;
  sections_active: number;
  requirements_total: number;
  timetables_total: number;
  approved_timetable_id: number | null;
  latest_timetable_id: number | null;
}

export interface Me { user_id: string; email: string; role: string }
export interface TokenResponse { access_token: string; token_type: string; expires_in: number }

// ---- Phase 5: schedule structure, assignments, availability, requirements (backend/app/catalog/planning.py) ----
export type PeriodKind = "TEACHING" | "BREAK" | "LUNCH";
export interface PeriodSlot { number: number; kind: PeriodKind; label: string; start_time: string | null; end_time: string | null }
export interface ScheduleStructure {
  configured: boolean; working_days: number[]; working_day_names: string[]; periods: PeriodSlot[];
  teaching_periods_per_day: number; weekly_capacity: number; double_capacity: number; single_teacher_per_section_subject: boolean;
}
export interface Issue { level: "error" | "warning"; code: string; message: string }

export interface Assignment {
  id: number; teacher_id: number; teacher_name: string; teacher_active: boolean; subject_id: number; subject_name: string; subject_active: boolean;
  section_id: number; section_name: string; section_active: boolean; grade: number; academic_year_name: string; active: boolean;
  required_periods: number | null;
}
export interface BulkAssignResult { created: Assignment[]; already_assigned: number[] }
export interface TeacherWorkload {
  teacher_id: number; teacher_name: string; teacher_active: boolean; subject_id: number; subject_name: string;
  max_daily_periods: number; max_weekly_periods: number; max_consecutive_periods: number | null;
  assigned_sections: string[]; assigned_section_count: number; required_weekly_periods: number;
  sections_without_requirement: string[]; utilisation_percent: number | null; overloaded: boolean;
}

export interface AvailabilityLimits { max_daily_periods: number; max_weekly_periods: number; max_consecutive_periods: number | null }
export interface Availability {
  teacher_id: number; teacher_name: string; configured: boolean; working_days: number[]; periods: PeriodSlot[];
  days: { day: number; name: string; available: Record<string, boolean> }[]; limits: AvailabilityLimits;
  available_periods_per_week: number; available_per_day: Record<string, number>; effective_weekly_capacity: number;
  required_weekly_periods: number; issues: Issue[];
}

export type SessionType = "REGULAR" | "LAB" | "PRACTICAL" | "ACTIVITY";
export interface Requirement {
  id: number; section_id: number; section_name: string; subject_id: number; subject_name: string; subject_code: string; subject_active: boolean;
  weekly_periods: number; double_blocks: number; double_periods: number; single_periods: number; session_type: SessionType; eligible_teachers: number;
}
export interface RequirementItem { subject_id: number; weekly_periods: number; double_blocks: number; session_type: SessionType }
export interface SectionRequirements {
  section_id: number; section_name: string; capacity: number; allocated: number; remaining: number; double_capacity: number;
  doubles_allocated: number; requirements: Requirement[]; issues: Issue[];
}
export interface SectionOverview {
  section_id: number; section_name: string; grade: number; academic_year_name: string; active: boolean; subjects: number;
  capacity: number; allocated: number; remaining: number; subjects_without_teacher: number;
}

// ---- Phase 6: generation workflow (backend/app/catalog/generation.py, scheduling/schemas.py) ----
export interface GenerationScope { section_ids: number[]; subject_ids?: number[]; teacher_ids?: number[] }
export interface PreflightIssue { level: "error" | "warning"; code: string; message: string }
export interface PreflightSection { section_id: number; section_name: string; grade: number; required_periods: number; capacity: number; subjects: number; free_periods: number }
export interface PreflightTeacher {
  teacher_id: number; teacher_name: string; subject_id?: number | null; subject_name: string; sections: string[]; assigned_demand: number; weekly_capacity: number;
  max_weekly_periods: number; unavailable_slots: number; over_capacity: boolean;
}
export interface Preflight {
  can_generate: boolean; generation_in_progress: boolean; configured: boolean; academic_year: string | null; working_days: number[];
  working_day_names: string[]; periods: { number: number; kind: PeriodKind; label: string; start: string | null; end: string | null }[];
  teaching_periods_per_day: number; total_required_lessons: number; total_available_slots: number; sections: PreflightSection[];
  teachers: PreflightTeacher[]; issues: PreflightIssue[]; checked_by: string;
  baseline?: { id: number; version: number; status: string } | null;
}
export interface Violation { code: string; message: string; section_id?: number | null; teacher_id?: number | null; subject_id?: number | null; day?: number | null; period?: number | null }
export interface ValidationResult { timetable_id: number; is_valid: boolean; entries_checked: number; violation_counts: Record<string, number>; violations: Violation[] }
export interface GenerateResult extends TimetableSummary {
  objective_value: number | null; best_bound: number | null; diagnostics: Record<string, unknown> | null; solve_stats: Record<string, unknown> | null;
  created_by: string | null; approved_by: string | null; finished_at?: string | null;
}
export interface GridCell { entry_id: number; subject: string; teacher?: string | null; section?: string | null; is_double: boolean }
export interface GridRow { period: number; kind: PeriodKind; label: string; start: string | null; end: string | null; cells: Record<string, GridCell> }
export interface ScheduleGridData { owner_id: number; owner_name: string; total_periods: number; rows: GridRow[] }
export interface ClassView { timetable_id: number; days: number[]; sections: ScheduleGridData[] }
export interface TeacherView { timetable_id: number; days: number[]; teachers: ScheduleGridData[] }
export interface TimetableEntry { id: number; section_id: number; subject_id: number; teacher_id: number; day: number; period: number; block_key: string | null; manually_edited: boolean }
export interface TimetableDetail extends GenerateResult { entries: TimetableEntry[] }
export interface HistoryItem {
  id: number; version: number; status: TimetableStatus; solver_status: string | null; is_proven_optimal: boolean; message: string | null; entries: number;
  is_valid: boolean | null; created_at: string | null; created_by_email: string | null; approved_at: string | null; approved_by_email: string | null;
}
export interface TimetableBrief { id: number; version: number; status: TimetableStatus; solver_status: string | null; is_valid: boolean | null; at: string | null; by_email: string | null }
export interface Overview {
  school_name: string; academic_year: string | null; sections_total: number; classes_total: number; periods_per_day: number | null; working_days: number;
  structure_configured: boolean; generation_in_progress: boolean; latest: TimetableBrief | null; approved: TimetableBrief | null;
  recent_activity: { at: string | null; kind: string; text: string; timetable_id: number }[];
}
export interface EditResult { timetable_id: number; changed: { entry_id: number; day: number; period: number }[]; is_valid: boolean; entries_checked: number }
