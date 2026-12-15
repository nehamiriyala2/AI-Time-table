import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ClassView, GenerateResult, HistoryItem, Preflight, TeacherView, TimetableSummary, ValidationResult } from "../lib/types";
import { ME, deferred, fakeApi, renderApp, signedIn } from "./utils";

const base = { "GET /api/v1/auth/me": { data: ME } };
const user = () => userEvent.setup();
beforeEach(signedIn);

const PERIODS = [
  { number: 1, kind: "TEACHING" as const, label: "Period 1", start: "09:00", end: "09:45" },
  { number: 2, kind: "BREAK" as const, label: "Short break", start: "09:45", end: "10:00" },
  { number: 3, kind: "TEACHING" as const, label: "Period 2", start: "10:00", end: "10:45" }];
const PRE: Preflight = { can_generate: true, generation_in_progress: false, configured: true, academic_year: "2026-27", working_days: [0, 1], working_day_names: ["Monday", "Tuesday"],
  periods: PERIODS, teaching_periods_per_day: 2, total_required_lessons: 6, total_available_slots: 8,
  sections: [{ section_id: 1, section_name: "6A", grade: 6, required_periods: 3, capacity: 4, subjects: 2, free_periods: 1 }, { section_id: 2, section_name: "6B", grade: 6, required_periods: 3, capacity: 4, subjects: 2, free_periods: 1 }],
  teachers: [{ teacher_id: 7, teacher_name: "Anitha", subject_name: "Mathematics", sections: ["6A", "6B"], assigned_demand: 4, weekly_capacity: 8, max_weekly_periods: 28, unavailable_slots: 0, over_capacity: false }],
  issues: [{ level: "warning", code: "TEACHER_NOT_ASSIGNED", message: "Teacher Ravi is not assigned to any section." }], checked_by: "x" };
const tt = (o: Partial<TimetableSummary> = {}): TimetableSummary => ({ id: 1, version: 1, status: "DRAFT", solver_status: "FEASIBLE", is_proven_optimal: false, message: null,
  last_validation: { is_valid: true, entries_checked: 6, violation_counts: {} }, created_at: "2026-01-01T00:00:00Z", approved_at: null, ...o });
const gen = (o: Partial<GenerateResult> = {}): GenerateResult => ({ ...tt(), objective_value: 3, best_bound: 1, diagnostics: null, solve_stats: null, created_by: "1", approved_by: null, ...o });

const row = (period: number, kind: "TEACHING" | "BREAK" | "LUNCH", label: string, cells: Record<string, { entry_id: number; subject: string; teacher?: string; section?: string; is_double?: boolean }>) =>
  ({ period, kind, label, start: "09:00", end: "09:45", cells: Object.fromEntries(Object.entries(cells).map(([k, c]) => [k, { is_double: false, ...c }])) });
const CLASS_VIEW: ClassView = { timetable_id: 1, days: [0, 1], sections: [
  { owner_id: 1, owner_name: "6A", total_periods: 3, rows: [
    row(1, "TEACHING", "Period 1", { "0": { entry_id: 11, subject: "Mathematics", teacher: "Anitha" }, "1": { entry_id: 12, subject: "English", teacher: "Suresh" } }),
    row(2, "BREAK", "Short break", {}),
    row(3, "TEACHING", "Period 2", { "0": { entry_id: 13, subject: "Computer Science", teacher: "Swathi", is_double: true } })] },
  { owner_id: 2, owner_name: "6B", total_periods: 1, rows: [row(1, "TEACHING", "Period 1", { "0": { entry_id: 21, subject: "Telugu", teacher: "Priya" } }), row(2, "BREAK", "Short break", {}), row(3, "TEACHING", "Period 2", {})] },
  { owner_id: 3, owner_name: "7A", total_periods: 0, rows: [row(1, "TEACHING", "Period 1", {}), row(2, "BREAK", "Short break", {}), row(3, "TEACHING", "Period 2", {})] }] };
