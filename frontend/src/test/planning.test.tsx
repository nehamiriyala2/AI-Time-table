import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Assignment, Availability, ScheduleStructure, SectionOverview, SectionRequirements, TeacherWorkload } from "../lib/types";
import { ME, T1, deferred, fakeApi, mkSection, mkSubject, renderApp, signedIn } from "./utils";

const base = { "GET /api/v1/auth/me": { data: ME } };
const user = () => userEvent.setup();
beforeEach(signedIn);

const PERIODS = [1, 2, 3].map((n) => ({ number: n, kind: "TEACHING" as const, label: `P${n}`, start_time: `${String(8 + n).padStart(2, "0")}:00`, end_time: `${String(8 + n).padStart(2, "0")}:45` }));
const STRUCT: ScheduleStructure = { configured: true, working_days: [0, 1], working_day_names: ["Monday", "Tuesday"], periods: PERIODS,
  teaching_periods_per_day: 3, weekly_capacity: 6, double_capacity: 4, single_teacher_per_section_subject: true };
const mkAssign = (o: Partial<Assignment> = {}): Assignment => ({ id: 1, teacher_id: 7, teacher_name: "Asha Rao", teacher_active: true, subject_id: 1, subject_name: "Maths",
  subject_active: true, section_id: 1, section_name: "6A", section_active: true, grade: 6, academic_year_name: "2026-27", active: true, required_periods: 5, ...o });
const WL: TeacherWorkload = { teacher_id: 7, teacher_name: "Asha Rao", teacher_active: true, subject_id: 1, subject_name: "Maths", max_daily_periods: 6, max_weekly_periods: 28,
  max_consecutive_periods: null, assigned_sections: ["6A"], assigned_section_count: 1, required_weekly_periods: 5, sections_without_requirement: [], utilisation_percent: 18, overloaded: false };

describe("Teacher assignments", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/teachers": { data: [T1] }, "GET /api/v1/sections": { data: [mkSection(), mkSection({ id: 2, label: "B", name: "6B" })] },
    "GET /api/v1/teacher-assignments": { data: [mkAssign()] }, "GET /api/v1/teacher-assignments/workload": { data: [WL] }, ...over });

  it("lists assignments with subject, section and required periods, plus workload", async () => {
    fakeApi(routes() as never);
    renderApp("/assignments");
    const table = await screen.findByRole("table", { name: "Assignments" });
    expect(within(table).getByText("Asha Rao")).toBeInTheDocument();
    expect(within(table).getByText("Maths")).toBeInTheDocument();
    expect(within(table).getByText("5")).toBeInTheDocument();
    expect(within(await screen.findByRole("table", { name: "Teacher workload" })).getByText("5 / 28")).toBeInTheDocument();
  });

  it("shows loading, empty and error states", async () => {
    const gate = deferred<{ data: unknown }>();
    fakeApi(routes({ "GET /api/v1/teacher-assignments": () => gate.promise }) as never);
    renderApp("/assignments");
    expect(await screen.findByLabelText("Loading assignments")).toBeInTheDocument();
    gate.resolve({ data: [] });
    expect(await screen.findByText("No assignments yet")).toBeInTheDocument();
  });

  it("shows the server's message when the list fails", async () => {
    fakeApi(routes({ "GET /api/v1/teacher-assignments": { status: 500, data: { detail: "database unavailable" } } }) as never);
    renderApp("/assignments");
    expect(await screen.findByText("database unavailable")).toBeInTheDocument();
  });

  it("assigns a teacher to several sections in one request and validates first", async () => {
    const u = user();
    const calls = fakeApi(routes({ "POST /api/v1/teacher-assignments/bulk": { status: 201, data: { created: [mkAssign({ id: 2, section_id: 2, section_name: "6B" })], already_assigned: [1] } } }) as never);
    renderApp("/assignments");
    await u.click(await screen.findByRole("button", { name: "Assign teacher" }));
    const dlg = await screen.findByRole("dialog");
    await u.click(within(dlg).getByRole("button", { name: /assign/i, hidden: false }));
    expect(await within(dlg).findByText("Choose a teacher.")).toBeInTheDocument();
    await u.selectOptions(within(dlg).getByLabelText(/^Teacher/), "7");
    expect(within(dlg).getByText("Maths", { selector: "strong" })).toBeInTheDocument();       // subject shown from the teacher
    await u.click(within(dlg).getByRole("button", { name: /assign/i }));
    expect(await within(dlg).findByText("Choose at least one section.")).toBeInTheDocument();
    await u.click(within(dlg).getByLabelText("6A")); await u.click(within(dlg).getByLabelText("6B"));
    await u.click(within(dlg).getByRole("button", { name: /assign 2 sections/i }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ teacher_id: 7, section_ids: [1, 2] }));
    expect(await screen.findByText(/Assigned 1 section; 1 already assigned/)).toBeInTheDocument();
  });

  it("shows a backend rejection inside the dialog", async () => {
    const u = user();
    fakeApi(routes({ "POST /api/v1/teacher-assignments/bulk": { status: 422, data: { detail: "Asha Rao is inactive" } } }) as never);
    renderApp("/assignments");
    await u.click(await screen.findByRole("button", { name: "Assign teacher" }));
    const dlg = await screen.findByRole("dialog");
    await u.selectOptions(within(dlg).getByLabelText(/^Teacher/), "7");
    await u.click(within(dlg).getByLabelText("6A"));
    await u.click(within(dlg).getByRole("button", { name: /assign 1 section/i }));
    expect(await within(dlg).findByText("Asha Rao is inactive")).toBeInTheDocument();
  });

  it("deactivates and removes an assignment", async () => {
    const u = user();
    const calls = fakeApi(routes({ "PATCH /api/v1/teacher-assignments/1": () => ({ data: mkAssign({ active: false }) }), "DELETE /api/v1/teacher-assignments/1": { status: 204 } }) as never);
    renderApp("/assignments");
    await u.click(await screen.findByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ active: false }));
    await u.click(screen.getByRole("button", { name: "Remove Asha Rao from 6A" }));
    await u.click(await screen.findByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("passes filters to the server", async () => {
    const u = user();
    const calls = fakeApi(routes() as never);
    renderApp("/assignments");
    await screen.findByRole("table", { name: "Assignments" });
    await u.selectOptions(screen.getByLabelText("Status"), "inactive");
    await waitFor(() => expect(calls.some((c) => c.url === "/api/v1/teacher-assignments" && (c.params as { active?: boolean })?.active === false)).toBe(true));
  });
});

