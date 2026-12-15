import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ME, YEAR, deferred, fakeApi, mkClass, mkSection, mkSubject, renderApp, signedIn } from "./utils";

const base = { "GET /api/v1/auth/me": { data: ME } };
const user = () => userEvent.setup();
const dialog = () => screen.getByRole("dialog");
async function openAddSection(u: ReturnType<typeof userEvent.setup>) {
  const btn = await screen.findByRole("button", { name: "Add section" });
  await waitFor(() => expect(btn).toBeEnabled());   // disabled until the classes have loaded
  await u.click(btn);
}

beforeEach(signedIn);

describe("Subjects", () => {
  const maths = mkSubject({ usage: { teachers: 2, requirements: 5, timetable_entries: 0, preferences: 0 }, in_use: true });
  const art = mkSubject({ id: 2, name: "Art", code: "ART", is_practical: true, description: "Studio" });

  it("shows a loading state, then lists real rows with usage", async () => {
    const gate = deferred<{ data: unknown }>();
    fakeApi({ ...base, "GET /api/v1/subjects": () => gate.promise });
    renderApp("/subjects");
    expect(await screen.findByLabelText("Loading subjects")).toBeInTheDocument();
    gate.resolve({ data: [maths, art] });
    expect(await screen.findByText("Art")).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading subjects")).toBeNull();
    expect(screen.getByText("2 teachers, 5 requirements")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Subjects" })).getByText("Practical")).toBeInTheDocument();
  });

  it("shows an empty state, and a different one when filters hide everything", async () => {
    fakeApi({ ...base, "GET /api/v1/subjects": { data: [] } });
    renderApp("/subjects");
    expect(await screen.findByText("No subjects yet")).toBeInTheDocument();
    await user().type(screen.getByLabelText(/search subjects/i), "zzz");
    expect(await screen.findByText("No subjects match your filters")).toBeInTheDocument();
  });

  it("shows an error state with retry", async () => {
    let fail = true;
    fakeApi({ ...base, "GET /api/v1/subjects": () => (fail ? { status: 500, data: { detail: "database unavailable" } } : { data: [art] }) });
    renderApp("/subjects");
    expect(await screen.findByText("database unavailable")).toBeInTheDocument();
    fail = false;
    await user().click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText("Art")).toBeInTheDocument();
  });

  it("passes search and filters to the server", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/subjects": { data: [art] } });
    renderApp("/subjects");
    await screen.findByText("Art");
    const u = user();
    await u.type(screen.getByLabelText(/search subjects/i), "ar");
    await u.selectOptions(screen.getByLabelText("Status"), "inactive");
    await u.selectOptions(screen.getByLabelText("Type"), "practical");
    await waitFor(() => expect(calls.some((c) => JSON.stringify(c.params) === JSON.stringify({ q: "ar", active: false, is_practical: true }))).toBe(true));
  });

  it("validates the add form client-side before calling the API", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/subjects": { data: [] } });
    renderApp("/subjects");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Add subject" }));
    await u.click(within(dialog()).getByRole("button", { name: "Add subject" }));
    expect(await within(dialog()).findByText("Name is required")).toBeInTheDocument();
    expect(within(dialog()).getByText("Code is required")).toBeInTheDocument();
    await u.type(within(dialog()).getByLabelText(/subject name/i), "Biology");
    await u.type(within(dialog()).getByLabelText(/^code/i), "bio logy!");
    await u.click(within(dialog()).getByRole("button", { name: "Add subject" }));
    expect(await within(dialog()).findByText("Use letters, digits, '-' or '_' only")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("creates a subject with the exact payload, closes the dialog and confirms with a notification", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/subjects": { data: [] },
      "POST /api/v1/subjects": (c) => ({ status: 201, data: mkSubject({ ...(c.body as object), id: 9 }) }) });
    renderApp("/subjects");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Add subject" }));
    await u.type(within(dialog()).getByLabelText(/subject name/i), "  Biology ");
    await u.type(within(dialog()).getByLabelText(/^code/i), "bio");
    await u.selectOptions(within(dialog()).getByLabelText(/difficulty/i), "2");
    await u.click(within(dialog()).getByLabelText(/practical/i));
    await u.click(within(dialog()).getByRole("button", { name: "Add subject" }));
    expect(await screen.findByText(/Added “Biology”/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "Biology", code: "BIO", description: null, difficulty: 2,
      allow_consecutive: false, is_practical: true, active: true });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps the dialog open and shows the server's message for a duplicate code", async () => {
    fakeApi({ ...base, "GET /api/v1/subjects": { data: [] },
      "POST /api/v1/subjects": { status: 409, data: { detail: "A subject with this code already exists" } } });
    renderApp("/subjects");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Add subject" }));
    await u.type(within(dialog()).getByLabelText(/subject name/i), "Maths 2");
    await u.type(within(dialog()).getByLabelText(/^code/i), "MATH");
    await u.click(within(dialog()).getByRole("button", { name: "Add subject" }));
    expect(await within(dialog()).findByRole("alert")).toHaveTextContent("A subject with this code already exists");
  });

  it("edits a subject: prefilled form, PATCH payload", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/subjects": { data: [art] }, "PATCH /api/v1/subjects/2": (c) => ({ data: { ...art, ...(c.body as object) } }) });
    renderApp("/subjects");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Edit Art" }));
    expect(within(dialog()).getByDisplayValue("Art")).toBeInTheDocument();
    expect(within(dialog()).getByDisplayValue("Studio")).toBeInTheDocument();
    const name = within(dialog()).getByLabelText(/subject name/i);
    await u.clear(name);
    await u.type(name, "Fine Art");
    await u.click(within(dialog()).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Saved “Fine Art”/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")!.body).toMatchObject({ name: "Fine Art", code: "ART", description: "Studio", is_practical: true });
  });

  it("deactivates in one click", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/subjects": { data: [art] }, "PATCH /api/v1/subjects/2": { data: { ...art, active: false } } });
    renderApp("/subjects");
    await user().click(await screen.findByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ active: false }));
  });

  it("blocks deleting a subject that is in use, and confirms before deleting one that is not", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/subjects": { data: [maths, art] }, "DELETE /api/v1/subjects/2": { status: 204 } });
    renderApp("/subjects");
    expect(await screen.findByRole("button", { name: "Delete Maths" })).toBeDisabled();
    const u = user();
    await u.click(screen.getByRole("button", { name: "Delete Art" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);          // nothing happens until confirmed
    await u.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/Deleted “Art”/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
  });

  it("shows the server's reason when a delete is refused", async () => {
    fakeApi({ ...base, "GET /api/v1/subjects": { data: [art] },
      "DELETE /api/v1/subjects/2": { status: 409, data: { detail: "Subject is in use (1 teacher(s)); deactivate it instead of deleting" } } });
    renderApp("/subjects");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Delete Art" }));
    await u.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/deactivate it instead of deleting/)).toBeInTheDocument();
    expect(screen.getByText("Art")).toBeInTheDocument();
  });
});

