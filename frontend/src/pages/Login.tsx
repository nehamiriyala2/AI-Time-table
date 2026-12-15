import { zodResolver } from "@hookform/resolvers/zod";
import { CalendarRange } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Button } from "../components/ui/Button";
import { TextField } from "../components/ui/Field";
import { InlineAlert } from "../components/ui/States";
import { useAuth } from "../lib/auth";
import { getErrorMessage, httpStatus } from "../lib/errors";
import { loginSchema, type LoginValues } from "../lib/schemas";

export function Login() {
  const { status, login, sessionNotice } = useAuth();
  const nav = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } =
    useForm<LoginValues>({ resolver: zodResolver(loginSchema), defaultValues: { email: "", password: "" } });

  if (status === "authenticated") return <Navigate to={from} replace />;

  const submit = handleSubmit(async (v) => {
    setError(null);
    try {
      await login(v.email, v.password);
      nav(from, { replace: true });
    } catch (e) {
      setError(httpStatus(e) === 401 ? "Invalid email or password." : getErrorMessage(e));
    }
  });

  return (
    <div className="grid min-h-full lg:grid-cols-2">
      <div className="relative hidden flex-col justify-between bg-brand-800 p-12 text-white lg:flex">
        <div className="flex items-center gap-3"><CalendarRange className="size-7" aria-hidden /><span className="text-lg font-semibold">Timetable Studio</span></div>
        <div>
          <h2 className="max-w-md text-4xl font-semibold leading-tight tracking-tight">Conflict-free timetables, generated and verified.</h2>
          <p className="mt-4 max-w-md text-brand-100">Every published schedule passes an independent hard-constraint validator before it can be approved.</p>
        </div>
        <p className="text-sm text-brand-200">Principal access only</p>
      </div>
      <main className="flex items-center justify-center bg-white p-6">
        <form onSubmit={submit} noValidate className="w-full max-w-sm space-y-5" aria-labelledby="login-title">
          <div>
            <h1 id="login-title" className="text-2xl font-semibold tracking-tight">Principal sign in</h1>
            <p className="mt-1 text-sm text-muted">Use the account provisioned for you by your administrator.</p>
          </div>
          {sessionNotice && !error && <InlineAlert tone="info">{sessionNotice}</InlineAlert>}
          {error && <InlineAlert>{error}</InlineAlert>}
          <TextField label="Email" type="email" autoComplete="username" required error={errors.email?.message} {...register("email")} />
          <TextField label="Password" type="password" autoComplete="current-password" required error={errors.password?.message} {...register("password")} />
          <Button type="submit" className="w-full" loading={isSubmitting}>Sign in</Button>
        </form>
      </main>
    </div>
  );
}
