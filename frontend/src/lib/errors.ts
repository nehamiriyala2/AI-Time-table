import axios from "axios";

/** Turn any thrown value into a message a person can read. FastAPI's `detail` may be a string,
 *  a list of {loc,msg} validation items, or an object {message, violations}. */
export function getErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    if (!err.response) return "Cannot reach the server. Check your connection and that the API is running.";
    const detail = (err.response.data as { detail?: unknown } | undefined)?.detail;
    const text = detailToText(detail);
    if (err.response.status === 429) {
      const wait = err.response.headers?.["retry-after"];
      return `Too many attempts. ${wait ? `Try again in ${Math.ceil(Number(wait) / 60)} minute(s).` : "Try again later."}`;
    }
    if (text) return text;
    return `Request failed (HTTP ${err.response.status}).`;
  }
  return err instanceof Error ? err.message : "Something went wrong.";
}

function detailToText(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const loc = Array.isArray(d?.loc) ? d.loc.filter((p: unknown) => p !== "body").join(".") : "";
        const msg = String(d?.msg ?? "").replace(/^Value error, /, "");
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join("; ");
  }
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
  return null;
}

export const httpStatus = (err: unknown): number | undefined =>
  axios.isAxiosError(err) ? err.response?.status : undefined;
