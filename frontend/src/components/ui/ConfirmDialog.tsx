import { useEffect, useRef, type ReactNode } from "react";
import { Button } from "./Button";

interface Props {
  open: boolean; title: string; children: ReactNode; confirmLabel: string; busy?: boolean;
  tone?: "danger" | "primary"; onConfirm: () => void; onCancel: () => void;
}

/** Native <dialog>: focus trap, Esc to close and inert background come from the browser. */
export function ConfirmDialog({ open, title, children, confirmLabel, busy, tone = "danger", onConfirm, onCancel }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal?.() ?? d.setAttribute("open", "");
    if (!open && d.open) d.close?.() ?? d.removeAttribute("open");
  }, [open]);
  return (
    <dialog ref={ref} onCancel={(e) => { e.preventDefault(); if (!busy) onCancel(); }} aria-labelledby="confirm-title"
      className="m-auto w-[min(92vw,26rem)] rounded-2xl border border-line p-0 shadow-xl backdrop:bg-ink/40">
      <div className="space-y-3 p-6">
        <h2 id="confirm-title" className="text-lg font-semibold">{title}</h2>
        <div className="text-sm text-muted">{children}</div>
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
          <Button variant={tone} onClick={onConfirm} loading={busy}>{confirmLabel}</Button>
        </div>
      </div>
    </dialog>
  );
}