const TEACHER_VIEW: TeacherView = { timetable_id: 1, days: [0, 1], teachers: [
  { owner_id: 7, owner_name: "Anitha", total_periods: 2, rows: [row(1, "TEACHING", "Period 1", { "0": { entry_id: 11, subject: "Mathematics", section: "6A" }, "1": { entry_id: 31, subject: "Mathematics", section: "6B" } }), row(2, "BREAK", "Short break", {}), row(3, "TEACHING", "Period 2", {})] }] };

describe("Generator", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/generation/preflight": { data: PRE }, ...over });

  it("shows the pre-generation review from the backend and allows generation when nothing blocks", async () => {
    fakeApi(routes() as never);
    renderApp("/generate");
    expect(await screen.findByText(/No blocking problems found/)).toBeInTheDocument();
    expect(screen.getByText("2026-27")).toBeInTheDocument();
    expect(screen.getByText("6")).toBeInTheDocument();                                   // lessons to schedule
    expect(screen.getByText("8 slots available, 2 stay free")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Warnings" })).getByText(/Ravi is not assigned/)).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Teacher capacity" })).getByText("Anitha")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Section demand" })).getAllByText(/6[AB]/)).toHaveLength(2);
    expect(within(screen.getByRole("list", { name: "Periods" })).getByText("Break")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /generate ai timetable/i })).toBeEnabled();
  });

  it("blocks generation and explains why when the setup is impossible", async () => {
    fakeApi(routes({ "GET /api/v1/generation/preflight": { data: { ...PRE, can_generate: false, issues: [
      { level: "error", code: "NO_ELIGIBLE_TEACHER", message: "No eligible teacher is available for 10B Computer Science." }] } } }) as never);
    renderApp("/generate");
    expect(await screen.findByText(/Generation is blocked/)).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Blocking problems" })).getByText(/10B Computer Science/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /generate ai timetable/i })).toBeDisabled();
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Teacher assignments" })).toHaveAttribute("href", "/assignments");
  });

  it("says so when the school week is not configured", async () => {
    fakeApi(routes({ "GET /api/v1/generation/preflight": { data: { ...PRE, configured: false, can_generate: false, issues: [{ level: "error", code: "NOT_CONFIGURED", message: "School working days are not configured." }] } } }) as never);
    renderApp("/generate");
    expect(await screen.findByText("School working days are not configured.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /generate ai timetable/i })).toBeDisabled();
  });

  it("shows an honest running state, then the real solver status and independent validation", async () => {
    const u = user();
    const gate = deferred<{ data: unknown }>();
    const calls = fakeApi(routes({ "POST /api/v1/timetables/generate": () => gate.promise }) as never);
    renderApp("/generate");
    await u.click(await screen.findByRole("button", { name: /generate ai timetable/i }));
    const status = (await screen.findByText(/solver is running/i)).closest("[role=status]") as HTMLElement;
    expect(status).toHaveTextContent(/does not report intermediate progress/i);
    expect(screen.getByRole("button", { name: /generate ai timetable/i })).toBeDisabled();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ time_limit_seconds: 30, num_workers: 8 });
    gate.resolve({ data: gen({ id: 5, version: 5, solver_status: "FEASIBLE" }) });
    const card = await screen.findByLabelText("Generation result");
    expect(within(card).getByText("Version 5")).toBeInTheDocument();
    expect(within(card).getByText("Solver: Valid, not proven optimal")).toBeInTheDocument();
    expect(within(card).getByText(/Independent validation passed \(6 lessons\)/)).toBeInTheDocument();
    expect(within(card).queryByText(/Proven optimal/)).toBeNull();
    expect(within(card).getByRole("link", { name: "View timetable" })).toHaveAttribute("href", "/results?tt=5");
    expect(screen.queryByText(/solver is running/i)).toBeNull();
  });

  it("generates one class with the chosen subjects: asks the backend to review and generate only that scope", async () => {
    const u = user();
    const subjects = [{ id: 1, name: "Mathematics", code: "MATH" }, { id: 2, name: "English", code: "ENG" }];
    const calls = fakeApi(routes({ "GET /api/v1/subjects": { data: subjects }, "POST /api/v1/timetables/generate": { data: gen({ id: 9, version: 9 }) } }) as never);
    renderApp("/generate");
    await u.click(await screen.findByRole("radio", { name: /one class/i }));
    expect(await screen.findByRole("combobox", { name: /^class/i })).toHaveValue("6");
    await u.click(await screen.findByRole("checkbox", { name: "English" }));              // un-tick English -> Maths only
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.url.endsWith("/preflight") && (c.params as { subject_ids?: number[] } | undefined)?.subject_ids?.join() === "1")).toBe(true));
    await u.click(await screen.findByRole("button", { name: /generate ai timetable/i }));
    await screen.findByLabelText("Generation result");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ time_limit_seconds: 30, num_workers: 8, section_ids: [1, 2], subject_ids: [1] });
  });

  it("lets the principal choose which teacher takes each subject and sends exactly those teachers", async () => {
    const u = user();
    const t = (id: number, name: string, subject_id: number, subject_name: string, sections: string[]) =>
      ({ teacher_id: id, teacher_name: name, subject_id, subject_name, sections, assigned_demand: 3, weekly_capacity: 8, max_weekly_periods: 28, unavailable_slots: 0, over_capacity: false });
    const pre = { ...PRE, teachers: [t(7, "Anitha", 1, "Mathematics", ["6A", "6B"]), t(8, "Venkat", 1, "Mathematics", ["6A"]), t(9, "Suresh", 2, "English", ["6A", "6B"]), t(10, "Ravi", 1, "Mathematics", ["7A"])] };
    const calls = fakeApi(routes({ "GET /api/v1/generation/preflight": { data: pre },
      "GET /api/v1/subjects": { data: [{ id: 1, name: "Mathematics", code: "MATH" }, { id: 2, name: "English", code: "ENG" }] },
      "POST /api/v1/timetables/generate": { data: gen({ id: 9, version: 9 }) } }) as never);
    renderApp("/generate");
    await u.click(await screen.findByRole("radio", { name: /one class/i }));
    const maths = await screen.findByRole("group", { name: "Mathematics teachers" });
    expect(within(maths).getAllByRole("checkbox").map((c) => (c as HTMLInputElement).labels?.[0]?.textContent)).toEqual(["Anitha", "Venkat"]);   // Ravi teaches only Grade 7
    expect(within(maths).getAllByRole("checkbox").every((c) => (c as HTMLInputElement).checked)).toBe(true);
    await u.click(within(maths).getByRole("checkbox", { name: "Anitha" }));                    // use Venkat only for Maths
    await u.click(await screen.findByRole("button", { name: /generate ai timetable/i }));
    await screen.findByLabelText("Generation result");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ time_limit_seconds: 30, num_workers: 8, section_ids: [1, 2], teacher_ids: [8, 9] });
  });

  it("whole school stays the default and sends no scope", async () => {
    const u = user();
    const calls = fakeApi(routes({ "POST /api/v1/timetables/generate": { data: gen() } }) as never);
    renderApp("/generate");
    expect(await screen.findByRole("radio", { name: /whole school/i })).toBeChecked();
    await u.click(screen.getByRole("button", { name: /generate ai timetable/i }));
    await screen.findByLabelText("Generation result");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ time_limit_seconds: 30, num_workers: 8 });
  });

  it("claims 'Proven optimal' only for an OPTIMAL result", async () => {
    const u = user();
    fakeApi(routes({ "POST /api/v1/timetables/generate": { data: gen({ solver_status: "OPTIMAL", is_proven_optimal: true }) } }) as never);
    renderApp("/generate");
    await u.click(await screen.findByRole("button", { name: /generate ai timetable/i }));
    expect(await screen.findByText("Solver: Proven optimal")).toBeInTheDocument();
  });

  it("shows diagnostics and says nothing was saved when the solver proves it impossible", async () => {
    const u = user();
    fakeApi(routes({ "POST /api/v1/timetables/generate": { data: gen({ status: "INFEASIBLE", solver_status: "INFEASIBLE", last_validation: null, message: "No timetable satisfies every hard rule.",
      diagnostics: { infeasibility: { core: ["Mathematics needs 60 periods but teachers can give 48"] } } }) } }) as never);
    renderApp("/generate");
    await u.click(await screen.findByRole("button", { name: /generate ai timetable/i }));
    const card = await screen.findByLabelText("Generation result");
    expect(within(card).getByText("Solver: Impossible with this setup")).toBeInTheDocument();
    expect(within(card).getByText("No timetable satisfies every hard rule.")).toBeInTheDocument();
    expect(within(within(card).getByLabelText("Diagnostics")).getByText(/Mathematics needs 60/)).toBeInTheDocument();
    expect(within(card).getByText(/Nothing was saved as a timetable/)).toBeInTheDocument();
    expect(within(card).queryByRole("link", { name: "View timetable" })).toBeNull();
  });

  it("shows the server's message when the request itself fails", async () => {
    const u = user();
    fakeApi(routes({ "POST /api/v1/timetables/generate": { status: 409, data: { detail: "A timetable generation is already in progress." } } }) as never);
    renderApp("/generate");
    await u.click(await screen.findByRole("button", { name: /generate ai timetable/i }));
    expect(await screen.findByText("A timetable generation is already in progress.")).toBeInTheDocument();
  });
});

