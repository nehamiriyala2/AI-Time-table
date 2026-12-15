import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ME, OVERVIEW, SUBJECTS, SUMMARY, T1, fakeApi, fakeJwt, renderApp, signedIn } from "./utils";

const dashboardRoutes = {
  "GET /api/v1/auth/me": { data: ME },
  "GET /api/v1/dashboard/summary": { data: SUMMARY },
  "GET /api/v1/timetables": { data: [] },
  "GET /api/v1/dashboard/overview": { data: OVERVIEW },
};

describe("authentication & protected routes", () => {
  it("redirects an anonymous visitor to the login page and makes no data calls", async () => {
    const calls = fakeApi({});
    renderApp("/teachers");
    expect(await screen.findByRole("heading", { name: /principal sign in/i })).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("validates the login form before calling the API", async () => {
    const calls = fakeApi({});
    renderApp("/login");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByText("Email is required")).toBeInTheDocument();
    expect(screen.getByText("Password is required")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("shows a clear message for bad credentials and stores no token", async () => {
    fakeApi({ "POST /api/v1/auth/login": { status: 401, data: { detail: "Invalid email or password" } } });
    renderApp("/login");
    await userEvent.type(screen.getByLabelText(/email/i), "p@school.test");
    await userEvent.type(screen.getByLabelText(/password/i), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
    expect(sessionStorage.getItem("tt.access_token")).toBeNull();
  });

  it("signs in, stores the token, sends it as a bearer header and lands on the dashboard", async () => {
    const calls = fakeApi({
      "POST /api/v1/auth/login": { data: { access_token: fakeJwt(), token_type: "bearer", expires_in: 3600 } },
      ...dashboardRoutes,
    });
    renderApp("/login");
    await userEvent.type(screen.getByLabelText(/email/i), "p@school.test");
    await userEvent.type(screen.getByLabelText(/password/i), "correct-horse-battery");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect(sessionStorage.getItem("tt.access_token")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/login"))?.body).toEqual({ email: "p@school.test", password: "correct-horse-battery" });
  });

  it("returns to the login page with a notice when the server answers 401 mid-session", async () => {
    signedIn();
    fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/dashboard/summary": { status: 401, data: { detail: "Token expired" } },
      "GET /api/v1/timetables": { status: 401, data: { detail: "Token expired" } } });
    renderApp("/");
    expect(await screen.findByText(/session has expired/i)).toBeInTheDocument();
    expect(sessionStorage.getItem("tt.access_token")).toBeNull();
  });

  it("signs out and clears the token", async () => {
    signedIn();
    fakeApi(dashboardRoutes);
    renderApp("/");
    await userEvent.click(await screen.findByRole("button", { name: /sign out/i }));
    expect(await screen.findByRole("heading", { name: /principal sign in/i })).toBeInTheDocument();
    expect(sessionStorage.getItem("tt.access_token")).toBeNull();
  });
});

describe("dashboard", () => {
  beforeEach(signedIn);

  it("shows only backend figures and says plainly that nothing is generated or approved yet", async () => {
    fakeApi(dashboardRoutes);
    renderApp("/");
    expect(await screen.findByText("10")).toBeInTheDocument(); // active teachers
    expect(screen.getByText("ABC High School")).toBeInTheDocument();
    expect(await screen.findByText("No timetable is approved yet")).toBeInTheDocument();
    expect(screen.getByText("No activity yet")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument(); // periods per day
    expect(within(screen.getByRole("main")).getByRole("link", { name: /create ai timetable/i })).toHaveAttribute("href", "/generate");
  });

  it("badges a timetable 'Validated' only when the backend validation says so", async () => {
    const brief = { solver_status: "FEASIBLE", at: "2026-01-01T00:00:00Z", by_email: "head@school.test" };
    const mk = (over: Record<string, unknown>) => ({ ...OVERVIEW, ...over });
    fakeApi({ ...dashboardRoutes, "GET /api/v1/dashboard/overview": { data: mk({ latest: { ...brief, id: 3, version: 3, status: "DRAFT", is_valid: false }, approved: null,
      recent_activity: [{ at: "2026-01-01T00:00:00Z", kind: "generated", text: "Version 3 generated: draft (solver FEASIBLE)", timetable_id: 3 }] }) } });
    renderApp("/");
    const card = await screen.findByLabelText("Timetable status");
    expect(await within(card).findByText("Version 3")).toBeInTheDocument();
    expect(within(card).getByText("Violations")).toBeInTheDocument();
    expect(within(card).queryByText("Validated")).toBeNull();
    expect(within(card).queryByText("Proven optimal")).toBeNull(); // FEASIBLE is never labelled optimal
    expect(within(card).getByText("Valid, not proven optimal")).toBeInTheDocument();
    expect(screen.getByText("Version 3 generated: draft (solver FEASIBLE)")).toBeInTheDocument();
  });

  it("shows Validated and who approved, from the backend, for an approved version", async () => {
    const brief = { solver_status: "OPTIMAL", at: "2026-01-02T00:00:00Z", by_email: "head@school.test" };
    fakeApi({ ...dashboardRoutes, "GET /api/v1/dashboard/overview": { data: { ...OVERVIEW, approved: { ...brief, id: 1, version: 1, status: "APPROVED", is_valid: true } } } });
    renderApp("/");
    const card = await screen.findByLabelText("Timetable status");
    expect(await within(card).findByText("Validated")).toBeInTheDocument();
    expect(within(card).getByText(/by head@school.test/)).toBeInTheDocument();
    expect(within(card).getByText("Proven optimal")).toBeInTheDocument();
  });

  it("shows an error state with retry when the API fails", async () => {
    fakeApi({ ...dashboardRoutes, "GET /api/v1/dashboard/summary": { status: 500, data: { detail: "database unavailable" } } });
    renderApp("/");
    expect(await screen.findByText("database unavailable")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });
});

describe("teacher management", () => {
  beforeEach(signedIn);

  it("lists teachers from the API and passes the search term to the server", async () => {
    const calls = fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/teachers": { data: [T1] } });
    renderApp("/teachers");
    expect(await screen.findByText("Asha Rao")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/search teachers/i), "ash");
    await waitFor(() => expect(calls.some((c) => (c.params as { q?: string } | undefined)?.q === "ash")).toBe(true));
  });

  it("shows an empty state", async () => {
    fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/teachers": { data: [] } });
    renderApp("/teachers");
    expect(await screen.findByText("No teachers yet")).toBeInTheDocument();
  });

  it("blocks an invalid form client-side, then creates a teacher with the exact payload", async () => {
    const calls = fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/subjects": { data: SUBJECTS },
      "POST /api/v1/teachers": (c) => ({ status: 201, data: { ...(c.body as object), id: 9, primary_subject_name: "Art" } }),
      "GET /api/v1/teachers": { data: [] } });
    renderApp("/teachers/new");
    await userEvent.click(await screen.findByRole("button", { name: /create teacher/i }));
    expect(await screen.findByText("Name is required")).toBeInTheDocument();
    expect(screen.getByText("Choose a subject")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);

    await userEvent.type(screen.getByLabelText(/full name/i), "  Dev Nair ");
    await userEvent.selectOptions(screen.getByLabelText(/primary subject/i), "Art");
    await userEvent.clear(screen.getByLabelText(/max periods \/ day/i));
    await userEvent.type(screen.getByLabelText(/max periods \/ day/i), "8");
    await userEvent.clear(screen.getByLabelText(/max periods \/ week/i));
    await userEvent.type(screen.getByLabelText(/max periods \/ week/i), "5");
    await userEvent.click(screen.getByRole("button", { name: /create teacher/i }));
    expect(await screen.findByText("Daily limit cannot exceed the weekly limit")).toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText(/max periods \/ week/i));
    await userEvent.type(screen.getByLabelText(/max periods \/ week/i), "24");
    await userEvent.click(screen.getByRole("button", { name: /create teacher/i }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")).toBeTruthy());
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "Dev Nair", primary_subject_id: 2, max_daily_periods: 8,
      max_weekly_periods: 24, max_consecutive_periods: null, active: true });
    expect(await screen.findByRole("heading", { name: "Teachers" })).toBeInTheDocument(); // navigated back to the list
  });

  it("loads an existing teacher into the edit form and saves only through PATCH", async () => {
    const calls = fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/subjects": { data: SUBJECTS }, "GET /api/v1/teachers/7": { data: T1 },
      "PATCH /api/v1/teachers/7": { data: T1 }, "GET /api/v1/teachers": { data: [T1] } });
    renderApp("/teachers/7/edit");
    expect(await screen.findByDisplayValue("Asha Rao")).toBeInTheDocument();
    expect(screen.getByLabelText(/primary subject/i)).toHaveValue("1");
    await userEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("surfaces a server rejection on the form", async () => {
    fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/subjects": { data: SUBJECTS }, "GET /api/v1/teachers/7": { data: T1 },
      "PATCH /api/v1/teachers/7": { status: 422, data: { detail: "primary_subject_id 1 does not exist" } } });
    renderApp("/teachers/7/edit");
    await screen.findByDisplayValue("Asha Rao");
    await userEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("primary_subject_id 1 does not exist");
  });

  it("explains a refused delete (409) and keeps the teacher listed", async () => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
    fakeApi({ "GET /api/v1/auth/me": { data: ME }, "GET /api/v1/teachers": { data: [T1] },
      "DELETE /api/v1/teachers/7": { status: 409, data: { detail: "Teacher is referenced by stored timetables; deactivate instead of deleting" } } });
    renderApp("/teachers");
    await userEvent.click(await screen.findByRole("button", { name: "Delete Asha Rao" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/deactivate instead of deleting/i)).toBeInTheDocument();
    expect(screen.getByText("Asha Rao")).toBeInTheDocument();
  });
});

describe("unbuilt modules", () => {
  it("names the missing backend API and shows no data", async () => {
    signedIn();
    const calls = fakeApi({ "GET /api/v1/auth/me": { data: ME } });
    renderApp("/stats");
    expect(await screen.findByText(/not built yet/i)).toBeInTheDocument();
    expect(calls.filter((c) => c.url !== "/api/v1/auth/me")).toHaveLength(0);
  });
});
