import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export function Card({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("min-w-0 rounded-xl border bg-surface", className)} {...rest} />;
}

export function SectionTitle({ title, action, sub }: { title: ReactNode; action?: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mb-3 flex items-end justify-between gap-3">
      <div className="min-w-0">
        <h2 className="text-[15px] font-semibold leading-6">{title}</h2>
        {sub && <p className="text-sm text-ink-3">{sub}</p>}
      </div>
      {action}
    </div>
  );
}

export function Stat({ label, value, delta, tone }: { label: string; value: ReactNode; delta?: ReactNode; tone?: "ok" | "warn" | "crit" }) {
  return (
    <div className="min-w-0">
      <div className="text-sm text-ink-3">{label}</div>
      <div className="tnum mt-1 text-2xl font-bold tracking-tight">{value}</div>
      {delta && <div className={cn("mt-0.5 text-xs font-medium", tone === "ok" ? "text-ok" : tone === "crit" ? "text-crit" : tone === "warn" ? "text-warn" : "text-ink-3")}>{delta}</div>}
    </div>
  );
}
