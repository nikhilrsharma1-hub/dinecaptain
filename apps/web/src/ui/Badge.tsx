import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type Tone = "neutral" | "brand" | "accent" | "ok" | "warn" | "crit" | "info";
const tones: Record<Tone, string> = {
  neutral: "bg-surface-3 text-ink-2",
  brand: "bg-brand-soft text-brand",
  accent: "bg-accent-soft text-accent-text",
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  crit: "bg-crit-soft text-crit",
  info: "bg-info-soft text-info",
};

export function Badge({ tone = "neutral", icon, children, className }: { tone?: Tone; icon?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex h-6 items-center gap-1 whitespace-nowrap rounded-full px-2.5 text-xs font-semibold", tones[tone], className)}>
      {icon}
      {children}
    </span>
  );
}

export function Dot({ tone = "neutral", pulse, className }: { tone?: Tone; pulse?: boolean; className?: string }) {
  const bg: Record<Tone, string> = {
    neutral: "bg-ink-3", brand: "bg-brand", accent: "bg-accent", ok: "bg-ok", warn: "bg-warn", crit: "bg-crit", info: "bg-info",
  };
  return <span className={cn("inline-block h-2 w-2 shrink-0 rounded-full", bg[tone], pulse && "animate-pulse-ring", className)} />;
}
