import { z } from "zod";

// Client-side rules mirror the server's (TeacherIn in backend/app/catalog/router.py); the server stays the authority.
// The form maps an empty input to null (setValueAs), so no preprocessing is needed here.
const optionalInt = (min: number, max: number, label: string) =>
  z.number({ error: `${label} must be a whole number` }).int(`${label} must be a whole number`)
    .min(min, `${label} must be at least ${min}`).max(max, `${label} must be at most ${max}`).nullable();

const requiredInt = (min: number, max: number, label: string) =>
  z.number({ error: `${label} is required` }).int(`${label} must be a whole number`)
    .min(min, `${label} must be at least ${min}`).max(max, `${label} must be at most ${max}`);

export const teacherSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(120, "Name must be 120 characters or fewer"),
  primary_subject_id: z.number({ error: "Choose a subject" }).int().min(1, "Choose a subject"),
  max_daily_periods: requiredInt(0, 12, "Daily limit"),
  max_weekly_periods: requiredInt(0, 84, "Weekly limit"),
  max_consecutive_periods: optionalInt(1, 12, "Consecutive limit"),
  active: z.boolean(),
}).refine((t) => t.max_daily_periods <= t.max_weekly_periods, {
  path: ["max_daily_periods"], message: "Daily limit cannot exceed the weekly limit",
});
export type TeacherFormValues = z.infer<typeof teacherSchema>;

export const loginSchema = z.object({
  email: z.string().trim().min(1, "Email is required").email("Enter a valid email address"),
  password: z.string().min(1, "Password is required"),
});
export type LoginValues = z.infer<typeof loginSchema>;

export const passwordChangeSchema = z.object({
  current_password: z.string().min(1, "Enter your current password"),
  new_password: z.string().min(12, "Use at least 12 characters"),
  confirm: z.string(),
}).refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match" });
export type PasswordChangeValues = z.infer<typeof passwordChangeSchema>;

export const subjectSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(80, "Name must be 80 characters or fewer"),
  code: z.string().trim().min(1, "Code is required").max(20, "Code must be 20 characters or fewer")
    .regex(/^[A-Za-z0-9][A-Za-z0-9_-]*$/, "Use letters, digits, '-' or '_' only"),
  description: z.string().trim().max(500, "Description must be 500 characters or fewer"),
  difficulty: z.number({ error: "Choose a difficulty" }).int().min(1).max(3),
  allow_consecutive: z.boolean(),
  is_practical: z.boolean(),
  active: z.boolean(),
});
export type SubjectFormValues = z.infer<typeof subjectSchema>;

export const yearSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(20, "Name must be 20 characters or fewer"),
  start_date: z.string().min(1, "Start date is required"),
  end_date: z.string().min(1, "End date is required"),
}).refine((v) => !v.start_date || !v.end_date || v.end_date > v.start_date, { path: ["end_date"], message: "End date must be after the start date" });
export type YearFormValues = z.infer<typeof yearSchema>;

export const GRADES = [6, 7, 8, 9, 10] as const;
export const classSchema = z.object({
  grade: z.number({ error: "Choose a grade" }).int().min(6, "Grade must be between 6 and 10").max(10, "Grade must be between 6 and 10"),
  active: z.boolean(),
});
export type ClassFormValues = z.infer<typeof classSchema>;

export const sectionSchema = z.object({
  class_id: z.number({ error: "Choose a class" }).int().min(1, "Choose a class"),
  label: z.string().trim().toUpperCase().min(1, "Section label is required").max(8, "Use at most 8 characters")
    .regex(/^[A-Z0-9]+$/, "Letters and digits only, e.g. A or B"),
  active: z.boolean(),
});
export type SectionFormValues = z.infer<typeof sectionSchema>;
