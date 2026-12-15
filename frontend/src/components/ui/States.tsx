import clsx from "clsx";
import { AlertTriangle, Inbox, Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { getErrorMessage } from "../../lib/errors";
import { Button } from "./Button";

export const Skeleton = ({ className }: { className?: string }) =>
  <div aria-hidden className={clsx("animate-pulse rounded-md bg-line/70", className)} />;

export function PageSpinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="grid min-h-[40vh] place-items-center text-muted">
      <span className="flex items-center gap-2 text-sm"><Loader2 className="size-5 animate-spin" aria-hidden />{label}</span>
    </div>
  );
}

export function ErrorState({ error, onRetry, title = "Something went wrong" }: { error: unknown; onRetry?: () => void; title?: string }) {
  return (
    <div role="alert" className="flex flex-col items-center gap-3 rounded-[var(--radius-card)] border border-red-200 bg-red-50/60 px-6 py-10 text-center">
      <AlertTriangle className="size-8 text-red-600" aria-hidden />
      <div>
        <p className="font-semibold text-red-900">{title}</p>
        <p className="mt-1 max-w-md text-sm text-red-800">{getErrorMessage(error)}</p>
      </div>
      {onRetry && <Button variant="secondary" size="sm" onClick={onRetry}>Try again</Button>}
    </div>
  );
}

export function EmptyState({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
      <span className="grid size-12 place-items-center rounded-full bg-brand-50 text-brand-600"><Inbox className="size-6" aria-hidden /></span>
      <p className="font-semibold text-ink">{title}</p>
      {description && <p className="max-w-sm text-sm text-muted">{description}</p>}
      {action}
    </div>
  );
}

export function InlineAlert({ tone = "error", children }: { tone?: "error" | "info"; children: ReactNode }) {
  return (
    <div role={tone === "error" ? "alert" : "status"}
      className={clsx("rounded-lg border px-3 py-2 text-sm", tone === "error" ? "border-red-200 bg-red-50 text-red-800" : "border-brand-200 bg-brand-50 text-brand-800")}>
      {children}
    </div>
  );
}
