import { CheckCircle2, AlertCircle } from "lucide-react";
import { useToasts } from "../toast";

export function Toasts() {
  const items = useToasts((s) => s.items);
  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 top-3 z-[60] sm:bottom-4 sm:top-auto flex flex-col items-center gap-2 px-4">
      {items.map((t) => (
        <div key={t.id} className="pointer-events-auto flex items-center gap-2.5 rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-ink-inverse shadow-pop animate-slide-up">
          {t.tone === "ok" ? <CheckCircle2 size={17} aria-hidden /> : <AlertCircle size={17} aria-hidden />}
          {t.text}
        </div>
      ))}
    </div>
  );
}