describe("Classes", () => {
  const c6 = mkClass({ section_count: 2, active_section_count: 1 });

  it("asks for an academic year when none exists, and validates the year form", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/academic-years": { data: [] } });
    renderApp("/classes");
    expect(await screen.findByText("Create an academic year first")).toBeInTheDocument();
    const u = user();
    await u.click(screen.getAllByRole("button", { name: /new academic year/i })[0]);
    await u.click(within(dialog()).getByRole("button", { name: "Create year" }));
    expect(await within(dialog()).findByText("Name is required")).toBeInTheDocument();
    expect(within(dialog()).getByText("Start date is required")).toBeInTheDocument();
    await u.type(within(dialog()).getByLabelText("Name *"), "2026-27");
    await u.type(within(dialog()).getByLabelText(/starts/i), "2026-06-01");
    await u.type(within(dialog()).getByLabelText(/ends/i), "2026-05-01");
    await u.click(within(dialog()).getByRole("button", { name: "Create year" }));
    expect(await within(dialog()).findByText("End date must be after the start date")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("creates an academic year with the exact payload", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/academic-years": { data: [] }, "GET /api/v1/classes": { data: [] },
      "POST /api/v1/academic-years": { status: 201, data: YEAR } });
    renderApp("/classes");
    await screen.findByText("Create an academic year first");
    const u = user();
    await u.click(screen.getAllByRole("button", { name: /new academic year/i })[0]);
    await u.type(within(dialog()).getByLabelText("Name *"), "2026-27");
    await u.type(within(dialog()).getByLabelText(/starts/i), "2026-06-01");
    await u.type(within(dialog()).getByLabelText(/ends/i), "2027-03-31");
    await u.click(within(dialog()).getByRole("button", { name: "Create year" }));
    expect(await screen.findByText(/Created academic year 2026-27/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "2026-27", start_date: "2026-06-01", end_date: "2027-03-31" });
  });

  it("lists classes, a grade overview built only from real data, and section counts", async () => {
    fakeApi({ ...base, "GET /api/v1/academic-years": { data: [YEAR] }, "GET /api/v1/classes": { data: [c6] } });
    renderApp("/classes");
    const overview = await screen.findByRole("region", { name: "Grade overview" });
    expect(await within(overview).findByText("sections")).toBeInTheDocument();                // Grade 6 has 2
    expect(within(overview).getByRole("button", { name: "+ Set up Grade 7" })).toBeInTheDocument();   // missing grades are NOT faked
    expect(within(overview).getAllByRole("button", { name: /Set up Grade/ })).toHaveLength(4);
    const table = screen.getByRole("table", { name: "Classes" });
    expect(within(table).getByText("(1 active)")).toBeInTheDocument();
  });

  it("only offers grades that do not exist yet, and posts year + grade", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/academic-years": { data: [YEAR] }, "GET /api/v1/classes": { data: [c6] },
      "POST /api/v1/classes": { status: 201, data: mkClass({ id: 2, grade: 7, name: "Grade 7" }) } });
    renderApp("/classes");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Add class" }));
    const options = within(within(dialog()).getByLabelText(/grade/i)).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Grade 7", "Grade 8", "Grade 9", "Grade 10"]);
    await u.selectOptions(within(dialog()).getByLabelText(/grade/i), "Grade 9");
    await u.click(within(dialog()).getByRole("button", { name: "Add class" }));
    expect(await screen.findByText(/Added Grade 7/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ academic_year_id: 1, grade: 9, active: true });
  });

  it("surfaces a duplicate-class rejection from the server", async () => {
    fakeApi({ ...base, "GET /api/v1/academic-years": { data: [YEAR] }, "GET /api/v1/classes": { data: [] },
      "POST /api/v1/classes": { status: 409, data: { detail: "Grade 6 already exists in this academic year" } } });
    renderApp("/classes");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Add class" }));
    await u.click(within(dialog()).getByRole("button", { name: "Add class" }));
    expect(await within(dialog()).findByRole("alert")).toHaveTextContent("Grade 6 already exists in this academic year");
  });

  it("disables deleting a class that has sections and locks its grade when editing", async () => {
    const calls = fakeApi({ ...base, "GET /api/v1/academic-years": { data: [YEAR] }, "GET /api/v1/classes": { data: [c6] },
      "PATCH /api/v1/classes/1": (c) => ({ data: { ...c6, ...(c.body as object) } }) });
    renderApp("/classes");
    expect(await screen.findByRole("button", { name: "Delete Grade 6" })).toBeDisabled();
    const u = user();
    await u.click(screen.getByRole("button", { name: "Edit Grade 6" }));
    expect(within(dialog()).getByLabelText(/grade/i)).toBeDisabled();
    await u.click(within(dialog()).getByLabelText(/^active/i));
    await u.click(within(dialog()).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ grade: 6, active: false }));
  });

  it("lets the principal make another academic year current", async () => {
    const y2 = { ...YEAR, id: 2, name: "2027-28", is_current: false };
    const calls = fakeApi({ ...base, "GET /api/v1/academic-years": { data: [y2, YEAR] }, "GET /api/v1/classes": { data: [] },
      "PATCH /api/v1/academic-years/2": { data: { ...y2, is_current: true } } });
    renderApp("/classes");
    const u = user();
    await u.selectOptions(await screen.findByLabelText("Academic year"), "2027-28");
    await u.click(await screen.findByRole("button", { name: "Make current year" }));
    expect(await screen.findByText(/2027-28 is now the current academic year/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ is_current: true });
  });
});