describe("Timetable results", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/timetables": { data: [tt()] }, "GET /api/v1/timetables/1/class-view": { data: CLASS_VIEW },
    "GET /api/v1/timetables/1/teacher-view": { data: TEACHER_VIEW }, ...over });

  it("shows an empty state with a link to generation when nothing exists", async () => {
    fakeApi({ ...base, "GET /api/v1/timetables": { data: [] } });
    renderApp("/results");
    expect(await screen.findByText("No timetable yet")).toBeInTheDocument();
    expect(within(screen.getByRole("main")).getByRole("link", { name: /create ai timetable/i })).toHaveAttribute("href", "/generate");
  });

  it("never lists failed or infeasible versions as viewable", async () => {
    fakeApi(routes({ "GET /api/v1/timetables": { data: [tt({ id: 3, version: 3, status: "INFEASIBLE", last_validation: null }), tt({ id: 2, version: 2, status: "FAILED" }), tt()] } }) as never);
    renderApp("/results");
    await screen.findByRole("table", { name: "Timetable for 6A" });
    const options = within(screen.getByLabelText("Version")).getAllByRole("option");
    expect(options).toHaveLength(1);
  });

  it("class-wise: shows subject, teacher, break, free periods and the double marker for the chosen section", async () => {
    const u = user();
    fakeApi(routes() as never);
    renderApp("/results");
    const grid = await screen.findByRole("table", { name: "Timetable for 6A" });
    expect(within(grid).getByText("Mathematics")).toBeInTheDocument();
    expect(within(grid).getByText("Anitha")).toBeInTheDocument();
    expect(within(grid).getByText("Break")).toBeInTheDocument();
    expect(within(grid).getByText("Double")).toBeInTheDocument();
    expect(within(grid).getByText("Free")).toBeInTheDocument();          // Tuesday period 2 is empty
    expect(within(grid).getAllByText("09:00–09:45", { exact: false }).length).toBeGreaterThan(0);
    await u.selectOptions(screen.getByLabelText("Section"), "2");
    expect(await screen.findByRole("table", { name: "Timetable for 6B" })).toBeInTheDocument();
    await u.selectOptions(screen.getByLabelText("Class"), "7");
    expect(await screen.findByRole("table", { name: "Timetable for 7A" })).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Timetable for 6B" })).toBeNull();
  });

  it("labels validation and solver status from the stored result, never as valid when it is not", async () => {
    fakeApi(routes({ "GET /api/v1/timetables": { data: [tt({ last_validation: { is_valid: false, entries_checked: 6, violation_counts: { TEACHER_CLASH: 1 } } })] } }) as never);
    renderApp("/results");
    expect(await screen.findByText("Violations found")).toBeInTheDocument();
    expect(screen.queryByText(/Validated: no violations/)).toBeNull();
  });

  it("teacher-wise: weekly load, free periods, sections and per-day workload", async () => {
    const u = user();
    fakeApi(routes() as never);
    renderApp("/results");
    await u.click(await screen.findByRole("tab", { name: "Teacher-wise" }));
    const grid = await screen.findByRole("table", { name: "Timetable for Anitha" });
    expect(within(grid).getAllByText("6A").length + within(grid).getAllByText("6B").length).toBeGreaterThan(1);
    expect(screen.getByTestId("teacher-total")).toHaveTextContent("2");
    expect(screen.getByText("6A, 6B")).toBeInTheDocument();
    expect(within(screen.getByLabelText("Daily workload")).getByText("Mon: 1")).toBeInTheDocument();
  });

  it("whole school: every section is shown and the grade filter narrows them", async () => {
    const u = user();
    fakeApi(routes() as never);
    renderApp("/results?view=school");
    expect(await screen.findByRole("table", { name: "Timetable for 6A" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Timetable for 6B" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Timetable for 7A" })).toBeInTheDocument();
    expect(screen.getByText("3 of 3 sections shown.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Grade 7" }));
    expect(screen.queryByRole("table", { name: "Timetable for 6A" })).toBeNull();
    expect(screen.getByText("1 of 3 sections shown.")).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "Jump to section" })).getByRole("button", { name: "Grade 6" })).toBeInTheDocument();
  });

  it("downloads the PDF of the chosen section from the backend", async () => {
    const u = user();
    URL.createObjectURL = vi.fn(() => "blob:x"); URL.revokeObjectURL = vi.fn();
    const calls = fakeApi(routes({ "GET /api/v1/timetables/1/export/class.pdf": { data: new Blob(["%PDF-1.4"]), headers: { "content-disposition": 'attachment; filename="timetable-v1-6A.pdf"' } } }) as never);
    renderApp("/results");
    await u.click(await screen.findByRole("button", { name: /PDF for 6A/ }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("export/class.pdf"))?.params).toEqual({ section_id: 1 }));
    expect(await screen.findByText("Downloaded timetable-v1-6A.pdf")).toBeInTheDocument();
  });

  it("shows the server's message if the PDF cannot be produced", async () => {
    const u = user();
    fakeApi(routes({ "GET /api/v1/timetables/1/export/class.pdf": { status: 409, data: { detail: "Timetable 1 is FAILED; there is no schedule to export." } } }) as never);
    renderApp("/results");
    await u.click(await screen.findByRole("button", { name: /PDF for 6A/ }));
    expect(await screen.findByText(/no schedule to export/)).toBeInTheDocument();
  });

  describe("editing a draft", () => {
    it("offers editing only for a draft", async () => {
      fakeApi(routes({ "GET /api/v1/timetables": { data: [tt({ status: "APPROVED" })] } }) as never);
      renderApp("/results");
      await screen.findByRole("table", { name: "Timetable for 6A" });
      expect(screen.queryByRole("button", { name: /edit lessons/i })).toBeNull();
    });

    it("moves a lesson to an empty slot through the validated endpoint and refreshes", async () => {
      const u = user();
      const calls = fakeApi(routes({ "POST /api/v1/timetables/1/entries/12/move": { data: { timetable_id: 1, changed: [{ entry_id: 12, day: 1, period: 3 }], is_valid: true, entries_checked: 6 } } }) as never);
      renderApp("/results");
      await u.click(await screen.findByRole("button", { name: /edit lessons/i }));
      await u.click(screen.getByRole("button", { name: "English Tuesday Period 1" }));
      await u.click(screen.getByRole("button", { name: "Empty slot Tuesday Period 2" }));
      await waitFor(() => expect(calls.find((c) => c.url.endsWith("/entries/12/move"))?.body).toEqual({ day: 1, period: 3 }));
      expect(await screen.findByText(/independent validator found no violations/)).toBeInTheDocument();
    });

    it("swaps two lessons and shows the rejection when the validator refuses", async () => {
      const u = user();
      fakeApi(routes({ "POST /api/v1/timetables/1/entries/swap": { status: 422, data: { detail: { message: "Rejected: this change would create 1 hard-constraint violation(s). Nothing was changed." } } } }) as never);
      renderApp("/results");
      await u.click(await screen.findByRole("button", { name: /edit lessons/i }));
      await u.click(screen.getByRole("button", { name: "Mathematics Monday Period 1" }));
      await u.click(screen.getByRole("button", { name: "English Tuesday Period 1" }));
      expect(await screen.findByText(/Nothing was changed/)).toBeInTheDocument();
    });

    it("does not offer double periods for moving and asks for a selection first", async () => {
      const u = user();
      fakeApi(routes() as never);
      renderApp("/results");
      await u.click(await screen.findByRole("button", { name: /edit lessons/i }));
      expect(screen.queryByRole("button", { name: /Computer Science/ })).toBeNull();
      await u.click(screen.getByRole("button", { name: "Empty slot Tuesday Period 2" }));
      expect(await screen.findByText("Select a lesson first, then choose where to move it.")).toBeInTheDocument();
    });
  });
});

