import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, SESSION_EXPIRED_EVENT } from "./api";
import { tokenExpiryMs, tokenStore } from "./session";
import type { Me } from "./types";

type Status = "loading" | "authenticated" | "anonymous";
interface AuthCtx {
  status: Status;
  me: Me | null;
  sessionNotice: string | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}
const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState<Status>(tokenStore.get() ? "loading" : "anonymous");
  const [me, setMe] = useState<Me | null>(null);
  const [sessionNotice, setNotice] = useState<string | null>(null);

  const drop = useCallback((notice: string | null) => {
    tokenStore.clear();
    qc.clear();
    setMe(null);
    setStatus("anonymous");
    setNotice(notice);
  }, [qc]);

  // Restore a session on first load by asking the server who the token belongs to.
  useEffect(() => {
    if (!tokenStore.get()) return;
    let live = true;
    api.me().then((m) => live && (setMe(m), setStatus("authenticated"))).catch(() => live && drop(null));
    return () => { live = false; };
  }, [drop]);

  useEffect(() => {
    const onExpired = () => drop("Your session has expired. Please sign in again.");
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, [drop]);

  // Sign out at the token's own expiry rather than waiting for the next failing request.
  useEffect(() => {
    if (status !== "authenticated") return;
    const t = tokenStore.get();
    const exp = t ? tokenExpiryMs(t) : null;
    if (!exp) return;
    const id = window.setTimeout(() => drop("Your session has expired. Please sign in again."), Math.max(0, exp - Date.now()));
    return () => window.clearTimeout(id);
  }, [status, drop]);

  const login = useCallback(async (email: string, password: string) => {
    const tok = await api.login(email, password);
    tokenStore.set(tok.access_token);
    try {
      setMe(await api.me());
    } catch (e) {
      tokenStore.clear();
      throw e;
    }
    setNotice(null);
    setStatus("authenticated");
  }, []);

  const value = useMemo<AuthCtx>(() => ({ status, me, sessionNotice, login, logout: () => drop(null) }),
    [status, me, sessionNotice, login, drop]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be used inside <AuthProvider>");
  return c;
}
