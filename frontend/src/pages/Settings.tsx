import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Button } from "../components/ui/Button";
import { Card, PageHeader } from "../components/ui/Card";
import { TextField } from "../components/ui/Field";
import { InlineAlert } from "../components/ui/States";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { getErrorMessage } from "../lib/errors";
import { passwordChangeSchema, type PasswordChangeValues } from "../lib/schemas";
import { tokenStore } from "../lib/session";

export function Settings() {
  const { me } = useAuth();
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const { register, handleSubmit, reset, formState: { errors, isSubmitting } } =
    useForm<PasswordChangeValues>({ resolver: zodResolver(passwordChangeSchema), defaultValues: { current_password: "", new_password: "", confirm: "" } });

  const submit = handleSubmit(async (v) => {
    setMsg(null);
    try {
      // The server revokes all earlier tokens on a password change and returns a fresh one.
      const tok = await api.changePassword(v.current_password, v.new_password);
      tokenStore.set(tok.access_token);
      reset();
      setMsg({ ok: true, text: "Password updated. Other sessions have been signed out." });
    } catch (e) {
      setMsg({ ok: false, text: getErrorMessage(e) });
    }
  });

  return (
    <>
      <PageHeader title="Settings" subtitle="Your account." />
      <div className="grid max-w-3xl gap-6">
        <Card className="p-6">
          <h2 className="font-semibold">Account</h2>
          <dl className="mt-3 grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
            <dt className="text-muted">Email</dt><dd>{me?.email}</dd>
            <dt className="text-muted">Role</dt><dd className="capitalize">{me?.role}</dd>
          </dl>
        </Card>
        <Card className="p-6">
          <h2 className="font-semibold">Change password</h2>
          <form onSubmit={submit} noValidate className="mt-4 max-w-sm space-y-4">
            {msg && <InlineAlert tone={msg.ok ? "info" : "error"}>{msg.text}</InlineAlert>}
            <TextField label="Current password" type="password" autoComplete="current-password" required error={errors.current_password?.message} {...register("current_password")} />
            <TextField label="New password" type="password" autoComplete="new-password" required hint="At least 12 characters." error={errors.new_password?.message} {...register("new_password")} />
            <TextField label="Confirm new password" type="password" autoComplete="new-password" required error={errors.confirm?.message} {...register("confirm")} />
            <Button type="submit" loading={isSubmitting}>Update password</Button>
          </form>
        </Card>
      </div>
    </>
  );
}
