import { useEffect, type ReactNode } from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/cn";

/** Bottom sheet on phones, side drawer on wide containers. Contained in its parent (position:absolute) so it works inside device frames. */
export function Sheet({ open, onClose, title, children, side = "bottom", footer }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; side?: "bottom" | "right"; footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="absolute inset-0 z-40 flex animate-fade-in" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}>
      <button aria-label="Close" className="absolute inset-0 bg-ink/40" onClick={onClose} />
      <div
        className={cn(
          "relative mt-auto flex max-h-[88%] w-full flex-col bg-surface shadow-pop animate-slide-up",
          side === "bottom" ? "rounded-t-3xl" : "ml-auto mt-0 h-full max-h-none w-[420px] max-w-full rounded-l-2xl",
        )}
      >
        {side === "bottom" && <div className="mx-auto mt-2 h-1 w-10 rounded-full bg-line-strong" />}
        <div className="flex items-center justify-between gap-3 px-5 pb-2 pt-3">
          <div className="min-w-0 text-lg font-bold tracking-tight">{title}</div>
          <button aria-label="Close" onClick={onClose} className="grid h-9 w-9 place-items-center rounded-full bg-surface-3 text-ink-2 hover:text-ink">
            <X size={18} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-4">{children}</div>
        {footer && <div className="safe-b border-t px-5 pt-3">{footer}</div>}
      </div>
    </div>
  );
}