describe("Sections", () => {
  const s6a = mkSection({ usage: { requirements: 4, timetable_entries: 0, teacher_assignments: 1, preferences: 0 }, in_use: true });
  const s7a = mkSection({ id: 2, class_id: 2, grade: 7, name: "7A", active: false });
  const routes = (extra: Parameters<typeof fakeApi>[0] = {}) => ({ ...base, "GET /api/v1/academic-years": { data: [YEAR] },
    "GET /api/v1/classes": { data: [mkClass({ id: 1 }), mkClass({ id: 2, grade: 7, name: "Grade 7" })] }, ...extra });

  it("lists sections with counts, usage and status", async () => {
    const gate = deferred<{ data: unknown }>();
    fakeApi(routes({ "GET /api/v1/sections": () => gate.promise }));
    renderApp("/sections");
    expect(await screen.findByLabelText("Loading sections")).toBeInTheDocument();
    gate.resolve({ data: [s6a, s7a] });
    expect(await screen.findByText("6A")).toBeInTheDocument();
    expect(screen.getByText("2 sections · 1 active")).toBeInTheDocument();
    expect(screen.getByText("4 requirements, 1 teacher")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Sections" })).getByText("Inactive")).toBeInTheDocument();
  });

  it("filters by grade and search on the server", async () => {
    const calls = fakeApi(routes({ "GET /api/v1/sections": { data: [s6a] } }));
    renderApp("/sections");
    await screen.findByText("6A");
    const u = user();
    await u.selectOptions(screen.getByLabelText("Grade"), "Grade 6");
    await u.type(screen.getByLabelText(/search sections/i), "6a");
    await waitFor(() => expect(calls.some((c) => (c.params as { grade?: number; q?: string })?.grade === 6 && (c.params as { q?: string })?.q === "6a")).toBe(true));
  });

  it("guides the principal to create a class first when none exists", async () => {
    fakeApi({ ...base, "GET /api/v1/academic-years": { data: [YEAR] }, "GET /api/v1/classes": { data: [] }, "GET /api/v1/sections": { data: [] } });
    renderApp("/sections");
    expect(await screen.findByText("Add a class first")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /add section/i })).toBeDisabled();
  });

  it("validates the label, then creates the section with an upper-cased label", async () => {
    const calls = fakeApi(routes({ "GET /api/v1/sections": { data: [] },
      "POST /api/v1/sections": { status: 201, data: mkSection({ id: 5, label: "B", name: "6B" }) } }));
    renderApp("/sections");
    const u = user();
    await openAddSection(u);
    await u.click(within(dialog()).getByRole("button", { name: "Add section" }));
    expect(await within(dialog()).findByText("Section label is required")).toBeInTheDocument();
    await u.type(within(dialog()).getByLabelText(/section label/i), "a b");
    await u.click(within(dialog()).getByRole("button", { name: "Add section" }));
    expect(await within(dialog()).findByText("Letters and digits only, e.g. A or B")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    const label = within(dialog()).getByLabelText(/section label/i);
    await u.clear(label);
    await u.type(label, "b");
    await u.click(within(dialog()).getByRole("button", { name: "Add section" }));
    expect(await screen.findByText(/Added section 6B/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ class_id: 1, label: "B", active: true });
  });

  it("shows the server's message for a duplicate section or invalid class", async () => {
    fakeApi(routes({ "GET /api/v1/sections": { data: [] },
      "POST /api/v1/sections": { status: 409, data: { detail: "Section 6A already exists in this class and academic year" } } }));
    renderApp("/sections");
    const u = user();
    await openAddSection(u);
    await u.type(within(dialog()).getByLabelText(/section label/i), "A");
    await u.click(within(dialog()).getByRole("button", { name: "Add section" }));
    expect(await within(dialog()).findByRole("alert")).toHaveTextContent("Section 6A already exists");
  });

  it("edits only label and status; the class cannot be changed", async () => {
    const calls = fakeApi(routes({ "GET /api/v1/sections": { data: [s7a] }, "PATCH /api/v1/sections/2": (c) => ({ data: { ...s7a, ...(c.body as object) } }) }));
    renderApp("/sections");
    const u = user();
    await u.click(await screen.findByRole("button", { name: "Edit 7A" }));
    expect(within(dialog()).getByLabelText(/class/i)).toBeDisabled();
    const label = within(dialog()).getByLabelText(/section label/i);
    await u.clear(label);
    await u.type(label, "c");
    await u.click(within(dialog()).getByLabelText(/^active/i));
    await u.click(within(dialog()).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ label: "C", active: true }));
  });

  it("protects sections that have history and confirms before deleting an unused one", async () => {
    const unused = mkSection({ id: 3, label: "Z", name: "6Z" });
    const calls = fakeApi(routes({ "GET /api/v1/sections": { data: [s6a, unused] }, "DELETE /api/v1/sections/3": { status: 204 } }));
    renderApp("/sections");
    expect(await screen.findByRole("button", { name: "Delete 6A" })).toBeDisabled();
    const u = user();
    await u.click(screen.getByRole("button", { name: "Delete 6Z" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await u.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/Deleted section 6Z/)).toBeInTheDocument();
  });

  it("shows an error state when sections cannot be loaded", async () => {
    fakeApi(routes({ "GET /api/v1/sections": { status: 500, data: { detail: "database unavailable" } } }));
    renderApp("/sections");
    expect(await screen.findByText("database unavailable")).toBeInTheDocument();
  });
});

describe("module wiring", () => {
  it("no longer shows Subjects, Classes or Sections as 'coming soon' and offers only active subjects to teachers", async () => {
    fakeApi({ ...base, "GET /api/v1/subjects": { data: [mkSubject(), mkSubject({ id: 2, name: "Old", code: "OLD", active: false })] } });
    renderApp("/teachers/new");
    const select = await screen.findByLabelText(/primary subject/i);
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Select a subject…", "Maths"]);
    for (const name of ["Subjects", "Classes", "Sections"]) {
      const link = screen.getByRole("link", { name });
      expect(link).not.toHaveTextContent(/soon/i);
    }
  });
});
