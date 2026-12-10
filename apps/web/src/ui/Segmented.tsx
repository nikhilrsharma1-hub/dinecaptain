import { cn } from "@/lib/cn";

export function Segmented<T extends string>({
  value, onChange, options, size = "md", className, label,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: React.ReactNode; count?: number }[];
  size?: "sm" | "md" | "lg";
  className?: string;
  label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className={cn("inline-flex rounded-lg bg-surface-3 p-1", className)}>
      {options.map((o) => (
        <button
          key={o.value}
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            "inline-flex items-center gap-1.5 whitespace-nowrap rounded-md font-semibold text-ink-2 transition",
            size === "sm" ? "h-7 px-2.5 text-xs" : size === "lg" ? "h-11 px-4 text-md" : "h-8 px-3 text-sm",
            value === o.value ? "bg-surface text-ink shadow-card" : "hover:text-ink",
          )}
        >
          {o.label}
          {o.count !== undefined && (
            <span className={cn("tnum rounded-full px-1.5 text-2xs", value === o.value ? "bg-brand-soft text-brand" : "bg-line-strong/60")}>{o.count}</span>
          )}
        </button>
      ))}
    </div>
  );
}