const grid = (blocked: string[] = []): Availability => ({ teacher_id: 7, teacher_name: "Asha Rao", configured: true, working_days: [0, 1], periods: PERIODS,
  days: [0, 1].map((d) => ({ day: d, name: d ? "Tuesday" : "Monday", available: Object.fromEntries([1, 2, 3].map((p) => [String(p), !blocked.includes(`${d}:${p}`)])) })),
  limits: { max_daily_periods: 3, max_weekly_periods: 6, max_consecutive_periods: null }, available_periods_per_week: 6 - blocked.length, available_per_day: { "0": 3, "1": 3 },
  effective_weekly_capacity: 6, required_weekly_periods: 5, issues: [] });

describe("Teacher availability", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/teachers": { data: [T1] }, "GET /api/v1/teachers/7/availability": { data: grid(["0:2"]) }, ...over });

  it("renders the grid from the backend", async () => {
    fakeApi(routes() as never);
    renderApp("/availability");
    const off = await screen.findByRole("button", { name: "Monday period 2: unavailable" });
    expect(off).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Monday period 1: available" })).toHaveAttribute("aria-pressed", "true");
  });

  it("saves exactly the blocked cells and the limits", async () => {
    const u = user();
    const calls = fakeApi(routes({ "PUT /api/v1/teachers/7/availability": () => ({ data: grid(["0:2", "1:3"]) }) }) as never);
    renderApp("/availability");
    await u.click(await screen.findByRole("button", { name: "Tuesday period 3: available" }));
    await u.clear(screen.getByLabelText("Max periods per week")); await u.type(screen.getByLabelText("Max periods per week"), "5");
    await u.click(screen.getByRole("button", { name: "Save availability" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      unavailable: [{ day: 0, period: 2 }, { day: 1, period: 3 }], limits: { max_daily_periods: 3, max_weekly_periods: 5, max_consecutive_periods: null } }));
    expect(await screen.findByText("Saved availability for Asha Rao")).toBeInTheDocument();
  });

  it("blocks a whole day with one click", async () => {
    const u = user();
    const calls = fakeApi(routes({ "PUT /api/v1/teachers/7/availability": () => ({ data: grid() }) }) as never);
    renderApp("/availability");
    await screen.findByRole("button", { name: "Monday period 1: available" });
    await u.click(screen.getAllByRole("button", { name: "Block day" })[1]);
    await u.click(screen.getByRole("button", { name: "Save availability" }));
    await waitFor(() => expect((calls.find((c) => c.method === "PUT")?.body as { unavailable: unknown[] }).unavailable).toEqual(
      [{ day: 0, period: 2 }, { day: 1, period: 1 }, { day: 1, period: 2 }, { day: 1, period: 3 }]));
  });

  it("rejects a daily limit above the weekly limit without calling the server", async () => {
    const u = user();
    const calls = fakeApi(routes() as never);
    renderApp("/availability");
    const daily = await screen.findByLabelText("Max periods per day");
    await u.clear(daily); await u.type(daily, "9");
    expect(await screen.findByText("The daily limit cannot be higher than the weekly limit.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save availability" })).toBeDisabled();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("shows server-side impossibility warnings and rejections", async () => {
    const u = user();
    fakeApi(routes({ "GET /api/v1/teachers/7/availability": { data: { ...grid(), issues: [{ level: "error", code: "DEMAND_EXCEEDS_CAPACITY", message: "Assigned sections need 16 periods/week but only 12 fit." }] } },
      "PUT /api/v1/teachers/7/availability": { status: 422, data: { detail: "day 5 is not a working day" } } }) as never);
    renderApp("/availability");
    expect(await screen.findByText(/need 16 periods\/week but only 12 fit/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Monday period 1: available" }));
    await u.click(screen.getByRole("button", { name: "Save availability" }));
    expect(await screen.findByText("day 5 is not a working day")).toBeInTheDocument();
  });

  it("says so when the school week is not configured", async () => {
    fakeApi(routes({ "GET /api/v1/teachers/7/availability": { data: { ...grid(), configured: false, days: [], periods: [], issues: [{ level: "error", code: "STRUCTURE_NOT_CONFIGURED", message: "The school week is not configured." }] } } }) as never);
    renderApp("/availability");
    expect(await screen.findByText("The school week is not configured.")).toBeInTheDocument();
  });
});

const OV: SectionOverview[] = [
  { section_id: 1, section_name: "6A", grade: 6, academic_year_name: "2026-27", active: true, subjects: 2, capacity: 6, allocated: 5, remaining: 1, subjects_without_teacher: 1 },
  { section_id: 2, section_name: "6B", grade: 6, academic_year_name: "2026-27", active: true, subjects: 0, capacity: 6, allocated: 0, remaining: 6, subjects_without_teacher: 0 }];
const SECREQ: SectionRequirements = { section_id: 1, section_name: "6A", capacity: 6, allocated: 5, remaining: 1, double_capacity: 4, doubles_allocated: 1, issues: [],
  requirements: [{ id: 1, section_id: 1, section_name: "6A", subject_id: 1, subject_name: "Maths", subject_code: "MATH", subject_active: true, weekly_periods: 3, double_blocks: 0, double_periods: 0, single_periods: 3, session_type: "REGULAR", eligible_teachers: 1 },
    { id: 2, section_id: 1, section_name: "6A", subject_id: 2, subject_name: "Lab", subject_code: "LAB", subject_active: true, weekly_periods: 2, double_blocks: 1, double_periods: 2, single_periods: 0, session_type: "LAB", eligible_teachers: 0 }] };

describe("Weekly requirements", () => {
  const routes = (over: Record<string, unknown> = {}) => ({ ...base, "GET /api/v1/schedule-structure": { data: STRUCT }, "GET /api/v1/requirements/overview": { data: OV },
    "GET /api/v1/subjects": { data: [mkSubject(), mkSubject({ id: 2, name: "Lab", code: "LAB", is_practical: true })] }, "GET /api/v1/sections/1/requirements": { data: SECREQ },
    "GET /api/v1/sections/2/requirements": { data: { ...SECREQ, section_id: 2, section_name: "6B", allocated: 0, remaining: 6, requirements: [] } }, ...over });

  it("shows the section-wise allocation: allocated, remaining and status", async () => {
    fakeApi(routes() as never);
    renderApp("/requirements");
    const table = await screen.findByRole("table", { name: "Section allocation" });
    expect(within(table).getByText("5 / 6")).toBeInTheDocument();
    expect(within(table).getByText("1 without teacher")).toBeInTheDocument();
    expect(within(table).getByText("Not configured")).toBeInTheDocument();
    expect(screen.getByText((_, el) => el?.tagName === "P" && /Each section has 6 teaching periods a week \(2 days . 3 periods\), room for up to 4 double/.test(el.textContent ?? ""))).toBeInTheDocument();
  });

  it("tells the principal to configure the week first when it is not configured", async () => {
    fakeApi(routes({ "GET /api/v1/schedule-structure": { data: { ...STRUCT, configured: false, working_days: [], periods: [], weekly_capacity: 0, double_capacity: 0 } } }) as never);
    renderApp("/requirements");
    expect(await screen.findByText(/school week is not configured yet/i)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Configure 6A" })).toBeDisabled();
  });

  it("edits a section, blocks an over-capacity total, then saves the bulk set", async () => {
    const u = user();
    const calls = fakeApi(routes({ "PUT /api/v1/sections/1/requirements": () => ({ data: SECREQ }) }) as never);
    renderApp("/requirements");
    await u.click(await screen.findByRole("button", { name: "Configure 6A" }));
    const dlg = await screen.findByRole("dialog");
    const maths = await within(dlg).findByLabelText("Maths periods per week");
    expect(maths).toHaveValue("3");
    await u.clear(maths); await u.type(maths, "5");                                   // 5 + 2 = 7 > 6
    expect(await within(dlg).findByText("1 too many for one week")).toBeInTheDocument();
    expect(within(dlg).getByRole("button", { name: "Save requirements" })).toBeDisabled();
    await u.clear(maths); await u.type(maths, "4");
    await u.click(within(dlg).getByRole("button", { name: "Save requirements" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ requirements: [
      { subject_id: 1, weekly_periods: 4, double_blocks: 0, session_type: "REGULAR" }, { subject_id: 2, weekly_periods: 2, double_blocks: 1, session_type: "LAB" }] }));
  });

  it("requires at least one double for a lab and checks doubles against periods", async () => {
    const u = user();
    fakeApi(routes() as never);
    renderApp("/requirements");
    await u.click(await screen.findByRole("button", { name: "Configure 6A" }));
    const dlg = await screen.findByRole("dialog");
    const doubles = await within(dlg).findByLabelText("Lab double blocks");
    await u.clear(doubles); await u.type(doubles, "0");
    expect(await within(dlg).findByText("A lab or practical needs at least 1 double.")).toBeInTheDocument();
    await u.clear(doubles); await u.type(doubles, "2");
    expect(await within(dlg).findByText("2 double(s) need 4 periods.")).toBeInTheDocument();
  });

  it("shows the backend's rejection and can copy from another section", async () => {
    const u = user();
    const calls = fakeApi(routes({ "PUT /api/v1/sections/2/requirements": { status: 422, data: { detail: "Section 6B: subject 'Lab' is inactive" } },
      "POST /api/v1/sections/2/requirements/copy-from/1": () => ({ data: SECREQ }) }) as never);
    renderApp("/requirements");
    await u.click(await screen.findByRole("button", { name: "Configure 6B" }));
    const dlg = await screen.findByRole("dialog");
    const maths = await within(dlg).findByLabelText("Maths periods per week");
    await u.clear(maths); await u.type(maths, "2");
    await u.click(within(dlg).getByRole("button", { name: "Save requirements" }));
    expect(await within(dlg).findByText("Section 6B: subject 'Lab' is inactive")).toBeInTheDocument();
    await u.selectOptions(within(dlg).getByLabelText("Copy from another section"), "1");
    await u.click(within(dlg).getByRole("button", { name: /Copy/ }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("copy-from/1"))).toBe(true));
  });
});

describe("Periods & school week", () => {
  it("saves working days", async () => {
    const u = user();
    const calls = fakeApi({ ...base, "GET /api/v1/schedule-structure": { data: STRUCT }, "PUT /api/v1/school-settings": () => ({ data: STRUCT }) });
    renderApp("/periods");
    await u.click(await screen.findByLabelText("Wednesday"));
    await u.click(screen.getByRole("button", { name: "Save working days" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ working_days: [0, 1, 2], single_teacher_per_section_subject: true }));
  });

  it("validates period times locally and sends the full slot list", async () => {
    const u = user();
    const calls = fakeApi({ ...base, "GET /api/v1/schedule-structure": { data: STRUCT }, "PUT /api/v1/period-slots": () => ({ data: STRUCT }) });
    renderApp("/periods");
    const end = await screen.findByLabelText("Period 2 end");
    await u.clear(end); await u.type(end, "09:00");                                  // ends before it starts (start 10:00)
    expect(await screen.findByText("The end time must be after the start.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save periods" })).toBeDisabled();
    await u.clear(end); await u.type(end, "10:45");
    await u.selectOptions(screen.getByLabelText("Period 3 type"), "LUNCH");
    await u.click(screen.getByRole("button", { name: "Save periods" }));
    await waitFor(() => expect((calls.find((c) => c.method === "PUT" && c.url.endsWith("period-slots"))?.body as { slots: { kind: string }[] }).slots.map((s) => s.kind)).toEqual(["TEACHING", "TEACHING", "LUNCH"]));
  });

  it("starts empty with no assumed defaults when nothing is configured", async () => {
    fakeApi({ ...base, "GET /api/v1/schedule-structure": { data: { ...STRUCT, configured: false, working_days: [], working_day_names: [], periods: [], weekly_capacity: 0, double_capacity: 0 } } });
    renderApp("/periods");
    expect(await screen.findByText(/no defaults are assumed/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save working days" })).toBeDisabled();
  });
});
