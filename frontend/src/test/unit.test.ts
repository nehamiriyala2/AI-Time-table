import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from "axios";
import { getErrorMessage } from "../lib/errors";
import { passwordChangeSchema, teacherSchema } from "../lib/schemas";
import { tokenExpiryMs } from "../lib/session";
import { fakeJwt } from "./utils";

const axiosErr = (status: number, data: unknown, headers = {}) =>
  new AxiosError("x", String(status), {} as InternalAxiosRequestConfig, {}, { status, data, headers } as AxiosResponse);

describe("getErrorMessage", () => {
  it("reads string, validation-list and object details", () => {
    expect(getErrorMessage(axiosErr(409, { detail: "Teacher is referenced" }))).toBe("Teacher is referenced");
    expect(getErrorMessage(axiosErr(422, { detail: [{ loc: ["body", "name"], msg: "Value error, name must not be blank" }] })))
      .toBe("name: name must not be blank");
    expect(getErrorMessage(axiosErr(422, { detail: { message: "Cannot approve", violations: [] } }))).toBe("Cannot approve");
  });
  it("explains a network failure and lockouts", () => {
    expect(getErrorMessage(new AxiosError("Network Error"))).toMatch(/Cannot reach the server/);
    expect(getErrorMessage(axiosErr(429, { detail: "Too many" }, { "retry-after": "900" }))).toMatch(/15 minute/);
    expect(getErrorMessage(axiosErr(500, null))).toBe("Request failed (HTTP 500).");
  });
});

describe("teacherSchema", () => {
  const ok = { name: "A", primary_subject_id: 1, max_daily_periods: 6, max_weekly_periods: 30, max_consecutive_periods: null, active: true };
  it("accepts valid input and trims the name", () => {
    expect(teacherSchema.parse({ ...ok, name: "  Asha  " }).name).toBe("Asha");
  });
  it.each([
    [{ name: "   " }, "Name is required"],
    [{ primary_subject_id: 0 }, "Choose a subject"],
    [{ max_daily_periods: 9, max_weekly_periods: 5 }, "Daily limit cannot exceed the weekly limit"],
    [{ max_daily_periods: 13 }, "Daily limit must be at most 12"],
    [{ max_consecutive_periods: 0 }, "Consecutive limit must be at least 1"],
    [{ max_daily_periods: Number.NaN }, "Daily limit is required"],
  ])("rejects %j", (patch, message) => {
    const r = teacherSchema.safeParse({ ...ok, ...patch });
    expect(r.success).toBe(false);
    expect(r.error!.issues.map((i) => i.message)).toContain(message);
  });
});

describe("misc", () => {
  it("password change needs 12 chars and a matching confirmation", () => {
    expect(passwordChangeSchema.safeParse({ current_password: "a", new_password: "short", confirm: "short" }).success).toBe(false);
    expect(passwordChangeSchema.safeParse({ current_password: "a", new_password: "a-long-enough-pw", confirm: "different-one-xx" }).success).toBe(false);
    expect(passwordChangeSchema.safeParse({ current_password: "a", new_password: "a-long-enough-pw", confirm: "a-long-enough-pw" }).success).toBe(true);
  });
  it("reads token expiry and survives garbage", () => {
    expect(tokenExpiryMs(fakeJwt(60))).toBeGreaterThan(Date.now());
    expect(tokenExpiryMs("not-a-jwt")).toBeNull();
  });
});
