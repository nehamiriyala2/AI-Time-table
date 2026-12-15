import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

interface Props { open: boolean; title: string; onClose: () => void; children: ReactNode; description?: string }

/** Native <dialog>: focus trap, Esc to close and an inert background come from the browser.
 *  Children are only mounted while open, so a form always starts fresh. */
export function Modal({ open, title, onClose, children, description }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal?.() ?? d.setAttribute("open", "");
    if (!open && d.open) d.close?.() ?? d.removeAttribute("open");
  }, [open]);
  return (
    <dialog ref={ref} onCancel={(e) => { e.preventDefault(); onClose(); }} aria-labelledby="modal-title"
      className="m-auto w-[min(94vw,32rem)] rounded-2xl border border-line p-0 shadow-xl backdrop:bg-ink/40">
      {open && (
        <div className="p-6">
          <div className="mb-5 flex items-start justify-between gap-4">
            <div>
              <h2 id="modal-title" className="text-lg font-semibold">{title}</h2>
              {description && <p className="mt-1 text-sm text-muted">{description}</p>}
            </div>
            <button type="button" aria-label="Close" onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-surface hover:text-ink"><X className="size-5" /></button>
          </div>
          {children}
        </div>
      )}
    </dialog>
  );
}
