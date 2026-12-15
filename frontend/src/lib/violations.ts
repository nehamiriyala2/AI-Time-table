/** Groups the independent validator's violation codes (backend/app/scheduling/validator.py) into principal-friendly categories. */
export const CATEGORIES: { id: string; title: string; codes: string[] }[] = [
  { id: "teacher", title: "Teacher double-booking", codes: ["TEACHER_CLASH"] },
  { id: "section", title: "Section double-booking", codes: ["SECTION_CLASH", "DUPLICATE_ENTRY"] },
  { id: "availability", title: "Teacher availability", codes: ["TEACHER_UNAVAILABLE"] },
  { id: "requirements", title: "Weekly subject requirements", codes: ["WEEKLY_REQUIREMENT_MISMATCH", "SUBJECT_NOT_REQUIRED_FOR_SECTION"] },
  { id: "workload", title: "Teacher workload", codes: ["TEACHER_DAILY_OVERLOAD", "TEACHER_WEEKLY_OVERLOAD", "TEACHER_CONSECUTIVE_LIMIT"] },
  { id: "double", title: "Double periods", codes: ["DOUBLE_PERIOD_INTEGRITY"] },
  { id: "break", title: "Break and lunch", codes: ["BREAK_VIOLATION", "INVALID_SLOT"] },
  { id: "eligibility", title: "Teacher eligibility", codes: ["TEACHER_SUBJECT_INELIGIBLE", "TEACHER_SECTION_INELIGIBLE", "MULTIPLE_TEACHERS_FOR_SECTION_SUBJECT", "UNKNOWN_REFERENCE"] },
];
const known = new Set(CATEGORIES.flatMap((c) => c.codes));
/** Violations whose code is not in a category are still shown, under "Other". */
export const categorise = (codes: string[]) => ({ other: codes.filter((c) => !known.has(c)) });
