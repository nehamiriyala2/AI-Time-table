import clsx from "clsx";
import { forwardRef, useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";

interface FieldShellProps { label: string; error?: string; hint?: string; required?: boolean; id: string; children: ReactNode }

function FieldShell({ label, error, hint, required, id, children }: FieldShellProps) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}{required && <span className="text-red-600" aria-hidden> *</span>}
      </label>
      {children}
      {hint && !error && <p id={`${id}-hint`} className="text-xs text-muted">{hint}</p>}
      {error && <p id={`${id}-err`} role="alert" className="text-xs font-medium text-red-700">{error}</p>}
    </div>
  );
}

const control = (invalid: boolean) =>
  clsx("h-10 w-full rounded-lg border bg-white px-3 text-sm text-ink placeholder:text-muted/70 transition-colors",
    "focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 disabled:bg-surface",
    invalid ? "border-red-500" : "border-line hover:border-brand-300");

interface BaseProps { label: string; error?: string; hint?: string }

export const TextField = forwardRef<HTMLInputElement, BaseProps & InputHTMLAttributes<HTMLInputElement>>(
  function TextField({ label, error, hint, required, className, ...rest }, ref) {
    const id = useId();
    return (
      <FieldShell {...{ label, error, hint, required, id }}>
        <input ref={ref} id={id} required={false} aria-required={required} aria-invalid={!!error}
          aria-describedby={error ? `${id}-err` : hint ? `${id}-hint` : undefined} className={clsx(control(!!error), className)} {...rest} />
      </FieldShell>
    );
  });

export const SelectField = forwardRef<HTMLSelectElement, BaseProps & SelectHTMLAttributes<HTMLSelectElement>>(
  function SelectField({ label, error, hint, required, children, ...rest }, ref) {
    const id = useId();
    return (
      <FieldShell {...{ label, error, hint, required, id }}>
        <select ref={ref} id={id} aria-required={required} aria-invalid={!!error}
          aria-describedby={error ? `${id}-err` : hint ? `${id}-hint` : undefined} className={control(!!error)} {...rest}>
          {children}
        </select>
      </FieldShell>
    );
  });

export const CheckField = forwardRef<HTMLInputElement, { label: string; description?: string } & InputHTMLAttributes<HTMLInputElement>>(
  function CheckField({ label, description, ...rest }, ref) {
    const id = useId();
    return (
      <div className="flex items-start gap-3">
        <input ref={ref} id={id} type="checkbox" className="mt-0.5 size-4 rounded border-line accent-brand-600" {...rest} />
        <label htmlFor={id} className="text-sm">
          <span className="font-medium text-ink">{label}</span>
          {description && <span className="block text-xs text-muted">{description}</span>}
        </label>
      </div>
    );
  });
