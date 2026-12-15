// Token storage. sessionStorage (cleared when the tab closes) rather than localStorage to limit exposure;
// a JWT in any web storage is readable by injected script, so the CSP / no-third-party-script rule matters.
const KEY = "tt.access_token";

export const tokenStore = {
  get: (): string | null => sessionStorage.getItem(KEY),
  set: (t: string) => sessionStorage.setItem(KEY, t),
  clear: () => sessionStorage.removeItem(KEY),
};

/** Expiry (ms epoch) read from the JWT payload, for UX only - the server is the authority. */
export function tokenExpiryMs(token: string): number | null {
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return typeof payload.exp === "number" ? payload.exp * 1000 : null;
  } catch {
    return null;
  }
}
