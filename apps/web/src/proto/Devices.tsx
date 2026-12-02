import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { useStore } from "./store";

/** A phone frame on wide screens; on a real phone the screen fills the viewport. */
export function Phone({ children, className, label }: { children: ReactNode; className?: string; label: string }) {
  return (
    <figure className={cn("flex w-full min-w-0 flex-col items-center gap-3 sm:w-auto", className)} aria-label={label}>
      <div className="relative h-[calc(100dvh-57px)] w-full overflow-hidden bg-surface sm:h-[min(844px,calc(100dvh-150px))] sm:min-h-[640px] sm:w-[390px] sm:rounded-[44px] sm:border-[10px] sm:border-[#15162a] sm:shadow-device">
        <div className="pointer-events-none absolute left-1/2 top-2 z-50 hidden h-[26px] w-[110px] -translate-x-1/2 rounded-full bg-[#15162a] sm:block" />
        {children}
      </div>
      <figcaption className="hidden text-sm font-semibold text-ink-3 sm:block">{label}</figcaption>
    </figure>
  );
}

export function StatusBar({ onBrand }: { onBrand?: boolean }) {
  const now = useStore((s) => s.now);
  const d = new Date(now);
  return (
    <div className={cn("hidden h-11 shrink-0 items-end justify-between px-7 pb-1 text-[13px] font-semibold sm:flex", onBrand ? "text-brand-ink" : "text-ink")}>
      <span className="tnum">{d.getHours() % 12 || 12}:{String(d.getMinutes()).padStart(2, "0")}</span>
      <span className="flex items-center gap-1.5" aria-hidden>
        <svg width="17" height="11" viewBox="0 0 17 11"><g fill="currentColor"><rect x="0" y="7" width="3" height="4" rx="1"/><rect x="4.5" y="5" width="3" height="6" rx="1"/><rect x="9" y="2.5" width="3" height="8.5" rx="1"/><rect x="13.5" y="0" width="3" height="11" rx="1"/></g></svg>
        <svg width="24" height="11" viewBox="0 0 24 11"><rect x="0.5" y="0.5" width="21" height="10" rx="3" fill="none" stroke="currentColor" opacity=".45"/><rect x="2" y="2" width="15" height="7" rx="1.6" fill="currentColor"/><rect x="22.5" y="3.5" width="1.5" height="4" rx=".7" fill="currentColor" opacity=".45"/></svg>
      </span>
    </div>
  );
}

export function Tablet({ children, label }: { children: ReactNode; label: string }) {
  return (
    <figure className="flex w-full flex-col items-center gap-3" aria-label={label}>
      <div className="relative h-[calc(100dvh-57px)] w-full overflow-hidden md:h-[min(760px,calc(100dvh-150px))] md:max-w-[1240px] md:rounded-[28px] md:border-[12px] md:border-[#15162a] md:shadow-device">
        {children}
      </div>
      <figcaption className="hidden text-sm font-semibold text-ink-3 md:block">{label}</figcaption>
    </figure>
  );
}