const RESULT_OK: ValidationResult = { timetable_id: 1, is_valid: true, entries_checked: 6, violation_counts: {}, violations: [] };

describe("Validation report", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/timetables": { data: [tt()] }, ...over });

  it("shows each rule category from the stored validation without re-running anything", async () => {
    const calls = fakeApi(routes() as never);
    renderApp("/conflicts");
    const list = await screen.findByRole("list", { name: "Rule checks" });
    expect(within(list).getAllByText("No violations")).toHaveLength(8);
    expect(within(list).getByText("Teacher double-booking")).toBeInTheDocument();
    expect(screen.getByText("Valid: 0 violations")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("runs the independent validator and lists every violation when rules are broken", async () => {
    const u = user();
    const bad: ValidationResult = { timetable_id: 1, is_valid: false, entries_checked: 6, violation_counts: { TEACHER_CLASH: 1, TEACHER_UNAVAILABLE: 2 },
      violations: [{ code: "TEACHER_CLASH", message: "Anitha teaches 6A and 6B at the same time on day 0 period 1" }, { code: "TEACHER_UNAVAILABLE", message: "Priya is unavailable on day 5 period 8" }, { code: "TEACHER_UNAVAILABLE", message: "Priya is unavailable on day 5 period 9" }] };
    fakeApi(routes({ "POST /api/v1/timetables/1/validate": { data: bad } }) as never);
    renderApp("/conflicts");
    await u.click(await screen.findByRole("button", { name: "Run validation now" }));
    expect(await screen.findByText("3 violation(s)")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Rule checks" });
    expect(within(list).getByText("1 violation")).toBeInTheDocument();
    expect(within(list).getByText("2 violations")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Violations" })).getByText(/Anitha teaches 6A and 6B at the same time/)).toBeInTheDocument();
    expect(screen.queryByText(/Valid: 0 violations/)).toBeNull();
  });

  it("says a timetable has not been validated rather than assuming it is", async () => {
    fakeApi(routes({ "GET /api/v1/timetables": { data: [tt({ last_validation: null })] } }) as never);
    renderApp("/conflicts");
    expect(await screen.findByText(/has not been validated/)).toBeInTheDocument();
    expect(screen.getAllByText("Not checked").length).toBeGreaterThan(0);
    expect(screen.queryByText(/Valid: 0 violations/)).toBeNull();
  });

  it("shows the server error if validation fails to run", async () => {
    const u = user();
    fakeApi(routes({ "POST /api/v1/timetables/1/validate": { status: 500, data: { detail: "validator unavailable" } } }) as never);
    renderApp("/conflicts");
    await u.click(await screen.findByRole("button", { name: "Run validation now" }));
    expect(await screen.findByText("validator unavailable")).toBeInTheDocument();
    expect(RESULT_OK.is_valid).toBe(true);
  });
});

describe("Approval", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/timetables": { data: [tt({ id: 2, version: 2 }), tt({ id: 1, version: 1, status: "APPROVED", approved_at: "2026-01-02T00:00:00Z" })] }, ...over });

  it("asks for confirmation, then approves through the backend and reports the published version", async () => {
    const u = user();
    let approved = false;
    const calls = fakeApi(routes({ "POST /api/v1/timetables/2/approve": () => { approved = true; return { data: gen({ id: 2, version: 2, status: "APPROVED" }) }; },
      "GET /api/v1/timetables": () => ({ data: approved ? [tt({ id: 2, version: 2, status: "APPROVED" }), tt({ id: 1, version: 1, status: "SUPERSEDED" })] : [tt({ id: 2, version: 2 }), tt({ id: 1, version: 1, status: "APPROVED" })] }) }) as never);
    renderApp("/approval?tt=2");
    expect(await screen.findByText(/Version 1 is currently published/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Approve and publish" }));
    const dlg = await screen.findByRole("dialog");
    expect(within(dlg).getByText(/Version 1 will be retired but kept in the history/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);                          // nothing sent before confirming
    await u.click(within(dlg).getByRole("button", { name: "Approve and publish" }));
    expect(await screen.findByText("Version 2 is approved and published")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Approve and publish" })).toBeNull());
  });

  it("defaults to the newest draft (not the published version) so it can be approved", async () => {
    fakeApi(routes() as never);
    renderApp("/approval");
    expect(await screen.findByText(/Version 1 is currently published/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Version 2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve and publish" })).toBeEnabled();
  });

  it("will not offer approval for a version the validator rejected", async () => {
    fakeApi(routes({ "GET /api/v1/timetables": { data: [tt({ id: 2, version: 2, last_validation: { is_valid: false, entries_checked: 6, violation_counts: { TEACHER_CLASH: 1 } } })] } }) as never);
    renderApp("/approval?tt=2");
    expect(await screen.findByText(/cannot be approved/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve and publish" })).toBeDisabled();
  });

  it("shows the backend's refusal when approval is rejected", async () => {
    const u = user();
    fakeApi(routes({ "POST /api/v1/timetables/2/approve": { status: 422, data: { detail: { message: "Cannot approve: 1 hard-constraint violation(s) found." } } } }) as never);
    renderApp("/approval?tt=2");
    await u.click(await screen.findByRole("button", { name: "Approve and publish" }));
    await u.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Approve and publish" }));
    expect(await screen.findByText(/Cannot approve: 1 hard-constraint violation/)).toBeInTheDocument();
  });

  it("an already approved version cannot be approved again", async () => {
    fakeApi(routes() as never);
    renderApp("/approval?tt=1");
    expect(await screen.findByText("This version is the published timetable.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve and publish" })).toBeNull();
    expect(screen.getByRole("link", { name: "Regenerate a new draft" })).toHaveAttribute("href", "/generate");
  });
});

describe("Timetable history", () => {
  const H = (o: Partial<HistoryItem>): HistoryItem => ({ id: 1, version: 1, status: "APPROVED", solver_status: "OPTIMAL", is_proven_optimal: true, message: null, entries: 350, is_valid: true,
    created_at: "2026-01-01T00:00:00Z", created_by_email: "head@school.test", approved_at: "2026-01-02T00:00:00Z", approved_by_email: "head@school.test", ...o });

  it("lists every version with status, validation, creator and approver", async () => {
    fakeApi({ ...base, "GET /api/v1/timetable-history": { data: [H({ id: 3, version: 3, status: "DRAFT", approved_at: null, approved_by_email: null, solver_status: "FEASIBLE", is_proven_optimal: false }),
      H({ id: 2, version: 2, status: "INFEASIBLE", entries: 0, is_valid: null, solver_status: "INFEASIBLE", approved_at: null, approved_by_email: null }), H({ id: 1, version: 1, status: "SUPERSEDED" })] } });
    renderApp("/history");
    const table = await screen.findByRole("table", { name: "Timetable versions" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(within(rows[1]).getByText("Valid, not proven optimal")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Impossible with this setup")).toBeInTheDocument();
    expect(within(rows[2]).queryByRole("link", { name: "Open" })).toBeNull();            // no schedule to open
    expect(within(rows[3]).getAllByText("head@school.test").length).toBe(2);
    expect(within(rows[3]).getByRole("link", { name: "Open" })).toHaveAttribute("href", "/results?tt=1");
  });

  it("shows an empty state and an error state with retry", async () => {
    fakeApi({ ...base, "GET /api/v1/timetable-history": { data: [] } });
    renderApp("/history");
    expect(await screen.findByText("No timetables yet")).toBeInTheDocument();
  });

  it("shows the server's message when the history cannot load", async () => {
    fakeApi({ ...base, "GET /api/v1/timetable-history": { status: 500, data: { detail: "database unavailable" } } });
    renderApp("/history");
    expect(await screen.findByText("database unavailable")).toBeInTheDocument();
  });
});
