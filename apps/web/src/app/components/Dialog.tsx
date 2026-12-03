import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

/** Accessible modal: rendered outside the app root, which goes inert while it is open; focus moves in, Escape closes, focus returns to the opener. Bottom sheet on phones. */
export function Dialog({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>("[data-autofocus], input, select, textarea, button:not([data-close])");
    first?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
      if (e.key === "Tab" && ref.current) {
        const items = [...ref.current.querySelectorAll<HTMLElement>("a, button, input, select, textarea")].filter((el) => !el.hasAttribute("disabled"));
        const [a, b] = [items[0], items[items.length - 1]];
        if (e.shiftKey && document.activeElement === a) { e.preventDefault(); b.focus(); }
        else if (!e.shiftKey && document.activeElement === b) { e.preventDefault(); a.focus(); }
      }
    };
    const root = document.getElementById("root");
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    root?.setAttribute("inert", "");
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      root?.removeAttribute("inert");
      opener?.focus();
    };
  }, [open]);
  if (!open) return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-6">
      <div className="absolute inset-0 bg-ink/45 animate-fade-in" onClick={onClose} aria-hidden />
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby="dlg-title"
        className={`relative flex max-h-[92dvh] w-full flex-col rounded-t-3xl bg-surface shadow-pop animate-slide-up sm:rounded-2xl ${wide ? "sm:max-w-[640px]" : "sm:max-w-[480px]"}`}>
        <div className="flex items-center justify-between gap-3 px-6 pb-2 pt-5">
          <h2 id="dlg-title" className="text-lg font-bold tracking-tight">{title}</h2>
          <button data-close aria-label="Close" onClick={onClose} className="grid h-9 w-9 place-items-center rounded-full bg-surface-3 text-ink-2 hover:text-ink"><X size={18} /></button>
        </div>
        <div className="min-h-0 overflow-y-auto px-6 pb-5 pt-2">{children}</div>
        {footer && <div className="safe-b flex flex-wrap items-center justify-end gap-3 border-t px-6 pt-4 sm:pb-4">{footer}</div>}
      </div>
    </div>
  , document.body);
}
